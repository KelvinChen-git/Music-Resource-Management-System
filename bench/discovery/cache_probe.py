"""MUS-071 short paired real-CLAP experiment. Requires restore_discovery_b.py run."""
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import subprocess
import threading

# Avoid shadowing services/audio-search/probe.py, used by the CLAP loader.
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.probe import (ROOT, HERE, DiscoveryIndex, file_hash, private_path, read_samples, request,
                   require, ROUTE, strict_json, summarize, verified_state, write_json)
from bench.discovery.stages import join, read_events
from discovery_index import ClapTextEncoder, MODEL_VERSION
from discovery_server import make_server
from discovery_real_smoke import run as smoke
from prepare_real_discovery_catalog import api

VERSION = 'mus071-real-01'
DURATION = 20
QUERIES = strict_json((HERE/'queries.example.json').read_bytes())


@contextmanager
def worker(index, encoder, capacity, *, wait_ms=0):
    # Reuse exactly one loaded checkpoint. Each condition has a fresh, empty LRU.
    server = make_server(index, encoder, os.environ['MUSIC_DISCOVERY_SECRET'], text_cache_size=capacity,
                         admission_wait_ms=wait_ms)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def query(token, q, mode='segment'):
    status, _, raw = request(ROUTE, token, {'query': {'kind':'text','text':QUERIES[q]},
                                           'retrieval_mode':mode, 'top_k':10})
    value = strict_json(raw)
    require(status == 200 and value['code'] == 200, 'Real query failed')
    data = value['data']
    require(data['engine_kind'] == 'clap_identity' and data['model_version'] == MODEL_VERSION
            and data['index_version'] == VERSION and data['retrieval_mode'] == mode)
    return data


def run_load(folder, token, pins, k6, *, plan=None, duration=DURATION, rate=1, capture_ranks=False):
    require(rate in (1,2))
    folder.mkdir(mode=0o700)
    env = dict(PATH=os.environ['PATH'], HOME=str(folder), NO_PROXY='*', K6_NO_USAGE_REPORT='true',
               SONORA_JWT=token, MODE='segment', INDEX_VERSION=VERSION, RPS=str(rate),
               PROBE_SECONDS=str(duration), PINS=json.dumps(pins))
    if plan is not None:
        env['PROBE_PLAN'] = json.dumps(plan, ensure_ascii=False)
        if capture_ranks:
            env['CAPTURE_RANKS'] = '1'
    with (folder/'driver.log').open('x') as log:
        subprocess.run([k6,'run','--no-usage-report','--address=','--quiet',
                        '--console-output',folder/'samples.log','--summary-export',folder/'summary.json',
                        HERE/'search.js'], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                       check=True, timeout=duration+30)
    samples = read_samples(folder/'samples.log')
    metrics = strict_json((folder/'summary.json').read_bytes())['metrics']
    result = summarize(samples, metrics, duration=duration)
    if plan is None:
        require({s['query'] for s in samples} == set(range(len(QUERIES))), 'Incomplete query coverage')
    return samples, result


def traced(events, data, expected):
    row = events['worker'][data['request_id']]
    require(row['status'] == 200 and row['text_cache'] == expected, 'Unexpected encoding path')
    return data['timings_ms']['query_encoding']


def verify(index, encoder, actors, tracks, mysql, run, events):
    reader, admin = actors['reader'][1], actors['admin'][1]
    modes = ('segment','whole_track')
    with worker(index, encoder, 0):
        query(reader, 0)  # first request, outside measurements
        reference = {(mode,i):query(reader,i,mode) for mode in modes for i in range(len(QUERIES))}
    with worker(index, encoder, 16):
        cold = [query(reader,i) for i in range(len(QUERIES))]
        hits = {(mode,i):query(reader,i,mode) for mode in modes for i in range(len(QUERIES))}
        for key, original in reference.items():
            require({r['track_id'] for r in original['results']} == set(tracks))
            require(hits[key]['results'] == original['results'], 'Hit changed ranked results')
            if key[0] == 'segment':
                require(cold[key[1]]['results'] == original['results'], 'Miss changed ranked results')
        tid = next(iter(tracks))
        preview = next(r['preview_url'] for r in hits['segment',0]['results']
                       if r['track_id'] == tid).removeprefix('/api')
        require(api(f'/music-resources/{tid}/reject', admin, {}) is True)
        try:
            revoked = query(reader, 0)
            require([r['track_id'] for r in revoked['results']] == [t for t in tracks if t != tid])
            require(request(preview, reader)[0] == 404)
        finally:
            require(api(f'/music-resources/{tid}/approve', admin, {}) is True)
        restored = query(reader, 0)
        require(restored['results'] == reference['segment',0]['results'])
        require(request(preview, reader, headers={'Range':'bytes=0-31'})[0] == 206)
        smoke(mysql, run.parent/'index-01/manifest.json', run/'smoke')
    traces = events()
    result = dict(identical_misses=len(cold), identical_hits=len(hits),
                  baseline_encoding_ms=[traced(traces, row,'off') for row in reference.values()],
                  miss_encoding_ms=[traced(traces,row,'miss') for row in cold],
                  hit_encoding_ms=[traced(traces,row,'hit') for row in hits.values()],
                  revoked_hit_ms=traced(traces, revoked,'hit'), revoked_media=404,
                  restored_hit_ms=traced(traces, restored,'hit'), restored_range=206)
    write_json(run/'equivalence.json',result)
    print('verified',flush=True)


def main():
    run = private_path(Path(os.environ['B_RUN']), 'b', directory=True)
    mysql = os.environ['B_MYSQL']
    assets = ROOT/'.local/b/mus068/assets'
    index = DiscoveryIndex(run.parent/'index-01/manifest.json')
    require(index.meta['index_version'] == VERSION and index.meta['engine_kind'] == 'clap_identity')
    require(len(QUERIES) == len(set(QUERIES)) == 8)
    encoder = ClapTextEncoder(assets/'model/music_audioset_epoch_15_esc_90.14.pt', assets/'hf-cache')
    encoder.verify_index(index)
    logger = logging.getLogger('sonora.discovery')
    handler = logging.FileHandler(run/'worker.log',mode='x')
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    def events():
        return read_events(run/'java.log',run/'worker.log')

    _, actors, tracks = verified_state(mysql)
    require(set(tracks) == set(index.tracks))
    verify(index, encoder, actors, tracks, mysql, run, events)
    pins = {tid:dict(sha=row['content_sha256'], duration=row['duration_ms'])
            for tid,row in index.tracks.items()}
    rows, seen = [], set()
    for repeat, capacities in enumerate(((0,16),(16,0),(0,16)), 1):
        for capacity in capacities:
            name = f'round-{repeat}-size-{capacity}'
            with worker(index, encoder, capacity):
                reader = verified_state(mysql)[1]['reader'][1]
                prime = [query(reader,i) for i in range(len(QUERIES))]
                samples, stats = run_load(run/name, reader, pins, run.parent/'k6')
            traces = events()
            for row in prime:
                traced(traces, row, 'miss' if capacity else 'off')
            stats.update(join(samples, traces, seen))
            path = 'hit' if capacity else 'off'
            count = sum(traces['worker'][s['id']]['text_cache'] == path for s in samples if s['ok'])
            require(count == stats['valid_responses'], 'Unexpected cache behavior')
            stats.update(repeat=repeat, capacity=capacity, encoding_path=path, path_count=count,
                         samples_sha256=file_hash(run/name/'samples.log'),
                         summary_sha256=file_hash(run/name/'summary.json'))
            write_json(run/name/'result.json',stats)
            print(name,stats['valid_responses'],stats['sent'],stats['busy_503'],stats['p95_ms'],flush=True)
            rows.append(stats)
    write_json(run/'comparison.json',rows)


if __name__ == '__main__':
    main()
