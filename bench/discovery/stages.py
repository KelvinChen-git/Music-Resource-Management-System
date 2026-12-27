"""Join private k6 samples to Java and worker diagnostics; emit aggregates only."""
import argparse
import json
from pathlib import Path
import re

# Avoid shadowing services/audio-search/probe.py, used by the CLAP loader.
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.probe import report, read_samples, percentile, require, strict_json, write_json, private_path, file_hash

EVENT = re.compile(r'discovery_(rpc|search) (id=[a-f0-9-]{36}(?: [a-z_]+=[0-9]+)+)$')
UUID = re.compile(r'[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}')


def read_events(java_log, worker_log):
    events = {'rpc': {}, 'search': {}, 'worker': {}}

    def insert(kind, row):
        identifier = row['id']
        require(UUID.fullmatch(identifier) and identifier not in events[kind], 'Invalid or duplicate trace')
        events[kind][identifier] = row

    with java_log.open() as src:
        for line in src:
            match = EVENT.search(line)
            if match:
                fields = dict(pair.split('=') for pair in match.group(2).split())
                insert(match.group(1), {k:int(v) if k != 'id' else v for k,v in fields.items()})
    with worker_log.open() as src:
        for line in src:
            if 'discovery_worker {' in line:
                insert('worker', strict_json(line.split('discovery_worker ', 1)[1]))
    return events


def join(samples, events, seen):
    stages = {}
    busy = other_503 = missing = 0
    for sample in samples:
        key = sample.get('id')
        if key is None:
            require(not sample['ok'], 'Success without request_id')
        else:
            require(UUID.fullmatch(key) and key not in seen, 'Invalid or reused request_id')
            seen.add(key)
        rpc, search, worker = [events[k].get(key) for k in ('rpc','search','worker')]
        if not rpc or not worker:
            missing += 1
        elif rpc['status'] != worker['status']:
            raise ValueError('RPC/worker status mismatch')
        if sample['status'] == 503:
            if rpc and worker and rpc['status'] == 503 and worker['admitted'] is False:
                busy += 1
            else:
                other_503 += 1
        if not sample['ok']:
            continue
        require(rpc and search and worker and worker['admitted'] is True and worker['status'] == 200
                and search['candidates'] == worker['allowed'] == 2, 'Incomplete successful trace')
        for event, names in ((rpc, ('serialize','roundtrip')), (search, ('select','recheck','assemble')),
                             (worker, ('admission','scoring','clips','topk'))):
            for name in names:
                value = event[name + '_ns']
                require(type(value) is int and value >= 0)
                stages.setdefault(name, []).append(value / 1e6)
    return dict(busy_503=busy, other_503=other_503, missing_rpc_or_worker=missing,
                successful_p95_ms={name:percentile(values,95) for name,values in stages.items()})


def analyze(run, java, worker):
    events = read_events(java, worker)
    rows, seen = [], set()
    expected = strict_json((run/'probe.json').read_bytes())
    require(expected == report(run), 'k6 summary or sample evidence changed')
    for row in expected:
        require(row['mode'] in ('segment', 'whole_track') and row['target_rps'] in (0.25, 0.5, 1, 2))
        log = run / (row['mode'] + '-' + format(row['target_rps'], 'g')) / 'samples.log'
        require(file_hash(log) == row['samples_sha256'], 'Changed samples')
        samples = read_samples(log)
        require(len(samples) == row['sent'] and sum(s['ok'] for s in samples) == row['valid_responses'])
        counts = join(samples, events, seen)
        require(counts['busy_503'] + counts['other_503'] == row['http_503'])
        rows.append({**row, **counts})
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('probe', 'java-log', 'worker-log'):
        parser.add_argument('--'+flag, type=Path, required=True)
    args = parser.parse_args()
    run = private_path(args.probe, 'b', directory=True)
    rows = analyze(run, private_path(args.java_log,'b'), private_path(args.worker_log,'b'))
    write_json(run/'stages.json', rows)
    print(json.dumps(rows, indent=2))
