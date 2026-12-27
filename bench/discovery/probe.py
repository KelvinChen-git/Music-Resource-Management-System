"""Probe the two-track MUS-069 B environment. No external targets or retries."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'scripts'))
from discovery_real_smoke import QUERY, ROUTE, request, strict_json, verified_state
from discovery_build import DiscoveryIndex, file_hash, new_output, private_path, require, write_json


def percentile(values, p):
    if not values:
        return None
    return round(sorted(values)[math.ceil(len(values) * p / 100) - 1], 3)


def summarize(samples, metrics, *, duration=60):
    require(duration in (20, 60))
    sent = len(samples)
    require(sent > 0 and sent == metrics['http_reqs']['count'] == metrics['iterations']['count']
            and len({s['iteration'] for s in samples}) == sent, 'Incomplete k6 run')
    good = [s for s in samples if s['ok']]
    bad = [s for s in samples if not s['ok']]
    require(len(good) == metrics['checks']['passes'] and len(bad) == metrics['checks']['fails'])
    return dict(sent=sent, valid_responses=len(good), duration_s=duration, ok_rps=len(good)/duration,
                error_rate=len(bad)/sent, dropped_iterations=metrics.get('dropped_iterations', {}).get('count', 0),
                http_503=sum(s['status'] == 503 for s in samples),
                http_429=sum(s['status'] == 429 for s in samples),
                timeouts=sum(s['timeout'] for s in samples),
                failed_p95_ms=percentile([s['ms'] for s in bad], 95),
                **{f'p{p}_ms': percentile([s['ms'] for s in good], p) for p in (50,95,99)},
                **{k+'_p95_ms': percentile([s['stages'][k] for s in good], 95)
                   for k in ('query_encoding','retrieval','total')})


def read_samples(log):
    samples = []
    for line in log.read_text().splitlines():
        if 'SONORA ' in line:
            msg = json.loads(line.split(' msg=', 1)[1])
            require(msg.startswith('SONORA '))
            samples.append(strict_json(msg.removeprefix('SONORA ')))
    return samples


def report(out):
    rows = []
    for path in sorted(out.glob('*-*/summary.json')):
        mode, rate = path.parent.name.split('-')
        metrics = strict_json(path.read_bytes())['metrics']
        log = path.with_name('samples.log')
        samples = read_samples(log)
        rows.append(dict(mode=mode, target_rps=float(rate), samples_sha256=file_hash(log),
                         summary_sha256=file_hash(path), **summarize(samples, metrics)))
    require(rows and {r['mode'] for r in rows} == {'segment','whole_track'})
    return rows


def run(mysql, k6, index, out, *, version='mus069-real-01', rates=(1, 2)):
    _, actors, tracks = verified_state(mysql)
    token = actors['reader'][1]
    manifest = DiscoveryIndex(private_path(index, 'b'))
    pins = {tid: dict(sha=t['content_sha256'], duration=t['duration_ms'])
            for tid,t in manifest.tracks.items()}
    require(set(pins) == set(tracks) and manifest.meta['index_version'] == version
            and manifest.meta['engine_kind'] == 'clap_identity')
    modes = ('segment','whole_track')
    for mode in modes:
        status, _, raw = request(ROUTE, token, {**QUERY, 'retrieval_mode':mode})
        data = strict_json(raw)['data']
        require(status == 200 and data['retrieval_mode'] == mode and data['engine_kind'] == 'clap_identity'
                and data['index_version'] == version and len(data['results']) == 2)
    for rate in rates:
        stop = False
        for mode in modes:
            run = out / f'{mode}-{rate:g}'
            run.mkdir()
            env = dict(PATH=os.environ['PATH'], HOME=str(out), NO_PROXY='*', K6_NO_USAGE_REPORT='true',
                       SONORA_JWT=token, MODE=mode, INDEX_VERSION=version, RPS=str(rate), PINS=json.dumps(pins))
            with (run / 'driver.log').open('x') as log:
                subprocess.run([k6,'run','--no-usage-report','--address=','--quiet',
                                '--console-output',run/'samples.log','--summary-export',run/'summary.json',
                                HERE/'search.js'], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                               check=True, timeout=90)
            metrics = strict_json((run/'summary.json').read_bytes())['metrics']
            stop |= metrics['checks']['fails'] > 0 or metrics.get('dropped_iterations',{}).get('count',0) > 0
        if stop:
            break
    return report(out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql', required=True)
    parser.add_argument('--k6', required=True)
    parser.add_argument('--index', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--index-version', default='mus069-real-01')
    parser.add_argument('--rates', type=float, nargs='+', choices=(0.25,0.5,1,2), default=[1,2])
    args = parser.parse_args()
    if sorted(set(args.rates)) != args.rates:
        parser.error('Use distinct, increasing rates')
    os.umask(0o077)
    out = new_output(args.output, 'b')
    rows = run(args.mysql, args.k6, args.index, out, version=args.index_version, rates=args.rates)
    write_json(out/'probe.json', rows)
    print(json.dumps(rows, indent=2))
