"""Recalculate the CP6 repeat from the public rows. No model or services required."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.verify_guarded import (REPORT as CP5, metrics, percentile, verify_batch,
                                           verify as verify_previous)

REPORT = CP5.with_name('MUS-071-CP6')
ORDER = (0, 150, 150, 0)


def require(ok):
    if not ok:
        raise ValueError('Invalid CP6 evidence')


def admission(rows, limit):
    allowed = {'immediate', 'waited', 'full', 'timeout'} if limit else {'immediate', 'busy'}
    for r in rows:
        outcome = r['outcome']
        require(int(r['wait_ms']) == limit and outcome in allowed and int(r['admission_ns']) >= 0)
        require((r['status'] == '200') == (outcome in ('immediate', 'waited')))
        if outcome == 'timeout':
            require(int(r['admission_ns']) >= limit * 1_000_000)
    return dict(Counter(r['outcome'] for r in rows))


def summarize(rows):
    stats = metrics(rows)
    waits = [int(r['admission_ns'])/1e6 for r in rows if r['outcome'] == 'waited']
    return dict(**stats, waited=len(waits), wait_p50_ms=percentile(waits, 50),
                wait_p95_ms=percentile(waits, 95), within_300=sum(
                    r['status'] == '200' and float(r['ms']) <= 300 for r in rows))


def verify(report=REPORT):
    verify_previous()
    old = json.loads(CP5.with_suffix('.json').read_text())
    data = json.loads(report.with_suffix('.json').read_text())
    require(all(data[k] == old[k] for k in ('plan_sha256', 'bank_sha256', 'feature_sha256',
                                             'model_version', 'index_version')))
    require(data['manifest_sha256'] == data['build']['manifest_sha256'])
    require(data['build']['feature_sha256'] == data['feature_sha256'])
    require(data['runtime']['working_tree_dirty'] is False)
    fault = data['revocation']
    require(fault['reserved_permit'] is True and fault['wait_limit_ms'] == 500 and fault['admission_ns'] > 0)
    require([fault[k] for k in ('candidates','returned','revoked_media','restored_media','restored_results')]
            == [2, 1, 404, 206, 2])
    with CP5.with_suffix('.csv').open(newline='') as f:
        plan = [(r['lang'], r['offset'], r['target'], r['tokens']) for r in csv.DictReader(f)
                if r['phase'] == 'serial' and r['arm'] == 'fixed']
    table = report.with_suffix('.csv')
    require(hashlib.sha256(table.read_bytes()).hexdigest() == data['rows_sha256'])
    with table.open(newline='') as f:
        records = list(csv.DictReader(f))
    baseline = records[:90]
    require(admission(baseline, 0) == {'immediate':90})
    for i, r in enumerate(baseline):
        require(r['phase'] == 'serial' and r['arm'] == 'fixed' and r['i'] == str(i))
        require((r['lang'], r['offset'], r['target'], r['tokens']) == plan[i])
        require(r['busy'] == r['recheck'] == '0' and float(r['score_error']) == 0)
        require(0 <= float(r['ms']) < float('inf') and 0 <= float(r['encoding_ms']) < float('inf'))
    rounds = []
    start = 90
    for i, (limit, saved) in enumerate(zip(ORDER, data['rounds'], strict=True), 1):
        rows = records[start:start+saved['sent']]
        start += len(rows)
        require(saved['arm'] == f'round-{i}' and saved['wait_ms'] == limit)
        require(all(r['phase'] == 'load' and r['arm'] == saved['arm'] for r in rows))
        require(admission(rows, limit) == saved['outcomes'])
        verify_batch(rows, 'load', 'guarded', plan, saved)
        admission_ms = [int(r['admission_ns'])/1e6 for r in rows if r['status'] == '200']
        require(percentile(admission_ms, 95) == saved['successful_p95_ms']['admission'])
        rounds.append(rows)
    require(start == len(records))
    # Unmatched boundary iterations remain in per-arm totals, never invent a peer.
    pairs = list(zip(rounds[0], rounds[1])) + list(zip(rounds[3], rounds[2]))
    common = [(a,b) for a,b in pairs if a['status'] == b['status'] == '200']
    return dict(rounds=[summarize(rows) for rows in rounds],
                by_limit={str(limit):summarize([r for rows in rounds for r in rows if int(r['wait_ms']) == limit])
                          for limit in (0, 150)},
                paired=dict(n=len(pairs), outcomes=dict(Counter(a['status']+'_'+b['status'] for a,b in pairs)),
                            both_success_p95_ms=[percentile([float(p[j]['ms']) for p in common], 95)
                                                 for j in (0,1)]))


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2))
