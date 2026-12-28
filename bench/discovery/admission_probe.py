"""CP6: compare one bounded admission slot with fail-fast on the CP5 real stack."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import logging
import os
from pathlib import Path
import sys
from threading import Event
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.guarded_probe import (ROOT, CP4, BANK, VERSION, MODEL_VERSION, DiscoveryIndex,
    ClapTextEncoder, verified_state, worker, query, schedule, serial_run, measure_load, collect,
    read_events, private_path, runtime_identity, file_hash, strict_json, write_json, require)
from bench.discovery.cache_probe import request, api
from discovery_server import Admission

ORDER = (0, 150, 150, 0)


def revoke_while_waiting(index, encoder, mysql, run):
    """Reserve the active permit in the harness; real HTTP, SQL and inference for the waiter."""
    sql, actors, tracks = verified_state(mysql)
    reader, admin = actors['reader'][1], actors['admin'][1]
    gate = Admission(500)
    waiting = Event()
    acquire = gate.active.acquire

    def observe(**kw):
        if 'timeout' in kw:
            waiting.set()
        return acquire(**kw)

    gate.active.acquire = observe
    with patch('discovery_server.Admission', return_value=gate), worker(index, encoder, 0, wait_ms=500):
        baseline = query(reader, 0)
        first = baseline['results'][0]
        tid = first['track_id']
        require(set(tracks) == {r['track_id'] for r in baseline['results']})
        preview = first['preview_url'].removeprefix('/api')
        try:
            with ThreadPoolExecutor(1) as pool:
                require(gate.acquire())
                try:
                    pending = pool.submit(query, reader, 0)
                    require(waiting.wait(5), 'Second request did not contend')
                    require(api(f'/music-resources/{tid}/reject', admin, {}) is True)
                    require(gate.turn.locked() and not pending.done(), 'Revocation missed the waiting window')
                finally:
                    gate.release()
                filtered = pending.result(timeout=15)
            require([r['track_id'] for r in filtered['results']] == [t for t in tracks if t != tid])
            require(request(preview, reader)[0] == 404)
        finally:
            if sql(f'SELECT approval_status FROM music_resources WHERE musicid={tid};') == 'rejected':
                require(api(f'/music-resources/{tid}/approve', admin, {}) is True)
        require(query(reader, 0)['results'] == baseline['results'])
        require(request(preview, reader, headers={'Range':'bytes=0-31'})[0] == 206)
    verified_state(mysql)
    events = read_events(run/'java.log', run/'worker.log')
    key = filtered['request_id']
    trace = events['worker'][key]
    require(trace['admission_outcome'] == 'waited' and trace['status'] == events['rpc'][key]['status'] == 200)
    require(trace['allowed'] == events['search'][key]['candidates'] == 2)
    return dict(reserved_permit=True, wait_limit_ms=500, admission_ns=trace['admission_ns'],
                candidates=2, returned=1, revoked_media=404, restored_media=206, restored_results=2)


def annotate(batch, samples, events, wait):
    for row, sample in zip(batch, samples, strict=True):
        trace = events['worker'][sample['id']]
        outcome = trace['admission_outcome']
        require(outcome in (('immediate','waited','full','timeout') if wait else ('immediate','busy')))
        require(sample['ok'] == (outcome in ('immediate','waited')))
        require(type(trace['admission_ns']) is int and trace['admission_ns'] >= 0)
        row.update(wait_ms=wait, outcome=outcome, admission_ns=trace['admission_ns'])
    return dict(Counter(row['outcome'] for row in batch))


def main():
    run = private_path(Path(os.environ['B_RUN']), 'b', directory=True)
    mysql = os.environ['B_MYSQL']
    assets = ROOT/'.local/b/mus068/assets'
    manifest = run.parent/'index-01/manifest.json'
    index = DiscoveryIndex(manifest)
    require(index.meta['index_version'] == VERSION and index.meta['model_version'] == MODEL_VERSION)
    require(index.meta['feature_sha256'] == strict_json(CP4.read_bytes())['real']['feature_sha256'])
    logger = logging.getLogger('sonora.discovery')
    logger.addHandler(logging.FileHandler(run/'worker.log', mode='x'))
    logger.setLevel(logging.INFO)
    logger.propagate = False
    encoder = ClapTextEncoder(assets/'model/music_audioset_epoch_15_esc_90.14.pt', assets/'hf-cache')
    encoder.verify_index(index)
    plan = schedule(encoder.sdk.tokenize, run)
    texts = [plan[i % len(plan)][3] for i in range(121)]
    pins = {tid:dict(sha=r['content_sha256'], duration=r['duration_ms']) for tid,r in index.tracks.items()}

    def warm():
        _, actors, tracks = verified_state(mysql)
        require(set(tracks) == set(pins))
        token = actors['reader'][1]
        for i in range(4):
            query(token, i)
        return token

    encoder.trim_padding = True
    fault = revoke_while_waiting(index, encoder, mysql, run)
    write_json(run/'revocation.json', fault)
    print('queued revocation passed', flush=True)
    encoder.trim_padding = False
    with worker(index, encoder, 0):
        reference = serial_run(warm(), plan, pins)
    seen = set()
    serial = {'fixed':reference}
    rows, joined = collect(run, 'fixed', 'serial', reference, plan, serial, seen)
    require(not joined['busy_503'])
    annotate(rows, reference, read_events(run/'java.log', run/'worker.log'), 0)
    print('fixed reference', len(rows), flush=True)
    encoder.trim_padding = True
    rounds = []
    for number, wait in enumerate(ORDER, 1):
        arm = f'round-{number}'
        with worker(index, encoder, 0, wait_ms=wait):
            samples, stats = measure_load(run, arm, warm(), pins, texts)
        # CP5 validates the encoding path; the round label is only for reporting.
        batch, joined = collect(run, 'guarded', 'load', samples, plan, serial, seen)
        for row in batch:
            row['arm'] = arm
        outcomes = annotate(batch, samples, read_events(run/'java.log', run/'worker.log'), wait)
        stats.update(joined, arm=arm, wait_ms=wait, outcomes=outcomes,
                     rechecks=sum(r['recheck'] == 1 for r in batch),
                     max_score_error=max(r['score_error'] for r in batch if r['status'] == 200))
        rows.extend(batch)
        rounds.append(stats)
        write_json(run/arm/'result.json', stats)
        print(arm, wait, outcomes, stats['p95_ms'], stats['p99_ms'], flush=True)
    encoder.verify_assets()
    with (run/'rows.csv').open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    write_json(run/'summary.json', dict(rounds=rounds, runtime=runtime_identity(), revocation=fault,
               rows_sha256=file_hash(run/'rows.csv'), bank_sha256=file_hash(BANK),
               plan_sha256=file_hash(run/'plan.json'), index_version=VERSION, model_version=MODEL_VERSION,
               manifest_sha256=file_hash(manifest), feature_sha256=index.meta['feature_sha256'],
               private_logs={name:file_hash(run/name) for name in ('java.log','worker.log')}))


if __name__ == '__main__':
    main()
