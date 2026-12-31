"""Public MUS-080 paired recomputation, Python standard library only."""
from hashlib import sha256
import itertools
import json
from math import ceil, isfinite
from pathlib import Path
from statistics import median
import sys

from report_discovery_alignment import DOCS, plan as prior_plan


def plan():
    raw = (DOCS/'MUS-080-plan.json').read_bytes()
    if sha256(raw).hexdigest() != '134f380501867c8d856c19373deb08f9c100b18a631508f3bfc72aa83aac8d78':
        raise ValueError('Protocol changed')
    return {**prior_plan(), **json.loads(raw)}


def cases(cfg):
    for split in ('regression', 'unseen', 'nonoverlap_ms', 'phase_sweep_ms', 'noisy_mp3_ms'):
        noisy = split == 'noisy_mp3_ms'
        for number, start, fmt, snr in itertools.product(
                (1, 2), cfg[split], ['MP3'] if noisy else cfg['formats'], cfg['snr_db'] if noisy else [None]):
            yield split, number, start, fmt, snr


def check(condition):
    if not condition:
        raise ValueError('Inconsistent MUS-080 experiment')


def validate(data, cfg):
    old = json.loads((DOCS/'MUS-079.json').read_bytes())
    check(data['schema'] == 'mus080-v1' and data['features'] == cfg['feature_sha256']
          and data['index'] == old['index'] and data['model'] == old['model']
          and data['manifest'] == old['manifest_sha256'])
    check(data['samples'] == [r['samples'] for r in old['references']]
          and data['reference_bytes'] == sum(r['signature_bytes'] for r in old['references'])
          and data['wave_bytes'] == sum(4*ceil(n/24) for n in data['samples']))
    expected = set(cases(cfg))
    replay = {(r['split'], r['recording'], r['start_ms'], r['format']): r for r in old['queries']}
    for r in data['rows']:
        key = r['split'], r['recording'], r['start'], r['format'], r['snr']
        check(key in expected and type(r['top1']) is bool and 0 < r['encode_ms'] < float('inf'))
        expected.remove(key)
        first = key[1] if r['top1'] else 3-key[1]
        check(type(r['clap']) is int and 0 <= r['clap'] < data['samples'][first-1]/48
              and r['clap'] % 5000 == 0)
        if key[0] in ('regression', 'unseen'):
            prior = replay.pop(key[:4])
            check((r['top1'], r['clap'], r['positive']['single']['pos'], r['negative']['single']['pos'])
                  == (prior['top1'], prior['clap_ms'], prior['estimate_ms'], prior['negative_ms']))
        for side, number in [('positive', first), ('negative', 3-key[1])]:
            d = r[side]
            check(('wave' in d) == (key[4] is not None and d['dual']['pos'] is None))
            for name, step in [('single', 10), ('dual', 5), ('wave', 1)]:
                if name == 'wave' and name not in d:
                    continue
                x = d[name]
                pos = x['pos']
                check(0 < x['ms'] < float('inf'))
                check(pos is None or (type(pos) is int and pos >= 0 and pos % step == 0
                      and (pos+10000)*48 <= data['samples'][number-1]))
                if name != 'wave':
                    check(isfinite(x['score']) and isfinite(x['gap']))
                    check((pos is not None) == (x['score'] >= cfg['min_score']
                                                and x['gap'] >= cfg['min_margin']))
    check(not expected and not replay)


def metrics(rows, method):
    errors, times = [], []
    accepted = false = wrong = 0
    for row in rows:
        positive, negative = row['positive'], row['negative']
        key = 'dual' if method == 'combined' else method
        def result(side):
            return side['wave'] if method == 'combined' and 'wave' in side else side[key]
        pos = result(positive)['pos']
        accepted += pos is not None
        false += result(negative)['pos'] is not None
        wrong += pos is not None and (not row['top1'] or abs(pos-row['start']) > 2500)
        if row['top1']:
            errors.append(abs((row['clap'] if pos is None else pos)-row['start']))
        elapsed = positive[key]['ms']
        if method == 'combined' and 'wave' in positive:
            elapsed += positive['wave']['ms']
        times.append(elapsed)
    return dict(n=len(rows), top1=len(errors), joint=sum(e <= 2500 for e in errors),
                within5=sum(e <= 5 for e in errors), accepted=accepted, wrong=wrong, false=false,
                median=median(errors) if errors else None, worst=max(errors, default=None),
                p95_ms=round(sorted(times)[ceil(.95*len(times))-1], 3))


def summarize(data):
    validate(data, plan())
    rows = data['rows']
    groups = {}
    for r in rows:
        groups.setdefault(r['split'], []).append(r)
    groups['all'] = rows
    return {s: {m: metrics(batch, m) for m in ('single', 'dual', 'combined')
                if m != 'combined' or s == 'noisy_mp3_ms'} for s, batch in groups.items()}


if __name__ == '__main__':
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DOCS/'MUS-080.json'
    print(json.dumps(summarize(json.loads(path.read_bytes())), indent=2))
