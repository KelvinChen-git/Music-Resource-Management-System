"""Offline recomputation from the published, de-identified CP3 timings; standard library only."""
import csv
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT/'docs/verification'
NAME = 'MUS-071-CP3'


def check(condition):
    if not condition:
        raise ValueError('MUS-071 CP3 measurement or digest mismatch')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(name, expected):
    path = DOCS / name
    check(digest(path) == expected)
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def quantiles(values):
    check(all(math.isfinite(v) and v >= 0 for v in values))
    times = sorted(values)
    return {f'p{p}': round(times[math.ceil(len(times)*p/100)-1], 3) if times else None
            for p in (50, 95, 99)}


def verify_pairs(summary):
    pairs = rows(NAME+'.csv', summary['pairs_sha256'])
    check([int(r['q']) for r in pairs] == list(range(207)))
    check([int(r['tokens']) for r in pairs[200:206]] == [3,77,78,128,255,256])
    check(all(2 <= int(r['tokens']) <= 256 and int(r['short_first']) == i//50 % 2
              for i, r in enumerate(pairs)))
    check(summary['tolerance'] == 1e-5)
    for group, subset in [('load', pairs[:200]), ('controls', pairs[200:]), ('all_pairs', pairs)]:
        stats = summary[group]
        check(stats['pairs'] == len(subset))
        for key in ('fixed_ms','short_ms','fixed_encoding_ms','short_encoding_ms'):
            check(quantiles([float(r[key]) for r in subset]) == stats['times'][key])
        for key in ('vector_max_abs','cosine_error','segment_error','whole_error'):
            errors = [float(r[key]) for r in subset]
            check(all(0 <= e <= 1e-5 for e in errors) and max(errors) == stats['max_errors'][key])
    return summary['load']['times']


def verify_load(summary):
    cases = rows(NAME+'-load.csv', summary['load_sha256'])
    check(summary['rps'] == 2 and [s['arm'] for s in summary['rounds']] == ['fixed','short'])
    output = {}
    for s in summary['rounds']:
        data, cases = cases[:s['sent']], cases[s['sent']:]
        check(len(data) == s['sent'] > 0 and all(r['arm']==s['arm'] for r in data))
        ids = [int(r['q']) for r in data]
        check(ids == sorted(set(ids)) and 8 <= min(ids) <= max(ids) <= 128)
        good = [r for r in data if r['ok']=='True']
        check(len(good)==s['valid_responses'] and all(r['status']=='200' for r in good))
        check(sum(r['busy']=='True' for r in data)==s['busy_503'])
        check(sum(r['status']=='503' for r in data)==s['http_503'])
        check(len(good)/60 == s['ok_rps'] and s['duration_s']==60)
        check((len(data)-len(good))/len(data)==s['error_rate'])
        times = quantiles([float(r['ms']) for r in good])
        check(all(s[k+'_ms']==v for k,v in times.items()))
        check(quantiles([float(r['encoding_ms']) for r in good])['p95']==s['query_encoding_p95_ms'])
        output[s['arm']] = dict(sent=len(data), valid=len(good), busy=s['busy_503'], times=times)
    check(not cases)
    return output


if __name__ == '__main__':
    report = json.loads((DOCS/(NAME+'.json')).read_bytes())
    check(digest(Path(__file__).with_name('load200.json')) ==
          report['paired']['bank_sha256'] == report['load']['bank_sha256'])
    print(json.dumps(dict(paired_ms=verify_pairs(report['paired']),
                          k6=verify_load(report['load'])), indent=2))
