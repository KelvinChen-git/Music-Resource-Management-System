#!/usr/bin/env python3
"""Real MUS-069 loopback verification; dedicated B development database only."""
import argparse
from contextlib import contextmanager
import json
import select
import subprocess
import math
import os
from pathlib import Path
import time

from prepare_real_discovery_catalog import (
    RUN, api, database_query, identities, load_plan, lookup, new_output,
    regular, request, require, strict_json, track_id, write_json)
from discovery_index import DiscoveryIndex, MODEL_VERSION
from discovery_build import private_path

QUERY = {'query': {'kind': 'text', 'text': 'gentle piano and acoustic strings'}, 'top_k': 10}
ROUTE = '/discovery/search'


def verified_state(mysql):
    sql = database_query('b', mysql)
    actors = identities(sql)
    ledger = strict_json(regular(RUN / 'import.json').read_bytes())
    tracks = {}
    for item in load_plan()['music']:
        record = ledger[item['source_id']]
        require(record['approved'] is True and record['owner'] == actors['owner'][0])
        row = lookup(sql, item, actors['owner'][0], record)
        require(row['approval'] == 'approved' and row['music_id'] == record['music_id'])
        tracks[row['music_id']] = (item, row)
    require(len(tracks) == 2 and sql('SELECT COUNT(*) FROM music_resources;') == '2'
            and sql('SELECT COUNT(*) FROM file_upload;') == '2', 'Isolated two-track DB required')
    return sql, actors, tracks


@contextmanager
def change(sql, table, key, identity, column, old, new):
    # Internal constants and verified canonical IDs only; compare-and-set both ways.
    identity = track_id(identity)
    def literal(value):
        if type(value) is int and value in (0, 1):
            return str(value)  # MySQL BIT(1) compares bytes, not textual '0' or '1'.
        require(value in ('pending', 'approved', 'rejected'))
        return "'" + value + "'"

    def swap(a, b):
        require(sql(f"UPDATE {table} SET {column}={literal(b)} WHERE {key}={identity} "
                    f"AND {column}={literal(a)};SELECT ROW_COUNT();") == '1', 'State changed concurrently')
    swap(old, new)
    try:
        yield
    finally:
        swap(new, old)


def run(mysql, index, output):
    out = new_output(output, 'b')
    checks, samples = [], []
    report = {'status': 'failed', 'checks': checks, 'successful_mode_samples_ms': samples,
              'scope': 'real Java MySQL CLAP, not load or quality evaluation'}

    def check(name, condition):
        checks.append({'name': name, 'passed': bool(condition)})
        require(condition, name)

    try:
        sql, actors, tracks = verified_state(mysql)
        owner, reader, admin = [actors[x][1] for x in ('owner', 'reader', 'admin')]
        manifest = DiscoveryIndex(private_path(index, 'b'))
        require(manifest.meta['engine_kind'] == 'clap_identity' and set(manifest.tracks) == set(tracks))
        version = manifest.meta['index_version']
        report.update(index_version=version, model_version=MODEL_VERSION)

        def search(token, expected, **extra):
            start = time.monotonic()
            status, headers, raw = request(ROUTE, token, {**QUERY, **extra})
            elapsed = (time.monotonic() - start) * 1000
            value = strict_json(raw)
            data = value['data']
            mode = extra.get('retrieval_mode', 'segment')
            require(status == 200 and value['code'] == 200 and 'no-store' in headers['Cache-Control']
                    and data['engine_kind'] == 'clap_identity' and data['index_version'] == version
                    and data['model_version'] == MODEL_VERSION and data['retrieval_mode'] == mode,
                    'Unexpected Java response or model')
            rows = data['results']
            require(len(rows) == len(expected) and {r['track_id'] for r in rows} == set(expected),
                    'Visible IDs do not match database')
            if not expected:
                require(data['timings_ms']['query_encoding'] == 0)
            for row in rows:
                tid = row['track_id']
                item, db = tracks[tid]
                require(row['title'] == db['title'] and row['artist'] == db['artist']
                        and all(row[k] == item[k] for k in ('content_bytes','content_sha256','content_md5'))
                        and abs(row['score']) <= 1.00001 and math.isfinite(row['score']))
                clips = row['segments']
                require(1 <= len(clips) <= 3)
                for i, clip in enumerate(clips):
                    a, b = clip['start_ms'], clip['end_ms']
                    require(0 <= a < b <= row['duration_ms'] and all(
                        max(a, other['start_ms']) >= min(b, other['end_ms']) for other in clips[:i]))
                    require(any(all(s[k] == clip[k] for k in ('segment_id','start_ms','end_ms'))
                                and s['track_id'] == tid for s in manifest.meta['segments']))
            if 'retrieval_mode' in extra:
                samples.append({'mode': mode, 'client_ms': elapsed, **data['timings_ms']})
            return rows

        for label, token, raw, status in [
                ('anonymous', None, json.dumps(QUERY).encode(), 401),
                ('duplicate key', reader, b'{"query":{},"query":{}}', 400),
                ('unknown field', reader, json.dumps({**QUERY,'hidden':1}).encode(), 400),
                ('oversized', reader, b' ' * 8193, 413),
                ('over 256 tokens', reader, json.dumps({'query': {'kind':'text','text':'a '*300}}).encode(), 400)]:
            actual, _, raw = request(ROUTE, token, raw=raw)
            check(label + ' ' + str(status), actual == status and
                  (label != 'over 256 tokens' or strict_json(raw)['data']['error_type'] == 'query_tokens_exceeded'))

        for mode in ('segment', 'whole_track'):
            rows = search(reader, tracks, retrieval_mode=mode)
            check(mode + ' real approved tracks, identity, metadata, intervals', len(rows) == 2)
        tid, other = tracks
        item, db = tracks[tid]
        preview = next(r['preview_url'] for r in rows if r['track_id'] == tid)
        require(preview == f"/api/discovery/tracks/{tid}/media?content_md5={item['content_md5']}"
                           f"&content_sha256={item['content_sha256']}")
        preview = preview.removeprefix('/api')
        status, headers, raw = request(preview, reader, headers={'Range':'bytes=0-31'})
        check('Range matches uploaded bytes and is private', status == 206
              and headers['Content-Range'] == f"bytes 0-31/{item['content_bytes']}"
              and 'no-store' in headers['Cache-Control'] and 'Authorization' in headers['Vary']
              and raw == db['path'].read_bytes()[:32])
        check('anonymous preview', request(preview)[0] == 401)
        check('stale SHA', request(preview.replace(item['content_sha256'], '0'*64), reader)[0] == 409)
        tags = sql("SELECT tagid FROM music_tags WHERE userid=" + actors['owner'][0] +
                   " ORDER BY tag_name;").splitlines()
        for label, filters, ids in [('category', {'category_id':'1'}, [tid]),
                                    ('all', {'tag_ids':tags, 'tag_match':'all'}, [tid]),
                                    ('any', {'tag_ids':tags, 'tag_match':'any'}, tracks),
                                    ('empty', {'category_id':'999999'}, [])]:
            check(label + ' filter', len(search(owner, ids, filters=filters)) == len(ids))
        with change(sql, 'users', 'userid', actors['reader'][0], 'is_locked', 0, 1):
            check('locked search and media', request(ROUTE, reader, QUERY)[0] == 403
                  and request(preview, reader)[0] == 403)
        for label, table, pk, key, column, old, new in [
                ('pending','music_resources','musicid',tid,'approval_status','approved','pending'),
                ('deleted','music_resources','musicid',tid,'is_deleted',0,1),
                ('withdrawn upload','file_upload','id',db['file_id'],'deleted',0,1),
                ('rejected','music_resources','musicid',tid,'approval_status','approved','rejected')]:
            with change(sql, table, pk, key, column, old, new):
                for role, (_, token) in actors.items():
                    check(label + ' hidden from ' + role, len(search(token, [other])) == 1
                          and request(preview, token)[0] == 404)
        check('restored search and media', len(search(reader, tracks)) == 2 and request(preview, reader)[0] == 200)
        verified_state(mysql)
        report['status'] = 'passed'
    finally:
        write_json(out / 'smoke.json', report)
    print(json.dumps({'status': 'passed', 'checks': len(checks)}))


def browser_test(mysql, node, browser, playwright, version, output):
    sql, actors, tracks = verified_state(mysql)
    process = subprocess.Popen([node, 'scripts/discovery_real_browser.cjs', '--browser', browser,
                                '--playwright-module', playwright, '--output', output, '--index', version],
                               text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def receive():
        require(select.select([process.stdout], [], [], 90)[0], 'Browser timeout')
        return process.stdout.readline().strip()

    try:
        line = receive()
        require(line.startswith('REVOKE ') and line[7:] in tracks, 'Unverified browser target')
        with change(sql, 'music_resources', 'musicid', line[7:], 'approval_status', 'approved', 'rejected'):
            print('REVOKED', file=process.stdin, flush=True)
            require(receive() == 'RESTORE', 'Browser revocation check failed')
        print('RESTORED', file=process.stdin, flush=True)
        require(process.wait(timeout=90) == 0, 'Browser verification failed')
        verified_state(mysql)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql', required=True)
    parser.add_argument('--index', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    os.umask(0o077)
    parser.add_argument('--browser')
    parser.add_argument('--playwright-module')
    parser.add_argument('--node', default='node')
    args = parser.parse_args()
    run(args.mysql, args.index, args.output)
    if args.browser:
        require(args.playwright_module, 'Provide --playwright-module')
        version = DiscoveryIndex(args.index).meta['index_version']
        browser_test(args.mysql, args.node, args.browser, args.playwright_module, version, args.output / 'browser')
