"""Summarize completed, parsed searches, including probes. Read-only, no network."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.probe import percentile

EVENT = re.compile(r'\bsonora_query_v1 at=(\d{13}) source=(text|library|upload) '
                   r'mode=(segment|whole_track) status=([245]\d\d) busy=(true|false) us=(\d{1,16})$')


def summarize(lines, end_ms, seconds):
    start_ms = end_ms - seconds * 1000
    groups = {}
    total = 0
    for line in lines:
        if 'sonora_query_v1 ' not in line:
            continue
        match = EVENT.search(line.rstrip())
        if not match:
            raise ValueError('Invalid metrics record')
        when, source, mode, status, busy, micros = match.groups()
        if not start_ms <= int(when) < end_ms:
            continue
        total += 1
        if total > 1000000 or (busy == 'true' and status != '503'):
            raise ValueError('Invalid or oversized metrics window')
        stats, times = groups.setdefault((source, mode), (Counter(), []))
        stats[status] += 1
        if busy == 'true':
            stats['busy'] += 1
        if status == '200':
            times.append(int(micros) / 1000)
    result = []
    for (source, mode), (stats, times) in sorted(groups.items()):
        busy = stats.pop('busy', 0)
        result.append(dict(source=source, mode=mode, statuses=dict(stats), busy_503=busy,
                           successful_rps=round(len(times) / seconds, 6),
                           p95_ms=percentile(times, 95), p99_ms=percentile(times, 99)))
    return dict(schema='sonora-traffic-v1', end_ms=end_ms, seconds=seconds, requests=total, groups=result)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('log', type=Path)
    cli.add_argument('--seconds', type=int, default=60)
    cli.add_argument('--end-ms', type=int)
    args = cli.parse_args()
    if not 1 <= args.seconds <= 86400:
        cli.error('Expected 1..86400 seconds')
    try:
        with args.log.open(encoding='utf-8') as lines:
            report = summarize(lines, args.end_ms if args.end_ms is not None else time.time_ns()//10**6,
                               args.seconds)
    except (ValueError, OSError):
        sys.exit('Unable to read a valid metrics window')
    print(json.dumps(report, allow_nan=False))
