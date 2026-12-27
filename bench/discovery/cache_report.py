"""Aggregate six MUS-071 paired rounds, from comparison.json or the public summary."""
import argparse
import json
from pathlib import Path
from statistics import median


def aggregate(rows):
    expected = [(1, 0), (1, 16), (2, 16), (2, 0), (3, 0), (3, 16)]
    if [(r['repeat'], r['capacity']) for r in rows] != expected:
        raise ValueError('Incomplete, reordered or duplicated comparison')
    counts = ('sent', 'valid_responses', 'http_503', 'busy_503', 'other_503',
              'http_429', 'timeouts', 'dropped_iterations', 'missing_rpc_or_worker')
    for r in rows:
        if (any(type(r[k]) is not int or r[k] < 0 for k in counts)
                or r['duration_s'] != 20 or not r['sent']
                or r['valid_responses'] + r['http_503'] + r['http_429'] > r['sent']
                or r['http_503'] != r['busy_503'] + r['other_503']
                or r['encoding_path'] != ('hit' if r['capacity'] else 'off')
                or r['path_count'] != r['valid_responses']
                or (r['p95_ms'] is None) != (r['valid_responses'] == 0)):
            raise ValueError('Invalid counts, duration, encoding path or percentile')
    output = {}
    for size, name in [(0, 'disabled'), (16, 'primed')]:
        group = [r for r in rows if r['capacity'] == size]
        totals = {k: sum(r[k] for r in group) for k in counts}
        times = [r['p95_ms'] for r in group]
        # Do not silently drop an all-failure round from a latency comparison.
        measured = None not in times
        output[name] = dict(**totals, ok_rps=totals['valid_responses']/sum(r['duration_s'] for r in group),
                            median_round_p95_ms=median(times) if measured else None,
                            range_p95_ms=[min(times), max(times)] if measured else None)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path)
    data = json.loads(parser.parse_args().path.read_bytes())
    result = aggregate(data if isinstance(data, list) else data['rounds'])
    if isinstance(data, dict) and any(data[k] != v for k, v in result.items()):
        parser.error('Published summary does not match the round data')
    print(json.dumps(result, indent=2, allow_nan=False))
