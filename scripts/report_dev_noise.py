"""Recompute MUS-082-A with only the Python standard library."""
import argparse
import json
from math import ceil
from pathlib import Path

from report_dev20_alignment import decision, MANIFEST

CONDITIONS = (None, 20, 10, 0)
START = 17373


def validate_pair(before, after):
    def valid(values, step):
        return isinstance(values, list) and len(values) == 5 and all(
            t is None or (type(t) is int and 0 <= t <= 590000 and t % step == 0) for t in values)
    if not valid(before, 10):
        raise ValueError('Invalid spectral offsets')
    if any(t is not None for t in before):
        if after is not None:
            raise ValueError('Cannot override a spectral result')
    elif not valid(after, 1):
        raise ValueError('Expected five waveform checks')


def validate(report):
    if (report['schema'] != 'mus082-v1' or report['manifest'] != MANIFEST or report['replayed'] != 40
            or report['catalog'] != 'a6ecd80357a30bb33e72526276532e3e9be9671176542316a66f5a718124e0d3'
            or report['dataset'] != 'a4c5e0a3da9e6b01ed6d7154abb4843c763d22d34905db88813f415e712fbebe'):
        raise ValueError('Unexpected corpus or replay')
    if (report['model'] != 'clap-A-fae3e9c0-identity-fulltext256-v1'
            or any(type(report[key]) is not int or report[key] <= 0
                   for key in ('windows', 'spectral_bytes', 'waveform_bytes'))):
        raise ValueError('Unexpected model or reference size')
    expected = {(i, snr) for i in range(1, 51) for snr in CONDITIONS}
    for r in report['rows']:
        i, snr, rank = r['number'], r['snr'], r['rank']
        if (type(i) is not int or (snr is not None and type(snr) is not int)
                or (i, snr) not in expected):
            raise ValueError('Unexpected or repeated query')
        expected.remove((i, snr))
        if rank is not None and (type(rank) is not int or not 1 <= rank <= 5 or i > 40):
            raise ValueError('Invalid source rank')
        if type(r['clap_ms']) is not int or not 0 <= r['clap_ms'] < 600000 or r['clap_ms'] % 5000:
            raise ValueError('Invalid window')
        validate_pair(r['spectral'], r['waveform'])
        if i <= 40:
            validate_pair(r['excluded'], r['excluded_waveform'])
        elif 'excluded' in r or 'excluded_waveform' in r:
            raise ValueError('No source to exclude')
        a, b = r['baseline_ns'], r['total_ns']
        if type(a) is not int or type(b) is not int or not 0 < a <= b:
            raise ValueError('Invalid latency')
    if expected:
        raise ValueError('Missing cases')


def negative(rows, key, extra):
    stats = dict(n=len(rows), spectral=0, new=0, ambiguous=0)
    for r in rows:
        values = r[extra] if r[extra] is not None else r[key]
        stats['spectral'] += decision(r[key], 0)[2] == 'accepted'
        state = decision(values, 0)[2]
        stats['new'] += state == 'accepted' and r[extra] is not None
        stats['ambiguous'] += state == 'ambiguous'
    return stats


def paired(rows):
    stats = dict(n=len(rows), covered=0, attempts=0, gained=0, lost=0, lost_top1=0,
                 excluded=negative(rows, 'excluded', 'excluded_waveform'))
    for name in ('clap', 'spectral', 'combined'):
        stats[name] = dict(top1=0, joint=0, tight=0, accepted=0, wrong_track=0, wrong_time=0)
    for r in rows:
        source, pos = r['rank'], r['clap_ms']
        stats['covered'] += source is not None
        stats['attempts'] += r['waveform'] is not None
        base = decision(r['spectral'], pos)
        final = decision(r['waveform'], pos) if r['waveform'] is not None else base
        for name, (rank, start, state) in [('clap', (1, pos, 'raw')), ('spectral', base), ('combined', final)]:
            hit = rank == source
            error = abs(start - START)
            s = stats[name]
            s['top1'] += hit
            s['joint'] += hit and error <= 2500
            s['tight'] += hit and error <= 50
            s['accepted'] += state == 'accepted'
            s['wrong_track'] += state == 'accepted' and not hit
            s['wrong_time'] += state == 'accepted' and hit and error > 2500
        before = base[0] == source and abs(base[1]-START) <= 2500
        after = final[0] == source and abs(final[1]-START) <= 2500
        stats['gained'] += after and not before
        stats['lost'] += before and not after
        stats['lost_top1'] += base[0] == source and final[0] != source
    return stats


def p95(values):
    return round(sorted(values)[ceil(.95 * len(values))-1] / 1e6, 3) if values else None


def summarize(report):
    validate(report)
    rows = report['rows']
    inside = [r for r in rows if r['number'] <= 40]
    outside = [r for r in rows if r['number'] > 40]
    result = dict(total=paired(inside), outside=negative(outside, 'spectral', 'waveform'))
    for group, low in [('dev20', 1), ('mtg20', 21)]:
        subset = [r for r in inside if low <= r['number'] < low+20]
        result[group] = {str(snr): paired([r for r in subset if r['snr'] == snr]) for snr in CONDITIONS}
        result[group]['noisy'] = paired([r for r in subset if r['snr'] is not None])
    total = result['total']
    result['expand'] = (all(result[g]['noisy']['combined']['joint'] > result[g]['noisy']['spectral']['joint']
                            for g in ('dev20', 'mtg20'))
                        and not any((total['lost'], total['lost_top1'], total['excluded']['new'],
                                     result['outside']['new']))
                        and total['combined']['wrong_track'] == total['spectral']['wrong_track'])
    result['p95_ms'] = dict(spectral=p95([r['baseline_ns'] for r in inside]),
                            combined=p95([r['total_ns'] for r in inside]),
                            fallback_only=p95([r['total_ns']-r['baseline_ns'] for r in inside
                                               if r['waveform'] is not None]))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path, nargs='?',
                        default=Path(__file__).resolve().parents[1]/'docs/verification/MUS-082-A.json')
    print(json.dumps(summarize(json.loads(parser.parse_args().path.read_bytes())), indent=2))
