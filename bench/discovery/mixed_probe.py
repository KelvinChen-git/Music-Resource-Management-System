"""MUS-071 CP2. Run under restore_discovery_b.py run, on the private B slot only."""
import logging
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.cache_probe import (ROOT, HERE, QUERIES, VERSION, DiscoveryIndex, ClapTextEncoder,
    query, verified_state, worker, run_load, traced, private_path, require, file_hash, write_json,
    read_events, join, strict_json)
from bench.discovery.probe import percentile

BANK = HERE/'load200.json'
# A 1 RPS k6 window occasionally includes the request right at the end.
CASES = [('hot', 0, 20), ('mixed', 0, 60), ('mixed', 500, 60),
         ('first0', 0, 60), ('first1', 0, 60), ('first2', 0, 60)]


def schedule(kind, seconds):
    if kind == 'hot':
        return [i % 8 for i in range(seconds+1)]
    if kind == 'mixed':
        # 12 more unseen inputs, then a subset from the first-only cases.
        return [(180+i//2) % 192 + 8 if i % 2 == 0 else (i//2) % 8
                for i in range(seconds+1)]
    start = 8 + 60 * int(kind[-1])
    return list(range(start, start+seconds+1))


def workload():
    prompts = strict_json(BANK.read_bytes())
    require(len(set(prompts)) == len(prompts) == 200 and prompts[:8] == QUERIES)
    require(all(q.strip() == q and 0 < len(q) <= 1000 for q in prompts))
    return prompts


def observations(samples, events, ids, seconds):
    require(len(samples) in (seconds, seconds+1) and
            sorted(s['iteration'] for s in samples) == list(range(len(samples))),
            'Incomplete 1 RPS schedule')
    rows = []
    for sample in sorted(samples, key=lambda s:s['iteration']):
        i = sample['iteration']
        require(sample['query'] == i)
        entry = events['worker'].get(sample['id'])
        expected = 'hit' if ids[i] < 8 else 'miss'
        row = dict(i=i, q=ids[i], status=sample['status'], ms=sample['ms'], ok=sample['ok'])
        if sample['ok']:
            require(entry and entry.get('text_cache') == expected, 'Unexpected encoding path')
            require(re.fullmatch('[0-9a-f]{64}', sample.get('resultHash', '')), 'Missing result digest')
            row.update(path=expected, results=sample['resultHash'], encode_ms=sample['stages']['query_encoding'])
        else:
            row['path'] = ('busy' if entry and entry['admitted'] is False and sample['status']==503
                           and entry['status']==503 else 'error')
        if entry:
            row['admission_ns'] = entry['admission_ns']
        rows.append(row)
    return rows


def group(rows):
    successes = [r for r in rows if r['ok']]
    return dict(sent=len(rows), valid=len(successes), busy=sum(r['path']=='busy' for r in rows),
                p95_ms=percentile([r['ms'] for r in successes], 95),
                encoding_p95_ms=percentile([r['encode_ms'] for r in successes], 95),
                admission_p95_ms=percentile([r['admission_ns']/1e6 for r in successes], 95))

def compare(left, right):
    shared = min(len(left), len(right))
    same = 0
    for a, b in zip(left, right):
        require((a['i'], a['q']) == (b['i'], b['q']), 'Mixed inputs differ')
        if a['ok'] and b['ok']:
            require(a['results'] == b['results'], 'Ranked results changed')
            same += 1
    require(same > 0, 'No paired successes')
    return dict(common_iterations=shared, identical_success_pairs=same,
                gained=sum(not a['ok'] and b['ok'] for a,b in zip(left,right)),
                lost=sum(a['ok'] and not b['ok'] for a,b in zip(left,right)))


def main():
    prompts = workload()
    run = private_path(Path(os.environ['B_RUN']), 'b', directory=True)
    root = run.parent
    mysql = os.environ['B_MYSQL']
    assets = ROOT/'.local/b/mus068/assets'
    index = DiscoveryIndex(root/'index-01/manifest.json')
    require(index.meta['index_version'] == VERSION and index.meta['engine_kind'] == 'clap_identity')
    encoder = ClapTextEncoder(assets/'model/music_audioset_epoch_15_esc_90.14.pt', assets/'hf-cache')
    encoder.verify_index(index)
    logger = logging.getLogger('sonora.discovery')
    logger.addHandler(logging.FileHandler(run/'worker.log',mode='x'))
    logger.setLevel(logging.INFO)
    logger.propagate = False
    pins = {tid:dict(sha=row['content_sha256'], duration=row['duration_ms'])
            for tid,row in index.tracks.items()}
    rows, seen, issued, mixed = [], set(), set(), []
    for kind, wait, seconds in CASES:
        ids = schedule(kind, seconds)
        folder = run/f'{kind}-{wait}'
        with worker(index, encoder, 128, wait_ms=wait):
            _, actors, tracks = verified_state(mysql)
            require(set(tracks) == set(pins))
            token = actors['reader'][1]
            prime = [query(token,i) for i in range(8)]
            samples, stats = run_load(folder, token, pins, root/'k6',
                                      plan=[prompts[i] for i in ids], duration=seconds)
        events = read_events(run/'java.log',run/'worker.log')
        for data in prime:
            traced(events,data,'miss')
        stats.update(join(samples,events,seen))
        details = observations(samples, events, ids, seconds)
        issued.update(r['q'] for r in details)
        require(group(details)['busy'] == stats['busy_503'])
        stats.update(kind=kind, wait_ms=wait, hot=group([r for r in details if r['q'] < 8]),
                     first=group([r for r in details if r['q'] >= 8]),
                     samples_sha256=file_hash(folder/'samples.log'),
                     summary_sha256=file_hash(folder/'summary.json'))
        write_json(folder/'observations.json', details)
        write_json(folder/'result.json', stats)
        print(folder.name, stats['valid_responses'], stats['sent'], stats['busy_503'], stats['p95_ms'], flush=True)
        rows.append(stats)
        if kind == 'mixed':
            mixed.append(details)
    require(issued == set(range(200)))
    result = dict(bank_sha256=file_hash(BANK), distinct_issued=len(issued), capacity=128,
                  paired=compare(*mixed), rounds=rows)
    write_json(run/'comparison.json',result)
    print(result['paired'],flush=True)


if __name__ == '__main__':
    main()
