"""Trigger overlap at actual model entry, without delaying the worker. Not a throughput test."""
from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.mixed_probe import (ROOT, VERSION, DiscoveryIndex, ClapTextEncoder, workload,
    read_events, verified_state, worker, join, strict_json, private_path, write_json, require,
    percentile, file_hash, BANK)
from bench.discovery.cache_probe import ROUTE, request, MODEL_VERSION


class Signal:
    def __init__(self, encoder):
        self.encoder = encoder
        self.started = threading.Event()

    def encode(self, text):
        self.started.set()
        return self.encoder.encode(text)


def fetch(token, text, tracks):
    start = time.monotonic_ns()
    code, _, body = request(ROUTE, token, dict(query=dict(kind='text', text=text),
                                               retrieval_mode='segment', top_k=10))
    ms = (time.monotonic_ns()-start)/1e6
    value = strict_json(body)
    data = value['data']
    require(code in (200,503))
    if code == 200:
        require(value['code'] == 200 and data['index_version'] == VERSION
                and data['model_version'] == MODEL_VERSION and data['engine_kind']=='clap_identity'
                and data['retrieval_mode']=='segment' and len(data['results']) == len(tracks)
                and {r['track_id'] for r in data['results']} == set(tracks))
    return dict(id=data['request_id'], status=code, ok=code==200, ms=ms), data.get('results')


def main():
    run = private_path(Path(os.environ['B_RUN']), 'b', directory=True)
    prompts = workload()
    assets = ROOT/'.local/b/mus068/assets'
    index = DiscoveryIndex(run.parent/'index-01/manifest.json')
    require(index.meta['index_version'] == VERSION)
    model = ClapTextEncoder(assets/'model/music_audioset_epoch_15_esc_90.14.pt', assets/'hf-cache')
    model.verify_index(index)
    logger = logging.getLogger('sonora.discovery')
    logger.addHandler(logging.FileHandler(run/'worker.log',mode='x'))
    logger.setLevel(logging.INFO)
    logger.propagate = False
    _, actors, tracks = verified_state(os.environ['B_MYSQL'])
    require(set(index.tracks) == set(tracks))
    token = actors['reader'][1]
    reference, samples, cases = {}, [], []
    for block, wait in enumerate((0,500,500,0)):
        signal = Signal(model)
        with worker(index, signal, 128, wait_ms=wait), ThreadPoolExecutor(1) as pool:
            priming, hot = fetch(token,prompts[0],tracks)
            require(priming['ok'])
            for i in range(6):
                q = 8 + 6*(block//2) + i
                signal.started.clear()
                future = pool.submit(fetch,token,prompts[q],tracks)
                require(signal.started.wait(8), 'First request failed to enter encoder')
                second, repeated = fetch(token,prompts[0],tracks)
                first, cold = future.result(timeout=10)
                require(first['ok'] and cold == reference.setdefault(q,cold))
                require(not second['ok'] or repeated == hot)
                samples.extend([first,second])
                cases.append((block, wait, q, first, second))
    events = read_events(run/'java.log',run/'worker.log')
    evidence = join(samples,events,set())
    require(not evidence['missing_rpc_or_worker'] and not evidence['other_503'])
    rows = []
    for block,wait,q,first,second in cases:
        a, b = [events['worker'][s['id']] for s in (first,second)]
        require(a['text_cache']=='miss' and
                (b.get('text_cache')=='hit' if second['ok'] else not b['admitted']))
        rows.append(dict(block=block, wait_ms=wait, q=q, first_ms=first['ms'], hot_ms=second['ms'],
                         hot_status=second['status'], hot_admission_ns=b['admission_ns']))
    summary = {}
    for wait in (0,500):
        group = [r for r in rows if r['wait_ms']==wait]
        ok = [r for r in group if r['hot_status']==200]
        summary[str(wait)] = dict(sent=len(group), hot_ok=len(ok), busy=len(group)-len(ok),
            first_p95_ms=percentile([r['first_ms'] for r in group],95),
            hot_ok_p95_ms=percentile([r['hot_ms'] for r in ok],95),
            hot_admission_p95_ms=percentile([r['hot_admission_ns']/1e6 for r in group],95))
    result = dict(summary=summary, observations=rows, evidence=evidence,
                  bank_sha256=file_hash(BANK), identical_first_pairs=len(reference),
                  logs={f:file_hash(run/f) for f in ('worker.log','java.log')})
    write_json(run/'contention.json',result)
    print(summary,flush=True)


if __name__ == '__main__':
    main()
