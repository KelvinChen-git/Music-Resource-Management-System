"""Recompute CP4 aggregates using only the public query bank and paired metrics."""
import csv
import hashlib
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPORT = HERE.parents[1]/'docs/verification/MUS-071-CP4'
LANGS = ('en', 'zh', 'ja', 'ko', 'fr', 'es')
TARGETS = (1, 96, 192)


def check(ok):
    if not ok:
        raise ValueError('CP4 digest, coverage or metric mismatch')


def stats(rows):
    lengths = [int(r['tokens']) for r in rows]
    out = {'pairs':len(rows), 'tokens':[min(lengths), max(lengths)]}
    for k in ('fixed_ms', 'trim_ms'):
        values = sorted(float(r[k]) for r in rows)
        check(all(math.isfinite(v) and v > 0 for v in values))
        out[k] = {f'p{p}':round(values[math.ceil(len(values)*p/100)-1], 3) for p in (50, 95)}
    return out


def verify():
    report = json.loads(REPORT.with_suffix('.json').read_text())
    table = REPORT.with_suffix('.csv')
    for path, key in [(table, 'rows_sha256'), (HERE/'multilingual.json', 'bank_sha256')]:
        check(hashlib.sha256(path.read_bytes()).hexdigest() == report[key])
    with table.open(newline='') as stream:
        rows = list(csv.DictReader(stream))
    check(len(rows) == 90 and {(r['lang'], int(r['offset']), int(r['target'])) for r in rows}
          == {(lang, i, t) for lang in LANGS for i in range(5) for t in TARGETS})
    check(all(max(2, int(r['target'])) <= int(r['tokens']) <= 256 for r in rows))
    check(set(report['overflow_tokens']) == set(LANGS) and min(report['overflow_tokens'].values()) > 256)
    check(report['all'] == stats(rows))
    for key, values in [('target', TARGETS), ('language', LANGS)]:
        field = 'lang' if key == 'language' else key
        check(report['by_'+key] == {str(v):stats([r for r in rows if r[field] == str(v)]) for v in values})
    prefixes = [d+'_'+m for d in ('real', 'synthetic', 'control') for m in ('segment', 'whole_track')]
    check(report['limit'] == 1e-5 and report['recheck_gap'] == 2e-5)
    for key in ['vector_error', 'cosine_error'] + [p+'_max_score_error' for p in prefixes]:
        errors = [float(r[key]) for r in rows]
        check(all(0 <= e <= report['limit'] for e in errors) and max(errors) == report['maxima'][key])
    for prefix in prefixes:
        for name in ('changed', 'recheck'):
            key = prefix+'_'+name
            flags = [int(r[key]) for r in rows]
            check(set(flags) <= {0, 1} and sum(flags) == report['counts'][key])
        check(all(int(r[prefix+'_changed']) <= int(r[prefix+'_recheck']) for r in rows))
        if prefix.startswith('control_'):
            check(report['counts'][prefix+'_recheck'] == len(rows))
    return report['all']


if __name__ == '__main__':
    print(verify())
