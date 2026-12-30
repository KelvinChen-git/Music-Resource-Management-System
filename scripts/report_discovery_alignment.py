"""Public, stdlib-only recomputation of the frozen MUS-079 paired experiment."""
import argparse
from hashlib import sha256
from itertools import product
import json
from math import ceil, isfinite
from pathlib import Path
from statistics import median

DOCS = Path(__file__).resolve().parents[1]/'docs/verification'


def plan():
    raw = (DOCS/'MUS-079-plan.json').read_bytes()
    if sha256(raw).hexdigest() != '8aca1249db73118bec555cbec92d8b722579e621742428df5770f4f0160d783d':
        raise ValueError('Protocol changed')
    return json.loads(raw)


def group(rows, tolerance):
    hits = [r for r in rows if r['top1']]
    result = dict(n=len(rows), top1=len(hits), accepted=sum(r['estimate_ms'] is not None for r in rows),
                  false_accepts=sum(r['negative_ms'] is not None for r in rows))
    for method in ('clap', 'refined'):
        errors = []
        for r in hits:
            start = r['estimate_ms'] if method == 'refined' else None
            errors.append(abs((r['clap_ms'] if start is None else start) - r['start_ms']))
        result[method] = dict(joint=sum(e <= tolerance for e in errors),
                              median_error_ms=median(errors) if errors else None,
                              max_error_ms=max(errors, default=None))
    return result


def summarize(report):
    cfg = plan()
    rows = report['queries']
    if report['schema'] != 'sonora-alignment-v1' or report['feature_sha256'] != cfg['feature_sha256']:
        raise ValueError('Unexpected experiment')
    expected = {(s, i, f, t) for s in ('regression', 'unseen')
                for i, f, t in product((1, 2), cfg['formats'], cfg[s])}
    prior = json.loads((DOCS/'MUS-078.json').read_bytes())
    previous = {(r['recording'], r['format'], r['start_ms']): r for r in prior['queries']}
    metadata = report['references']
    if len(metadata) != 2:
        raise ValueError('Expected two recordings')
    replay = 0
    for r in rows:
        key = r['split'], r['recording'], r['format'], r['start_ms']
        if key not in expected:
            raise ValueError('Unexpected or duplicate measurement')
        expected.remove(key)
        if type(r['top1']) is not bool or r['clap_ms'] < 0 or r['clap_ms'] % 5000:
            raise ValueError('Invalid baseline')
        if key[0] == 'regression':
            old = previous[key[1:]]
            replay += r['top1'] and old['rank'] == 1 and r['clap_ms'] == old['matched_start_ms']
        first = key[1] if r['top1'] else 3-key[1]
        for field, prefix, number in [('estimate_ms', '', first), ('negative_ms', 'negative_', 3-key[1])]:
            pos = r[field]
            score, margin = r[prefix+'score'], r[prefix+'margin']
            if not isfinite(score) or not isfinite(margin):
                raise ValueError('Invalid score')
            if (pos is not None) != (score >= cfg['min_score'] and margin >= cfg['min_margin']):
                raise ValueError('Inconsistent confidence gate')
            if pos is not None and (type(pos) is not int or pos < 0 or pos % cfg['hop_ms']
                                    or (pos + cfg['duration_ms']) * 48 > metadata[number-1]['samples']):
                raise ValueError('Invalid interval')
    if expected:
        raise ValueError('Incomplete paired experiment')
    result = dict(replayed_078=replay, bytes=sum(x['signature_bytes'] for x in metadata),
                  build_ms=round(sum(x['build_ms'] for x in metadata), 3))
    for split in ('regression', 'unseen'):
        subset = [r for r in rows if r['split'] == split]
        result[split] = {f: group([r for r in subset if r['format'] == f], cfg['tolerance_ms'])
                         for f in cfg['formats']}
    for metric in ('encode_ms', 'search_ms', 'extra_ms'):
        data = sorted(r[metric] for r in rows)
        if not all(isfinite(x) and x >= 0 for x in data):
            raise ValueError('Invalid timing')
        result[metric] = dict(median=round(median(data), 4), p95=data[ceil(.95*len(data))-1])
    return result


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('report', type=Path)
    print(json.dumps(summarize(json.loads(cli.parse_args().report.read_bytes())), indent=2))
