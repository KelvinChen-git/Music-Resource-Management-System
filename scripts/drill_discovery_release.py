"""Opt-in fault injection on the dedicated two-song B database only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import threading
import time
from unittest.mock import patch

from discovery_release import session, describe, health, permissions, preview
from discovery_real_smoke import verified_state, request, require, QUERY, ROUTE, change, write_json


def overload(pair):
    started, done = threading.Event(), threading.Event()
    original = pair.encoder.encode

    def delay(text):
        started.set()
        try:
            time.sleep(9)
            return original(text)
        finally:
            done.set()

    slow = {'query': {'kind': 'text', 'text': 'bright brassy rhythm'}, 'top_k': 2}
    with patch.object(pair.encoder, 'encode', delay), ThreadPoolExecutor(1) as pool:
        begin = time.monotonic()
        first = pool.submit(request, ROUTE, pair.token, slow)
        require(started.wait(15), 'Failed to hold worker permit')
        busy = request(ROUTE, pair.token, QUERY)[0]
        timeout = first.result(timeout=20)[0]
        elapsed = time.monotonic() - begin
        require(done.wait(15) and busy == timeout == 503, 'Expected explicit rejection')
    return {'busy': busy, 'slow': timeout, 'slow_seconds': elapsed}


def bad_candidate(pair, path):
    bad = pair.run/'tampered'
    shutil.copytree(path.parent, bad)
    proof = bad/'build-proof.json'
    proof.write_bytes(proof.read_bytes() + b' ')
    before = pair.pointer.read_bytes()
    pair.activate_path(bad/'manifest.json')
    require(pair.pointer.read_bytes() == before)
    health(pair.sql, pair.token, pair.index)


def drill(pair, directory):
    first, second = (directory / name / 'manifest.json' for name in ('r1', 'r2'))
    r1, r2 = describe(first)[0], describe(second)[0]
    if pair.state:
        require(pair.state['active'] == r1, 'Use a fresh slot or the exact R1')
        pair.start(r1)
    else:
        pair.activate(r1)
    sql, _, tracks = verified_state(pair.mysql)
    tid, other = tracks
    old_url = preview(pair.index.tracks[tid])
    bad_candidate(pair, second)
    report = {'proof_rejected': True, 'tracks': sorted(tracks), 'jar_sha256': pair.jar,
              'overload': overload(pair), 'rollbacks': []}
    for i in range(3):
        health(sql, pair.token, pair.index)
        pair.activate_path(second)
        switch = time.monotonic() - pair.activation_start
        require(pair.state['active'] == r2 and pair.state['previous'] == r1)
        with change(sql, 'music_resources', 'musicid', tid, 'approval_status', 'approved', 'rejected'):
            with patch.object(pair.encoder, 'encode', side_effect=RuntimeError('Expected cached vector')):
                require(health(sql, pair.token, pair.index) == {other})
            require(request(old_url, pair.token)[0] == 404)
            begin = time.monotonic()
            if i == 2:
                pair.java.kill()
                pair.java.wait(timeout=10)
                down = None
                fault = 'java_sigkill'
            else:
                pair.worker.close()
                down = request(ROUTE, pair.token, QUERY)[0]
                require(down == 503, 'Expected worker unavailable')
                fault = 'worker_stopped'
            require(pair.check_or_revert(refresh=True), 'Expected recovery')
            elapsed = time.monotonic() - begin
            require(pair.state['active'] == r1 and json.loads(pair.pointer.read_bytes()) == pair.state)
            require(request(old_url, pair.token)[0] == 404)
            row = {'round': i+1, 'fault': fault, 'switch_seconds': switch, 'failure_http': down,
                    'recovered_version': r1['version'],
                   'seconds': elapsed, 'consecutive_successes': 5, 'revoked_media_http': 404}
            report['rollbacks'].append(row)
            write_json(pair.run / f'rollback-{i+1}.json', row)
            print(json.dumps(row), flush=True)
        permissions(pair.token, pair.index, health(sql, pair.token, pair.index))
    verified_state(pair.mysql)
    write_json(pair.run / 'release-drill.json', report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    with session(args.run) as owned:
        drill(owned, args.directory)
