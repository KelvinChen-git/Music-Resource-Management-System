"""Recompute MUS-083 measurements without the model, media, or third-party packages."""
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from math import ceil, isfinite
from pathlib import Path
import sys

from report_discovery_dual import DOCS, cases, plan, validate


def observations():
    raw = (DOCS/'MUS-083-plan.json').read_bytes()
    if sha256(raw).hexdigest() != 'cafd2fd80e6d9bed83f102f74e4b71a5a0624f43f098a01dca7b2a05a91dd4dc':
        raise ValueError('Protocol changed')
    cfg = json.loads(raw)
    yield from cases(plan())
    for i, start, fmt in product((1, 2), cfg['new_ms'], cfg['formats']):
        yield 'new', i, start, fmt, None


def check(ok):
    if not ok:
        raise ValueError('Invalid MUS-083 evidence')


def verify(report):
    old = json.loads((DOCS/'MUS-080.json').read_bytes())
    validate(old, plan())
    check(report['schema'] == 'mus083-v1' and all(report[k] == old[k] for k in
          ('index', 'model', 'features', 'manifest', 'samples', 'reference_bytes')))
    prior = {(r['split'], r['recording'], r['start'], r['format'], r['snr']): r for r in old['rows']}
    pending = set(observations())
    for row in report['rows']:
        case = tuple(row['case'])
        check(case in pending and type(row['top1']) is bool)
        pending.remove(case)
        source = case[1]
        first = source if row['top1'] else 3-source
        check(type(row['clap']) is int and row['clap'] % 5000 == 0
              and 0 <= row['clap'] < report['samples'][first-1]/48)
        if case in prior:
            prev = prior.pop(case)
            check(row['clap'] == prev['clap'] and row['top1'] == prev['top1'])
            for side in ('positive', 'negative'):
                check(row[side]['full'] == prev[side]['dual']['pos'])
        for side, number, repeats in [('positive', first, 2), ('negative', 3-source, 1)]:
            pair = row[side]
            samples = report['samples'][number-1]
            count = ((samples - 480000)//240 + 1)//2
            check(pair['bins'] == count and type(pair['evaluated']) is int)
            n = pair['evaluated']
            check((pair['mode'] == 'skip' and n == 0) or (pair['mode'] == 'sparse' and 1 <= n <= 64)
                  or (pair['mode'] == 'full' and n == count))
            for key in ('full', 'adaptive'):
                p = pair[key]
                check(p is None or (type(p) is int and p >= 0 and p % 5 == 0 and (p+10000)*48 <= samples))
            check(len(pair['ms']) == 2 and all(len(group) == repeats and
                  all(type(t) in (int, float) and isfinite(t) and t > 0 for t in group) for group in pair['ms']))
    check(not prior and not pending)
    check(len(report['peak_bytes']) == 2 and all(len(pair) == 2 and all(type(n) is int and n > 0
          for n in pair) for pair in report['peak_bytes']))


def metrics(rows):
    output = {'n': len(rows), 'top1': sum(x['top1'] for x in rows)}
    for i, key in enumerate(('full', 'adaptive')):
        latency, hits = [], 0
        for r in rows:
            p = r['positive'][key]
            hits += r['top1'] and abs((r['clap'] if p is None else p)-r['case'][2]) <= 2500
            latency.extend(r['positive']['ms'][i])
        latency.sort()
        output[key] = dict(joint=hits, fallback=sum(r['positive'][key] is None for r in rows),
                           false_accepts=sum(r['negative'][key] is not None for r in rows),
                           p50=latency[ceil(len(latency)*.5)-1], p95=latency[ceil(len(latency)*.95)-1])
    for side in ('positive', 'negative'):
        pairs = [r[side] for r in rows]
        output[side] = dict(mismatches=sum(p['full'] != p['adaptive'] for p in pairs),
                            routes=dict(Counter(p['mode'] for p in pairs)),
                            evaluated=sum(p['evaluated'] for p in pairs), possible=sum(p['bins'] for p in pairs))
    return output


def summarize(report):
    verify(report)
    rows = report['rows']
    return dict(replay=metrics([r for r in rows if r['case'][0] != 'new']),
                new=metrics([r for r in rows if r['case'][0] == 'new']),
                all=metrics(rows), peak_bytes=report['peak_bytes'])


if __name__ == '__main__':
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DOCS/'MUS-083.json'
    print(json.dumps(summarize(json.loads(path.read_bytes())), indent=2))
