"""Constant-arrival check after paired inference passes. Dedicated B loopback only."""
import csv
import logging
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.cache_probe import (ROOT, MODEL_VERSION, VERSION, verified_state, worker,
    read_events, join, file_hash, write_json, private_path, require, strict_json, query, run_load,
    DiscoveryIndex, ClapTextEncoder)
from bench.discovery.padding_probe import BANK_SHA, LIMIT
from bench.discovery.mixed_probe import BANK, workload


def main():
    run = private_path(Path(os.environ['B_RUN']), 'b', directory=True)
    prior = private_path(Path(sys.argv[1]), 'b', directory=True)
    report = strict_json((prior/'padding.json').read_bytes())
    require(prior.parent == run.parent and report['pairs_sha256'] == file_hash(prior/'pairs.csv')
            and report['bank_sha256'] == file_hash(BANK) == BANK_SHA
            and report['all_pairs']['pairs']==207 and max(report['all_pairs']['max_errors'].values())<=LIMIT)
    assets = ROOT/'.local/b/mus068/assets'
    index = DiscoveryIndex(run.parent/'index-01/manifest.json')
    require(index.meta['index_version']==VERSION and index.meta['model_version']==MODEL_VERSION)
    logger = logging.getLogger('sonora.discovery')
    logger.addHandler(logging.FileHandler(run/'worker.log',mode='x'))
    logger.setLevel(logging.INFO)
    logger.propagate = False
    pins = {tid:dict(sha=row['content_sha256'], duration=row['duration_ms'])
            for tid,row in index.tracks.items()}
    plan = workload()[8:129]
    require(len(set(plan))==121)
    encoder = ClapTextEncoder(assets/'model/music_audioset_epoch_15_esc_90.14.pt',assets/'hf-cache')
    encoder.verify_index(index)
    summaries, public, seen = [], [], set()
    for arm in ('fixed','short'):
        folder = run/arm
        encoder.trim_padding = arm=='short'  # previous server has stopped; no shared cache
        with worker(index,encoder,0):
            _, actors, tracks = verified_state(os.environ['B_MYSQL'])
            require(set(tracks)==set(pins))
            token = actors['reader'][1]
            for i in range(4):
                query(token,i)
            samples, stats = run_load(folder,token,pins,run.parent/'k6',plan=plan,duration=60,rate=2)
        events = read_events(run/'java.log',run/'worker.log')
        stats.update(join(samples,events,seen))
        stats.update(arm=arm, samples_sha256=file_hash(folder/'samples.log'),
                     summary_sha256=file_hash(folder/'summary.json'))
        for s in sorted(samples,key=lambda s:s['iteration']):
            i = s['iteration']
            require(i==s['query'] and 0<=i<len(plan))
            entry = events['worker'].get(s['id'])
            if s['ok']:
                require(entry['text_cache']=='off')
            busy = bool(s['status']==503 and entry and not entry['admitted']
                        and entry['status']==503 and s['id'] in events['rpc'])
            public.append(dict(arm=arm,q=8+i,status=s['status'],ok=s['ok'],busy=busy,ms=s['ms'],
                               encoding_ms=s['stages']['query_encoding'] if s['ok'] else ''))
        summaries.append(stats)
        write_json(folder/'result.json',stats)
        print(arm,stats['valid_responses'],stats['sent'],stats['busy_503'],stats['p95_ms'],flush=True)
    with (run/'load.csv').open('x',newline='') as out:
        w = csv.DictWriter(out,fieldnames=public[0],lineterminator='\n')
        w.writeheader()
        w.writerows(public)
    write_json(run/'load.json',dict(rounds=summaries, rps=2, load_sha256=file_hash(run/'load.csv'),
               bank_sha256=BANK_SHA, private_logs={f:file_hash(run/f) for f in ('java.log','worker.log')}))


if __name__ == '__main__':
    main()
