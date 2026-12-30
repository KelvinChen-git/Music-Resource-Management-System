"""Private A-only Java → CLAP + Vue playback/withdrawal drill on 20 real recordings."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

from dev20_stack import HOST, VERSION, environment, port, server, stack
from discovery_build import ROOT, new_output, private_path, write_json
from discovery_index import DiscoveryIndex, MODEL_VERSION, file_hash, require, strict_json

QUERY = {'kind': 'text', 'text': 'gentle piano and acoustic strings'}
SEARCH = '/discovery/search'
BASE = ROOT / '.local/a/mus075'
ASSETS = ROOT / '.local/a/mus074/dev20'


def query(client, token, mode, *, source=QUERY):
    body = dict(query=source, retrieval_mode=mode, top_k=20)
    status, headers, raw = client.request(SEARCH, token, body)
    require(status == 200 and 'no-store' in headers.get('Cache-Control', ''), 'Private search failed')
    value = strict_json(raw)
    data = value['data']
    require(value['code'] == 200 and data['engine_kind'] == 'clap_identity'
            and data['index_version'] == VERSION and data['model_version'] == MODEL_VERSION
            and data['retrieval_mode'] == mode, 'Unexpected version or engine')
    if source['kind'] == 'audio':
        require(data['timings_ms']['query_encoding'] == 0)
    return data['results']


def check_rows(results, expected, windows):
    require(len(results) == len(expected) and {r['track_id'] for r in results} == set(expected),
            'Search visibility or duplicate ID error')
    previous = 1.00001
    for row in results:
        tid = row['track_id']
        item = expected[tid]
        require(all(row[k] == item[k] for k in ('content_md5', 'content_bytes', 'content_sha256'))
                and all(row[k] == item['source'][k] for k in ('title', 'artist')), 'Stale identity')
        require(-1.00001 <= row['score'] <= previous, 'Invalid score order')
        previous = row['score']
        clips = row['segments']
        require(1 <= len(clips) <= 3)
        for i, clip in enumerate(clips):
            start, end = clip['start_ms'], clip['end_ms']
            require((tid, clip['segment_id'], start, end) in windows and 0 <= start < end <= row['duration_ms']
                    and all(start >= other['end_ms'] or end <= other['start_ms'] for other in clips[:i]),
                    'Invalid clip or overlap')


def verify(client, users, tracks, index):
    reader = users['reader']['token']
    admin = users['admin']['token']
    expected = {r['track_id']: r for r in tracks}
    require(len(expected) == len(index.tracks) == 20 and len(index.meta['segments']) == 624)
    windows = {(w['track_id'], w['segment_id'], w['start_ms'], w['end_ms']) for w in index.meta['segments']}
    require(client.request(SEARCH, body=dict(query=QUERY))[0] == 401)
    orders = {}
    for mode in ('segment', 'whole_track'):
        rows = query(client, reader, mode)
        check_rows(rows, expected, windows)
        orders[mode] = [r['track_id'] for r in rows]
        if mode == 'segment':
            segment_rows = rows
    for row in segment_rows:
        tid = row['track_id']
        item = expected[tid]
        url = row['preview_url']
        require(url == f"/api/discovery/tracks/{tid}/media?content_md5={item['content_md5']}"
                       f"&content_sha256={item['content_sha256']}")
        status, headers, body = client.request(url[4:], reader, headers={'Range': 'bytes=0-31'})
        with item['path'].open('rb') as source:
            require(status == 206 and headers['Content-Range'] == f"bytes 0-31/{item['content_bytes']}"
                    and 'no-store' in headers['Cache-Control'] and 'Authorization' in headers['Vary']
                    and body == source.read(32), 'Media range mismatch')
    first = segment_rows[0]
    tid = first['track_id']
    preview = first['preview_url'][4:]
    sample = {'Range': 'bytes=0-31'}
    require(client.request(preview, headers=sample)[0] == 401)
    require(client.request(preview.replace(first['content_sha256'], '0'*64), reader, headers=sample)[0] == 409)
    # Withdraw the first match through the admin endpoint, leaving the index untouched.
    path = '/music-resources/' + tid
    require(client.api(path + '/reject', admin, {}) is True)
    try:
        for mode, ids in orders.items():
            filtered = query(client, reader, mode)
            check_rows(filtered, {k: v for k, v in expected.items() if k != tid}, windows)
            require([r['track_id'] for r in filtered] == [i for i in ids if i != tid])
        require(client.request(preview, reader, headers=sample)[0] == 404)
    finally:
        require(client.api(path + '/approve', admin, {}) is True)
    require(client.request(preview, reader, headers=sample)[0] == 206)
    require([r['track_id'] for r in query(client, reader, 'segment')] == orders['segment'])
    return orders


def verify_references(client, users, tracks, index):
    """Compare every returned position and best clip with an independent dot product."""
    reader, admin = users['reader']['token'], users['admin']['token']
    windows = {(w['track_id'], w['segment_id'], w['start_ms'], w['end_ms']) for w in index.meta['segments']}
    orders = {}
    for tid in index.tracks:
        source = dict(kind='audio', reference_track_id=tid)
        vector = index.whole[index.positions[tid]]
        expected = {r['track_id']: r for r in tracks if r['track_id'] != tid}
        orders[tid] = {}
        for mode in ('segment', 'whole_track'):
            rows = query(client, reader, mode, source=source)
            check_rows(rows, expected, windows)
            scores = {}
            for row in rows:
                other = row['track_id']
                best = max(index.indices[other], key=lambda i: float(index.segments[i] @ vector))
                clip_score = float(index.segments[best] @ vector)
                score = clip_score if mode == 'segment' else float(index.whole[index.positions[other]] @ vector)
                scores[other] = score
                clip = row['segments'][0]
                require(abs(row['score'] - score) <= 1e-6 and abs(clip['score'] - clip_score) <= 1e-6
                        and clip['segment_id'] == index.meta['segments'][best]['segment_id'], 'Reference score or clip')
            order = sorted(scores, key=lambda k: (-scores[k], int(k)))
            require([r['track_id'] for r in rows] == order)
            orders[tid][mode] = order[:10]
    tid = next(iter(orders))
    body = dict(query=dict(kind='audio', reference_track_id=tid))
    require(client.request(SEARCH, body=body)[0] == 401)
    require(client.api(SEARCH, reader, dict(body, filters={'category_id': '999999'}))['results'] == [])
    path = '/music-resources/' + tid
    require(client.api(path + '/reject', admin, {}) is True)
    try:
        require(client.request(SEARCH, reader, body)[0] == 404)
        require(client.request(SEARCH, admin, body)[0] == 404)
    finally:
        require(client.api(path + '/approve', admin, {}) is True)
    require(len(client.api(SEARCH, reader, body)['results']) == 10)
    return orders


def run_drill(output, browser, *, reference=False, upload=False):
    base = ROOT / '.local/a/mus076' if reference else BASE
    if upload:
        reference = True
        base = ROOT / '.local/a/mus077'
    require(private_path(output, 'a').parent == base and output.name.startswith('run-'))
    require(os.environ.get('HF_HUB_OFFLINE') == os.environ.get('TRANSFORMERS_OFFLINE') == '1'
            and os.environ.get('HF_HUB_CACHE') == str(ASSETS / 'cache'), 'Use the private offline cache')
    run = new_output(output, 'a')
    worker, secret = port(), secrets.token_hex(32)
    model = ['--checkpoint', ASSETS / 'weights/music_audioset_epoch_15_esc_90.14.pt',
             '--offline-cache', ASSETS / 'cache']
    with stack(run, worker, secret) as (client, users, tracks):
        print('20 approved and bound', flush=True)
        music = run / 'bound'
        command = [sys.executable, ROOT / 'scripts/build_discovery_index.py', '--slot', 'a',
                   '--catalog', music / 'catalog.json', '--audio-root', music, *model, '--batch-size', '4',
                   '--index-version', VERSION, '--job', base / 'job', '--output', run / 'index']
        with (run / 'build.log').open('x') as log:
            subprocess.run(command, check=True, env=environment(), stdout=log, stderr=subprocess.STDOUT, timeout=600)
        manifest = run / 'index/manifest.json'
        index = DiscoveryIndex(manifest)
        require(index.proof['catalog_sha256'] == file_hash(music / 'catalog.json'))
        print('index ready', flush=True)
        args = [sys.executable, ROOT / 'services/audio-search/discovery_server.py', '--index', manifest,
                '--port', str(worker), *model]
        with server(run, 'worker', args, worker, MUSIC_DISCOVERY_SECRET=secret):
            orders = verify(client, users, tracks, index)
            print('search, range and withdrawal passed', flush=True)
            references = verify_references(client, users, tracks, index) if reference else None
            sample = None
            if upload:
                from dev20_audio_checks import verify_uploads
                checks, sample = verify_uploads(client, users, tracks, query, index, worker, secret)
                print('private MP3 and WAV queries passed', flush=True)
            web = port()
            args = ['node', 'node_modules/vite/bin/vite.js', 'preview', '--outDir', base / 'dist',
                    '--host', HOST, '--port', str(web), '--strictPort']
            with server(run, 'preview', args, web, cwd=ROOT / 'web',
                        VITE_PROXY_TARGET=f'http://{HOST}:{client.number}', VITE_DEV_PORT=str(web)):
                config = dict(port=web, browser=str(browser), orders=orders, text=QUERY['text'],
                              version=VERSION, model=MODEL_VERSION, references=references, sample=sample,
                              reader=users['reader']['login'], owner=users['owner']['login'],
                              admin=users['admin']['token'])
                with (run / 'browser.log').open('x') as log:
                    result = subprocess.run(['node', ROOT / 'scripts/dev20_browser.cjs'],
                                            input=json.dumps(config).encode(), env=environment(), check=True,
                                            stdout=subprocess.PIPE, stderr=log, timeout=120)
                browser_report = strict_json(result.stdout)
                require(browser_report['passed'] is True)
    report = dict(scope='isolated_dev20', tracks=len(tracks), windows=len(index.meta['segments']),
                  modes=list(orders), range_checks=len(tracks), withdrawal=True, browser=browser_report)
    if upload:
        report.update(uploads=checks)
    if references:
        report.update(reference_rankings=len(references) * 2, reference_positions=len(references) * 2 * (len(tracks)-1))
    write_json(run / 'result.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--upload', action='store_true')
    parser.add_argument('--reference', action='store_true')
    parser.add_argument('--browser', type=Path,
                        default=Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(run_drill(args.output, args.browser, reference=args.reference, upload=args.upload)))
