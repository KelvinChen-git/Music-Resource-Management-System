"""Check an expected Linux release and print one credential-free JSON observation."""
import argparse
from datetime import datetime, timezone
import json
import math
import os
import signal
import sys
import time

import sonora
from discovery_index import digest, regular, require, strict_json

sys.path.insert(0, str(sonora.ROOT))
from bench.discovery.probe import percentile


def check(name, rounds, max_p95_ms):
    started = time.monotonic()
    report = {
        'schema': 'sonora-deployment-check-v1',
        'at': datetime.now(timezone.utc).isoformat(),
        'rounds': rounds,
        'max_p95_ms': max_p95_ms,
        'alerts': [],
    }
    probe = sonora.Probe(stage='pointer')
    try:
        # Keep the original inode open so an atomic promote/rollback, even to
        # identical contents, cannot silently mix observations from two runs.
        with regular(sonora.CURRENT).open('rb') as pointer:
            original = os.fstat(pointer.fileno())
            info = strict_json(pointer.read())['active']
            probe.stage = 'target'
            require(info['name'] == name and info == sonora.load(name))
            probe.stage = 'bundle'
            digest(info['build_sha'], 40)
            _, _, index = sonora.validate(info)
            report['release'] = {
                'name': name, 'build_sha': info['build_sha'],
                'index': index.meta['index_version'], 'model': index.meta['model_version'],
            }
            probe.stage = 'live'
            sonora.ready(info, index, count=2 * rounds, probe=probe)
            probe.stage = 'pointer_changed'
            current = regular(sonora.CURRENT).stat()
            require(os.path.samestat(original, current) and original.st_mtime_ns == current.st_mtime_ns)
    except Exception as error:
        # Exceptions can include paths, credentials, response bodies or track IDs.
        alert = {'stage': probe.stage, 'timeout': isinstance(error, TimeoutError)}
        if probe.stage in ('search', 'results', 'clip', 'media'):
            alert.update(mode=probe.mode, search_http=probe.search_status)
        report['alerts'].append(alert)

    report['search'] = {}
    for mode, samples in probe.search_ms.items():
        stats = {'validated': len(samples)}
        stats.update({f'p{p}_ms': percentile(samples, p) for p in (50, 95, 99)})
        report['search'][mode] = stats
        if max_p95_ms is not None and samples and stats['p95_ms'] > max_p95_ms:
            report['alerts'].append({'stage': 'latency', 'mode': mode})
    report['elapsed_ms'] = round((time.monotonic() - started) * 1000, 3)
    report['ok'] = not report['alerts']
    return report


def deadline(signum, frame):
    raise TimeoutError


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('release', help='Expected staged release name, e.g. r2')
    cli.add_argument('--rounds', type=int, default=1, help='1–30 pairs of authenticated searches')
    cli.add_argument('--max-p95-ms', type=float, help='Optional per-mode search latency limit')
    cli.add_argument('--timeout', type=int, default=90, help='Overall deadline in seconds')
    args = cli.parse_args()
    if not 1 <= args.rounds <= 30 or not 1 <= args.timeout <= 3600:
        cli.error('Require 1–30 rounds and a 1–3600 second timeout')
    if args.max_p95_ms is not None and not (math.isfinite(args.max_p95_ms) and args.max_p95_ms > 0):
        cli.error('Require a positive finite latency limit')
    signal.signal(signal.SIGALRM, deadline)
    signal.alarm(args.timeout)
    try:
        report = check(args.release, args.rounds, args.max_p95_ms)
    finally:
        signal.alarm(0)
    print(json.dumps(report, allow_nan=False))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
