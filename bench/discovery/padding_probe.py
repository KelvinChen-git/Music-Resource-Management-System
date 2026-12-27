"""MUS-071 CP3: sequential Java HTTP pairs, no caching or retries, development slot B."""
import copy
import csv
import logging
import math
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.cache_probe import (ROOT, MODEL_VERSION, VERSION, ROUTE, request, strict_json,
    verified_state, worker, read_events, join, file_hash, write_json, private_path, require,
    DiscoveryIndex, ClapTextEncoder, smoke)
from bench.discovery.mixed_probe import BANK, workload
from bench.discovery.probe import percentile

LIMIT = 1e-5
LENGTHS = (3, 77, 78, 128, 255, 256)
BANK_SHA = '76e4a0aafcfc23f10ff35355856a9912ae588ae236dab313eb8d60865e114f7e'


def compare_results(left, right):
    """Compare full ordered structures, permitting error only in score fields."""
    def separate(rows):
        clean = copy.deepcopy(rows)
        scores = []
        for row in clean:
            scores.append(row.pop('score'))
            require(row['segments'])
            for seg in row['segments']:
                scores.append(seg.pop('score'))
        require(scores and all(math.isfinite(v) for v in scores))
        return clean, scores
    a, x = separate(left)
    b, y = separate(right)
    require(a == b, 'Rank, metadata or clip drift')
    delta = max(abs(i-j) for i,j in zip(x,y,strict=True))
    require(delta <= LIMIT, 'Score drift')
    return delta


def compare_vectors(a, b):
    x, y = (np.asarray(v, dtype=np.float64).reshape(512) for v in (a,b))
    error = float(np.max(np.abs(x-y)))
    cosine = abs(1 - float(x @ y / (np.linalg.norm(x)*np.linalg.norm(y))))
    require(error <= LIMIT and cosine <= LIMIT, 'Vector drift')
    return error, cosine


class Capture:
    def __init__(self, encoder, trim):
        self.encoder = copy.copy(encoder)  # same immutable weights, separate token diagnostics
        self.encoder.trim_padding = trim
        self.calls = 0

    def encode(self, text):
        self.last = self.encoder.encode(text)
        self.calls += 1
        return self.last


def fetch(token, prompt, *, reject=False):
    start = time.perf_counter_ns()
    code, _, raw = request(ROUTE, token, dict(query=dict(kind='text',text=prompt),
                                             retrieval_mode='segment',top_k=10))
    ms = (time.perf_counter_ns()-start)/1e6
    value = strict_json(raw)
    data = value['data']
    if reject:
        require(code == 400 and data['error_type'] == 'query_tokens_exceeded')
        return
    require(code == 200 and value['code']==200 and data['engine_kind']=='clap_identity'
            and data['retrieval_mode']=='segment' and data['model_version']==MODEL_VERSION
            and data['index_version']==VERSION and len(data['results'])==2, 'Invalid Java result')
    return data, ms

def compare_pair(index, prompt, fixed, short):
    a, b = fixed['data'], short['data']
    err, cos = compare_vectors(fixed['vector'],short['vector'])
    segment = compare_results(a['results'], b['results'])
    allowed = [{k:t[k] for k in ('track_id','content_bytes','content_md5')} for t in index.tracks.values()]

    def replay(rec):
        body = dict(allowed_tracks=allowed, top_k=10, query_text=prompt, retrieval_mode='whole_track',
                    index_version=VERSION, model_version=MODEL_VERSION)
        return index.search(body, SimpleNamespace(encode=lambda _:rec['vector']))['results']

    whole = compare_results(replay(fixed), replay(short))
    return dict(vector_max_abs=err, cosine_error=cos, segment_error=segment, whole_error=whole,
                fixed_ms=fixed['ms'], short_ms=short['ms'],
                fixed_encoding_ms=a['timings_ms']['query_encoding'],
                short_encoding_ms=b['timings_ms']['query_encoding'])


def summarize(rows):
    times = {}
    for key in ('fixed_ms','short_ms','fixed_encoding_ms','short_encoding_ms'):
        times[key] = {f'p{p}':percentile([r[key] for r in rows],p) for p in (50,95,99)}
    return dict(pairs=len(rows), times=times,
                max_errors={k:max(r[k] for r in rows) for k in
                            ('vector_max_abs','cosine_error','segment_error','whole_error')})

def main():
    run = private_path(Path(os.environ['B_RUN']), 'b', directory=True)
    mysql = os.environ['B_MYSQL']
    assets = ROOT/'.local/b/mus068/assets'
    folder = run.parent/'index-01'
    index = DiscoveryIndex(folder/'manifest.json')
    require(index.meta['index_version']==VERSION and file_hash(BANK)==BANK_SHA)
    _, actors, tracks = verified_state(mysql)
    require(set(index.tracks)==set(tracks))
    token = actors['reader'][1]
    logger = logging.getLogger('sonora.discovery')
    logger.addHandler(logging.FileHandler(run/'worker.log',mode='x'))
    logger.setLevel(logging.INFO)
    logger.propagate = False
    model = ClapTextEncoder(assets/'model/music_audioset_epoch_15_esc_90.14.pt', assets/'hf-cache')
    model.verify_index(index)
    prompts = workload() + [' '.join(['a']*(n-2)) for n in LENGTHS] + ['舒缓的钢琴，伴有轻柔的弦乐']
    expected = [model.sdk.tokenize(t, truncation=False)['input_ids'] for t in prompts]
    require(tuple(map(len,expected[200:-1]))==LENGTHS)
    require(len(model.sdk.tokenize(' '.join(['a']*255),truncation=False)['input_ids'])==257)
    observed = []

    def hook(module, args, kwargs):
        observed.append((kwargs['input_ids'],kwargs['attention_mask']))

    handle = model.sdk.model.text_branch.register_forward_pre_hook(hook,with_kwargs=True)
    rows, samples = [], []
    for block in range(5):
        start = block * 50
        ids = range(start,min(start+50,len(prompts)))
        records = {}
        for trim in ((False,True) if block%2==0 else (True,False)):
            capture = Capture(model,trim)
            records[trim] = {}
            with worker(index,capture,0):
                fetch(token,'soft strings and distant chimes')
                if block==4:
                    observed.clear()
                    fetch(token,' '.join(['a']*255),reject=True)
                    require(not observed, 'Overlength input reached the model')
                for i in ids:
                    observed.clear()
                    before = capture.calls
                    data, ms = fetch(token,prompts[i])
                    require(capture.calls==before+1 and len(observed)==1)
                    values, mask = observed[0]
                    raw = expected[i]
                    n = len(raw)
                    pad = 0 if trim else 256-n
                    require(values.tolist()==[raw+[1]*pad] and mask.tolist()==[[1]*n+[0]*pad],
                            'RoBERTa input mismatch')
                    require({r['track_id'] for r in data['results']}==set(tracks))
                    records[trim][i] = dict(data=data, vector=capture.last, ms=ms)
                    samples.append(dict(id=data['request_id'],ok=True,status=200))
            print('block',block,'trim',trim,'count',len(ids),flush=True)
        for i in ids:
            row = compare_pair(index, prompts[i], records[False][i], records[True][i])
            rows.append(dict(q=i, tokens=len(expected[i]), short_first=block%2, **row))
        write_json(run/f'block-{block}.json',rows[start:])
    handle.remove()
    events = read_events(run/'java.log', run/'worker.log')
    trace = join(samples,events,set())
    require(all(events['worker'][r['id']]['text_cache']=='off' for r in samples))
    require(len(rows)==len(prompts) and len(samples)==2*len(rows))
    with worker(index,Capture(model,True),0):
        smoke(mysql,folder/'manifest.json',run/'smoke')
    checks = strict_json((run/'smoke/smoke.json').read_bytes())
    require(checks['status']=='passed' and all(c['passed'] for c in checks['checks']))
    model.verify_assets()
    with (run/'pairs.csv').open('x',newline='') as output:
        writer = csv.DictWriter(output,fieldnames=rows[0],lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    summary = dict(load=summarize(rows[:200]),controls=summarize(rows[200:]),all_pairs=summarize(rows),
                   smoke_checks=len(checks['checks']), rejected_257=2, trace=trace,
                   bank_sha256=file_hash(BANK),pairs_sha256=file_hash(run/'pairs.csv'),
                   tolerance=LIMIT, script_sha256=file_hash(Path(__file__)))
    write_json(run/'padding.json',summary)
    print(summary['load'],flush=True)


if __name__ == '__main__':
    main()
