"""Recompute MUS-081-A from anonymous ranks and offsets with the standard library."""
import argparse
import json
from math import ceil, isfinite
from pathlib import Path

MANIFEST = '3fc1df924c2ec3dc8e44350e7cff19bd5bef3332c94888bde600fe41a9f89d64'
# Label, start in ms, duration in seconds, libmp3lame bitrate or SoundFile format.
CASES = (
    ('wav', 5000, 10, 'WAV'),
    ('mp3', 5000, 10, 'MP3'),
    ('cbr64', 5000, 10, 64),
    ('cbr128', 5000, 10, 128),
    ('cbr192', 5000, 10, 192),
    ('offset_wav', 17373, 10, 'WAV'),
    ('offset_mp3', 17373, 10, 'MP3'),
    ('noise20', 17373, 10, 'MP3'),
    ('short5', 17373, 5, 'MP3'),
    ('short3', 17373, 3, 'MP3'),
)
START = {case: start for case, start, _, _ in CASES}


def decision(estimates, fallback):
    """Accept one unambiguous recording only. The source label is never available here."""
    matches = [(rank, ms) for rank, ms in enumerate(estimates, 1) if ms is not None]
    if len(matches) == 1:
        return (*matches[0], 'accepted')
    return 1, fallback, 'ambiguous' if matches else 'none'


def group(rows):
    result = dict(n=len(rows), covered=0, recovered=0, lost=0, ambiguous=0, none=0,
                  negative_any=0, negative_unique=0, negative_first=0,
                  low_score=0, low_margin=0, low_both=0)
    for method in ('clap', 'first', 'five'):
        result[method] = dict(top1=0, joint=0, tight=0, exact=0, accepted=0, wrong_accept=0)
    for row in rows:
        truth, original = row['rank'], row['clap_ms']
        estimates, excluded = row['estimates_ms'], row['excluded_ms']
        result['covered'] += truth is not None
        if truth is not None:
            weak, close = row['source_score'] < .78, row['source_margin'] < .08
            result['low_score'] += weak and not close
            result['low_margin'] += close and not weak
            result['low_both'] += weak and close
        result['negative_any'] += any(x is not None for x in excluded)
        result['negative_first'] += excluded[0] is not None
        result['negative_unique'] += decision(excluded, 0)[2] == 'accepted'
        first = decision(estimates[:1], original)
        five = decision(estimates, original)
        if five[2] != 'accepted':
            result[five[2]] += 1
        result['recovered'] += five[0] == truth and truth != 1
        result['lost'] += five[0] != truth and truth == 1
        for method, (rank, pos, state) in [('clap', (1, original, 'raw')), ('first', first), ('five', five)]:
            stats = result[method]
            correct = rank == truth
            error = abs(pos - START[row['case']])
            stats['top1'] += correct
            stats['joint'] += correct and error <= 2500
            stats['tight'] += correct and error <= 50
            stats['exact'] += correct and error == 0
            stats['accepted'] += state == 'accepted'
            stats['wrong_accept'] += state == 'accepted' and not correct
    return result


def summarize(report):
    if report['manifest_sha256'] != MANIFEST:
        raise ValueError('Unexpected corpus')
    rows = report['rows']
    expected = {(case, i) for case in START for i in range(1, 21)}
    for row in rows:
        key = row['case'], row['number']
        if type(key[1]) is not int or key not in expected:
            raise ValueError('Duplicate or unexpected query')
        expected.remove(key)
        rank, start = row['rank'], row['clap_ms']
        if rank is not None and not (type(rank) is int and 1 <= rank <= 5):
            raise ValueError('Invalid rank')
        if type(start) is not int or start < 0 or start % 5000:
            raise ValueError('Invalid CLAP offset')
        for offsets in (row['estimates_ms'], row['excluded_ms']):
            if not isinstance(offsets, list) or len(offsets) != 5 or any(
                    x is not None and (type(x) is not int or x < 0 or x % 10) for x in offsets):
                raise ValueError('Invalid shortlist')
        score, margin = row['source_score'], row['source_margin']
        if rank is None:
            if score is not None or margin is not None:
                raise ValueError('Unexpected source outside shortlist')
        elif (not all(type(x) in (int, float) and isfinite(x) for x in (score, margin))
              or (score >= .78 and margin >= .08) != (row['estimates_ms'][rank-1] is not None)):
            raise ValueError('Source estimate disagrees with frozen MUS-079 gate')
        a, b = row['first_ns'], row['five_ns']
        if type(a) is not int or type(b) is not int or not 0 < a <= b:
            raise ValueError('Invalid timing')
    if expected:
        raise ValueError('Incomplete replay')
    cases = {case: group([r for r in rows if r['case'] == case]) for case in START}
    for case, expected_counts in [('wav', (20, 20, 20)), ('mp3', (15, 20, 11))]:
        s = cases[case]
        if (s['clap']['top1'], s['covered'], s['clap']['exact']) != expected_counts:
            raise ValueError('MUS-077-A counts changed')
    p95 = {method: round(sorted(r[method+'_ns'] for r in rows)[ceil(.95 * len(rows))-1] / 1e6, 3)
           for method in ('first', 'five')}
    return dict(total=group(rows), cases=cases, extra_ms_p95=p95, signature_bytes=report['signature_bytes'])


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('report', type=Path, nargs='?',
                     default=Path(__file__).resolve().parents[1]/'docs/verification/MUS-081-A.json')
    print(json.dumps(summarize(json.loads(cli.parse_args().report.read_bytes())), indent=2))
