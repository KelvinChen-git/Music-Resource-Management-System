"""Recompute the paired MUS-078 known-source drill from sanitized JSON (stdlib only)."""
import argparse
import itertools
import json
import math
from pathlib import Path
import statistics


def summarize(rows):
    starts = (5000, 6000, 7500, 15000, 16000, 17500)
    formats = ('WAV', 'MP3')
    pending = set(itertools.product((1, 2), starts, formats))
    for r in rows:
        key = (r['recording'], r['start_ms'], r['format'])
        if key not in pending:
            raise ValueError('Duplicate or unexpected observation')
        pending.remove(key)
        if not (r['rank'] in (1, 2) and r['whole_rank'] in (1, 2)
                and abs(r['score']) <= 1.00001 and r['matched_start_ms'] >= 0
                and r['matched_start_ms'] % 5000 == 0 and 0 < r['ready_ms'] < math.inf):
            raise ValueError('Invalid observation')
    if pending:
        raise ValueError('Missing paired observations')
    result = {}
    for fmt in formats:
        group = [r for r in rows if r['format'] == fmt]
        errors = [abs(r['matched_start_ms'] - r['start_ms']) for r in group]
        result[fmt] = dict(
            n=len(group), segment_top1=sum(r['rank'] == 1 for r in group),
            whole_top1=sum(r['whole_rank'] == 1 for r in group),
            aligned_n=sum(r['start_ms'] % 5000 == 0 for r in group),
            exact_top1=sum(e == 0 and r['rank'] == 1 for r, e in zip(group, errors)),
            top1_within_2500=sum(e <= 2500 and r['rank'] == 1 for r, e in zip(group, errors)),
            source_median_error_ms=statistics.median(errors), source_max_error_ms=max(errors),
            median_ready_ms=round(statistics.median(r['ready_ms'] for r in group), 3))
    return result


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('report', type=Path)
    print(json.dumps(summarize(json.loads(cli.parse_args().report.read_bytes())['queries']), indent=2))
