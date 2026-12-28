"""Recompute the public CP5 data without running the private stack."""
import csv
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT/'docs/verification/MUS-071-CP5'
ARMS = ('fixed', 'guarded')


def check(ok):
    if not ok:
        raise ValueError('Invalid CP5 coverage, digest or metric')


def percentile(values, p):
    return round(sorted(values)[math.ceil(len(values)*p/100)-1], 3) if values else None


def metrics(rows):
    good = [r for r in rows if r['status'] == '200']
    failed = [r for r in rows if r['status'] != '200']
    ms = [float(r['ms']) for r in good]
    return dict(sent=len(rows), valid_responses=len(good), busy_503=len(failed),
                rechecks=sum(r['recheck'] == '1' for r in good),
                failed_p95_ms=percentile([float(r['ms']) for r in failed], 95),
                max_score_error=max(float(r['score_error']) for r in good) if good else None,
                query_encoding_p95_ms=percentile([float(r['encoding_ms']) for r in good], 95),
                **{f'p{p}_ms':percentile(ms, p) for p in (50, 95, 99)})


def verify_batch(rows, phase, arm, plan, saved):
    check(len(rows) in ((90,) if phase == 'serial' else (120, 121)))
    for i, r in enumerate(rows):
        key = (r['lang'], r['offset'], r['target'], r['tokens'])
        check(int(r['i']) == i and key == plan[i % 90])
        check(math.isfinite(float(r['ms'])) and float(r['ms']) >= 0)
        if r['status'] == '503':
            check(phase == 'load' and r['busy'] == '1')
            check(r['encoding_ms'] == r['recheck'] == r['score_error'] == '')
        else:
            check(r['status'] == '200' and r['busy'] == '0' and r['recheck'] in ('0', '1'))
            check(arm == 'guarded' or r['recheck'] == '0')
            check(0 <= float(r['score_error']) <= 1e-5)
            check(math.isfinite(float(r['encoding_ms'])) and float(r['encoding_ms']) >= 0)
    stats = metrics(rows)
    keys = ('p95_ms', 'max_score_error', 'busy_503', 'rechecks') if phase == 'serial' else stats.keys()
    check(all(saved[k] == stats[k] for k in keys))
    check(saved['other_503'] == saved['missing_rpc_or_worker'] == 0)
    if phase == 'load':
        check(saved['duration_s'] == 60 and saved['ok_rps'] == stats['valid_responses']/60)
        check(saved['dropped_iterations'] == saved['timeouts'] == saved['http_429'] == 0)
        check(saved['http_503'] == stats['busy_503'] and saved['error_rate'] == stats['busy_503']/len(rows))
        check(set(saved['cpu_seconds']) == {'python','java','mysql'} and saved['wall_s'] >= 60)
        check(all(math.isfinite(v) and v >= 0 for v in saved['cpu_seconds'].values()))
    return stats


def verify(report=REPORT):
    raw = json.loads(report.with_suffix('.json').read_text())
    cp4 = json.loads((ROOT/'docs/verification/MUS-071-CP4.json').read_text())
    for path, digest in [(report.with_suffix('.csv'), raw['rows_sha256']),
                         (Path(__file__).with_name('multilingual.json'), raw['bank_sha256'])]:
        check(hashlib.sha256(path.read_bytes()).hexdigest() == digest)
    check(raw['plan_sha256'] == cp4['plan_sha256'] and raw['feature_sha256'] == cp4['real']['feature_sha256'])
    with (ROOT/'docs/verification/MUS-071-CP4.csv').open(newline='') as f:
        lengths = {(r['lang'], r['offset'], r['target']):r['tokens'] for r in csv.DictReader(f)}
    plan = []
    for offset in range(5):
        order = ['1','96','192']
        pivot = offset % 3
        for lang in ('en','zh','ja','ko','fr','es'):
            for target in order[pivot:] + order[:pivot]:
                key = (lang, str(offset), target)
                plan.append((*key, lengths[key]))
    with report.with_suffix('.csv').open(newline='') as f:
        records = list(csv.DictReader(f))
    result = {}
    for phase in ('serial', 'load'):
        for arm in ARMS:
            rows = [r for r in records if (r['phase'],r['arm']) == (phase,arm)]
            key = phase+'_'+arm
            result[key] = verify_batch(rows, phase, arm, plan, raw['measures'][key])
            result[key]['busy_after_recheck'] = sum(
                prev['recheck'] == '1' and current['busy'] == '1'
                for prev, current in zip(rows, rows[1:]))
            result[key]['by_target'] = {k:metrics([r for r in rows if r['target'] == k])
                                        for k in ('1','96','192')}
    check(sum(v['sent'] for v in result.values()) == len(records))
    return result


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2))
