"""MUS-071 CP2: export private evidence to an empty directory, or verify a public export."""
import argparse
import csv
from io import StringIO
import json
import math
from pathlib import Path
import re
from statistics import median

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.mixed_probe import (BANK, CASES, ROOT, compare, file_hash, group, join, observations, percentile,
                         private_path, read_events, require, schedule, strict_json, workload, write_json)
from bench.discovery.probe import read_samples, summarize

FIELDS = ('kind', 'wait_ms', 'i', 'q', 'status', 'ms', 'ok', 'path', 'encode_ms', 'admission_ns', 'results')
NAME = 'MUS-071-CP2'


def read(path):
    return strict_json(path.read_bytes())


def decode(line):
    row = {key: int(line[key]) for key in ('i', 'q', 'ms', 'status')}
    require(row['ms'] >= 0 and line['ok'] in ('True', 'False'))
    row.update(path=line['path'], ok=line['ok'] == 'True')
    if line['admission_ns']:
        row['admission_ns'] = int(line['admission_ns'])
        require(row['admission_ns'] >= 0)
    if row['ok']:
        require(row['status'] == 200 and 'admission_ns' in row
                and row['path'] == ('hit' if row['q'] < 8 else 'miss'))
        require(re.fullmatch('[0-9a-f]{64}', line['results']))
        row.update(results=line['results'], encode_ms=float(line['encode_ms']))
        require(math.isfinite(row['encode_ms']) and row['encode_ms'] >= 0)
    else:
        require(not line['results'] and not line['encode_ms'])
        require(row['path'] == 'error' or (row['path'] == 'busy' and row['status'] == 503))
    return row


def calculate(summary, raw):
    require(summary['bank_sha256'] == file_hash(BANK))
    prompts = workload()
    lines = csv.DictReader(StringIO(raw))
    require(tuple(lines.fieldnames) == FIELDS)
    data = list(lines)
    by_case = {}
    require(len(summary['rounds']) == len(CASES))
    for (kind, wait, seconds), stats in zip(CASES, summary['rounds']):
        require((stats['kind'], stats['wait_ms'], stats['duration_s']) == (kind,wait,seconds))
        n = stats['sent']
        require(n in (seconds, seconds+1))
        part, data = data[:n], data[n:]
        require(len(part) == n)
        ids = schedule(kind, seconds)
        rows = []
        for i, line in enumerate(part):
            require(None not in line and (line['kind'], int(line['wait_ms'])) == (kind, wait))
            row = decode(line)
            require(row['i'] == i and row['q'] == ids[i])
            rows.append(row)
        require(group([r for r in rows if r['q'] < 8]) == stats['hot'])
        require(group([r for r in rows if r['q'] >= 8]) == stats['first'])
        good = [r['ms'] for r in rows if r['ok']]
        require(len(good) == stats['valid_responses'] and len(good)/seconds == stats['ok_rps'])
        require((n-len(good))/n == stats['error_rate'])
        require(sum(r['status']==503 for r in rows) == stats['http_503']
                == stats['busy_503'] + stats['other_503'])
        require(sum(r['path']=='busy' for r in rows) == stats['busy_503'])
        require(sum(r['status']==429 for r in rows) == stats['http_429'])
        for p in (50,95,99):
            require(percentile(good,p) == stats[f'p{p}_ms'])
        require(percentile([r['ms'] for r in rows if not r['ok']],95) == stats['failed_p95_ms'])
        by_case[kind,wait] = rows
    require(not data)
    all_rows = [r for case in by_case.values() for r in case]
    require(len({r['q'] for r in all_rows}) == len(prompts) == summary['distinct_issued'])
    left, right = by_case['mixed',0], by_case['mixed',500]
    require(compare(left,right) == summary['paired'])
    first = [r for (kind,_),rows in by_case.items() if kind.startswith('first') for r in rows]
    return dict(distinct_succeeded=len({r['q'] for r in all_rows if r['ok']}),
                first_only_pooled=group(first),
                first_only_median_encoding_ms=median([r['encode_ms'] for r in first if r['ok']])
                    if any(r['ok'] for r in first) else None,
                common_success_ms=[group([r for r,t in zip(x,y) if r['ok'] and t['ok']])
                                   for x,y in [(left,right),(right,left)]])

def export(run, out):
    run = private_path(run, 'b', directory=True)
    root = run.parent
    index = root/'index-01'
    proof = read(index/'build-proof.json')
    meta = read(index/'result.json')
    for name,key in [('manifest.json','manifest_sha256'), ('features.npz','feature_sha256'),
                     ('build-proof.json','build_proof_sha256')]:
        require(file_hash(index/name) == meta[key])
    require(not proof['runtime']['working_tree_dirty'])
    require(file_hash(root/'bound/catalog.json') == proof['catalog_sha256'])
    summary = read(run/'comparison.json')
    require(len(summary['rounds']) == len(CASES))
    events = read_events(run/'java.log', run/'worker.log')
    seen = set()
    buffer = StringIO()
    writer = csv.DictWriter(buffer,fieldnames=FIELDS,lineterminator='\n')
    writer.writeheader()
    for (kind,wait,seconds), stats in zip(CASES,summary['rounds']):
        folder = run/f'{kind}-{wait}'
        samples = read_samples(folder/'samples.log')
        metrics = read(folder/'summary.json')['metrics']
        checked = summarize(samples,metrics,duration=seconds)
        checked.update(join(samples,events,seen))
        require(all(stats[k] == value for k,value in checked.items()))
        require(file_hash(folder/'samples.log') == stats['samples_sha256'])
        require(file_hash(folder/'summary.json') == stats['summary_sha256'])
        rows = observations(samples,events,schedule(kind,seconds),seconds)
        require(rows == read(folder/'observations.json') and stats == read(folder/'result.json'))
        for row in rows:
            writer.writerow(dict(kind=kind,wait_ms=wait,**row))
    require(set(summary) == {'bank_sha256','distinct_issued','capacity','paired','rounds'})
    summary.update(run=run.name, index=meta, build={k:proof[k] for k in (
        'source_sha','catalog_sha256','checkpoint_revision','checkpoint_sha256','roberta_revision',
        'preprocessing_version','runtime')}, jar_sha256=file_hash(ROOT/'music/target/music-0.0.1-SNAPSHOT.jar'),
        private_evidence={f:file_hash(run/f) for f in ('worker.log','java.log','comparison.json')},
        inputs={f:file_hash(BANK.parent/f) for f in ('cache_probe.py','mixed_probe.py','probe.py',
                                                      'stages.py','search.js','stable.js','queries.example.json')})
    summary['derived'] = calculate(summary,buffer.getvalue())
    out.mkdir(mode=0o700)
    csv_path = out/(NAME+'.csv')
    with csv_path.open('x',newline='') as stream:
        stream.write(buffer.getvalue())
    summary['csv_sha256'] = file_hash(csv_path)
    write_json(out/(NAME+'.json'),summary)


def verify(out):
    summary = read(out/(NAME+'.json'))
    csv_path = out/(NAME+'.csv')
    require(summary['csv_sha256'] == file_hash(csv_path))
    result = calculate(summary,csv_path.read_text())
    require(result == summary['derived'])
    print(json.dumps(result,indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,help='Private B directory; omit to verify public files')
    parser.add_argument('--directory',type=Path,required=True)
    args = parser.parse_args()
    if args.run:
        export(args.run,args.directory)
    verify(args.directory)
