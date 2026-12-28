"""Offline, B-only: CLAP input parity, exact retrieval, and separate synthetic rank stress."""
import argparse
import copy
import csv
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.padding_probe import compare_results, compare_vectors, LIMIT
from bench.discovery.probe import percentile
from bench.discovery.synthetic import dataset, SEED
from discovery_build import runtime_identity, new_output, write_json
from discovery_index import (DiscoveryError, DiscoveryIndex, ClapTextEncoder, RECHECK_GAP,
                             file_hash, strict_json, require, matrix)

ROOT = Path(__file__).resolve().parents[2]
BANK = Path(__file__).with_name('multilingual.json')
MODES = ('segment', 'whole_track')
TARGETS = (1, 96, 192, 257)


sys.path.insert(0, str(ROOT / 'scripts'))
from make_discovery_fixture import write_fixture
from discovery_cache import TextVectorCache


def cases(tokenize):
    phrases = strict_json(BANK.read_bytes())
    require(set(phrases) == {'en','zh','ja','ko','fr','es'})
    result = []
    for lang, lines in phrases.items():
        require(len(set(lines)) == len(lines) == 5)
        for offset in range(5):
            prompt = ''
            n = 0
            for target in TARGETS:
                if target == 257 and offset:
                    continue
                if lang == 'en' and target == 257:
                    prompt = ''
                while True:
                    # The English overflow case can exceed the independent 1000-char cap.
                    line = 'Jazz!' if lang == 'en' and target == 257 else lines[(offset+n) % 5]
                    prompt = (prompt + ' ' + line).strip()
                    n += 1
                    require(0 < len(prompt) <= 1000)
                    raw = tokenize(prompt,truncation=False)['input_ids']
                    if len(raw) >= target:
                        break
                require((target == 257) == (len(raw)>256))
                result.append((lang,offset,target,prompt,raw))
    require(len(set(r[3] for r in result)) == len(result) == 96)
    return result


def request(index, text, mode):
    allowed = [{k:r[k] for k in ('track_id','content_md5','content_bytes')}
               for r in index.tracks.values()]
    return dict(query_text=text, retrieval_mode=mode, top_k=10, allowed_tracks=allowed,
                index_version=index.meta['index_version'],model_version=index.meta['model_version'])


def signature(rows):
    return [(r['track_id'],[(s['segment_id'],s['start_ms'],s['end_ms']) for s in r['segments']])
            for r in rows]


def replay(index, text, mode, fixed, short):
    body = request(index,text,mode)
    original = index.search(body,SimpleNamespace(encode=lambda _:fixed))['results']
    fast = index.search(body,SimpleNamespace(encode=lambda _:short))['results']
    trace = {}
    candidate = SimpleNamespace(encode=lambda _:short, fixed_encode=lambda _:fixed)
    guarded = index.search(body,candidate,trace=trace)['results']
    require(len(original) == min(len(index.tracks),10))
    error = compare_results(original,guarded)
    return dict(changed=int(signature(original)!=signature(fast)),
                recheck=int(trace['fixed_recheck']), max_score_error=error)


def measure(model, fast, plan):
    observed = []

    def hook(module, args, kwargs):
        observed.append((kwargs['input_ids'], kwargs['attention_mask']))

    pairs = []
    for encoder in (model, fast):
        encoder.encode(plan[0][3])
    handle = model.sdk.model.text_branch.register_forward_pre_hook(hook, with_kwargs=True)
    try:
        for lang, offset, target, text, raw in plan:
            row = dict(lang=lang, offset=offset, target=target, tokens=len(raw))
            vectors = {}
            for encoder in ((fast, model) if len(pairs) % 2 else (model, fast)):
                observed.clear()
                key = 'trim' if encoder.trim_padding else 'fixed'
                if target > 256:
                    try:
                        encoder.encode(text)
                    except DiscoveryError as exc:
                        require((exc.status, exc.kind) == (400, 'query_tokens_exceeded') and not observed)
                        continue
                    raise AssertionError('Overflow accepted')
                start = time.perf_counter_ns()
                vectors[key] = encoder.encode(text)
                row[key+'_ms'] = round((time.perf_counter_ns()-start)/1e6, 4)
                require(len(observed) == 1)
                ids, mask = observed[0]
                pad = 0 if encoder.trim_padding else 256-len(raw)
                require(ids.tolist() == [raw+[1]*pad] and mask.tolist() == [[1]*len(raw)+[0]*pad])
            if target <= 256:
                a, b = vectors['fixed'], vectors['trim']
                row['vector_error'], row['cosine_error'] = compare_vectors(a, b)
                pairs.append((row, text, a, b))
                if len(pairs) % 15 == 0:
                    print('encoded', len(pairs), flush=True)
    finally:
        handle.remove()
    model.verify_assets()
    require(len(pairs) == 90)
    return pairs


def apply_pair(index, domain, pair):
    row, text, a, b = pair
    for mode in MODES:
        values = replay(index, text, mode, a, b)
        row.update({f'{domain}_{mode}_{k}':v for k, v in values.items()})


def stress(folder, pairs, model, fast):
    # Query-dependent synthetic candidates: the plane bisecting both unit queries
    # forces opposite winners even for very small nonzero directional changes.
    tracks = [dict(track_id=str(i), content_bytes=1000+i, duration_ms=5000,
                   content_md5=f'{i:032x}', content_sha256=f'{i:064x}') for i in (1, 2)]
    write_fixture(folder, tracks)
    index = DiscoveryIndex(folder/'manifest.json')
    for i, pair in enumerate(pairs):
        row, text, a, b = pair
        delta = matrix(b, (1,512))[0] - matrix(a, (1,512))[0]
        norm = np.linalg.norm(delta)
        axis = delta/norm if norm else np.eye(1,512)[0]
        index.segments = np.stack([axis, -axis if norm else axis])
        index.whole = index.segments.copy()
        apply_pair(index, 'control', pair)
        for mode in MODES:
            require(row[f'control_{mode}_recheck'] == 1)
        if i == 0:
            body = request(index, text, 'segment')
            expected = index.search(body, model)['results']
            cached = TextVectorCache(fast, 2)
            for hit in (False, True):
                trace = {}
                result = index.search(body, cached, trace=trace)
                require(cached.last_hit == hit and trace['fixed_recheck'])
                compare_results(expected, result['results'])


def stats(rows):
    out = {'pairs':len(rows), 'tokens':[min(r['tokens'] for r in rows), max(r['tokens'] for r in rows)]}
    for k in ('fixed_ms','trim_ms'):
        out[k] = {f'p{p}':percentile([r[k] for r in rows], p) for p in (50,95)}
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    out = new_output(parser.parse_args().output, 'b')
    root = ROOT/'.local/b/mus068'
    assets = root/'assets'
    manifest = root/'index-01/manifest.json'
    index = DiscoveryIndex(manifest)
    runtime = runtime_identity()
    require(not runtime['working_tree_dirty'])
    runtime['source'] = subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip()
    runtime['threads'] = {k:os.environ.get(k) for k in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS')}
    model = ClapTextEncoder(assets/'model/music_audioset_epoch_15_esc_90.14.pt', assets/'hf-cache')
    model.verify_index(index)
    fast = copy.copy(model)
    fast.trim_padding = True
    plan = cases(model.sdk.tokenize)
    plan_hash = write_json(out/'plan.json', plan)
    pairs = measure(model, fast, plan)
    for pair in pairs:
        apply_pair(index, 'real', pair)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stress(Path(tmp)/'control', pairs, model, fast)
    print('real and controlled replay passed', flush=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        synthetic, info = dataset(Path(tmp), 2000, 70000, 'uniform')
        for pair in pairs:
            apply_pair(synthetic, 'synthetic', pair)
    rows = [pair[0] for pair in pairs]
    with (out/'rows.csv').open('x', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    summary = dict(runtime=runtime, bank_sha256=file_hash(BANK), plan_sha256=plan_hash,
                   rows_sha256=file_hash(out/'rows.csv'), limit=LIMIT, recheck_gap=RECHECK_GAP,
                   real=dict(manifest_sha256=file_hash(manifest), tracks=len(index.tracks),
                             windows=len(index.segments), **{k:index.proof[k] for k in
                             ('checkpoint_sha256','checkpoint_revision','roberta_revision',
                              'preprocessing_version','model_version','index_version','feature_sha256')}),
                   synthetic=dict(seed=SEED+70000, tracks=2000, windows=70000, **info),
                   cache_control=['miss','hit'], overflow_tokens={lang:len(raw)
                       for lang, _, target, _, raw in plan if target > 256},
                   all=stats(rows), by_target={str(t):stats([r for r in rows if r['target']==t])
                       for t in TARGETS[:-1]}, by_language={lang:stats([r for r in rows if r['lang']==lang])
                       for lang in sorted(set(r['lang'] for r in rows))},
                   maxima={k:max(r[k] for r in rows) for k in rows[0] if k.endswith('_error')},
                   counts={k:sum(r[k] for r in rows) for k in rows[0] if k.endswith(('_changed','_recheck'))})
    write_json(out/'summary.json', summary)
    print(summary['all'], summary['counts'])


if __name__ == '__main__':
    main()
