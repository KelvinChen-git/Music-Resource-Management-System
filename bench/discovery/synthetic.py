"""Offline exact-search microbenchmark, with synthetic vectors only (Linux)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import sys
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'services/audio-search'))
from discovery_build import DiscoveryIndex, file_hash, new_output, require, write_json
from discovery_index import FixtureEncoder

SEED = 70069
SIZES = [(100, 1000), (400, 10000), (2000, 70000)]


def unit(a):
    return a / np.linalg.norm(a, axis=1, keepdims=True)


def dataset(folder, n, m, distribution):
    rng = np.random.default_rng(SEED + m)
    queries = unit(rng.standard_normal((5, 512), dtype=np.float32))
    vectors = unit(rng.standard_normal((m, 512), dtype=np.float32))
    if distribution == 'uniform':
        sizes = np.full(n, m // n)
    else:
        # Guarantee two short tracks; distribute the rest with a heavy tail.
        sizes = np.ones(n, dtype=int)
        weights = np.arange(1, n - 1, dtype=float) ** -0.8
        sizes[2:] += rng.multinomial(m - n, weights / weights.sum())
    require(sizes.sum() == m and sizes.min() > 0)
    tracks, segments, means = [], [], []
    offset = 0
    for i, length in enumerate(sizes.tolist()):
        tid = str(i + 1)
        tracks.append(dict(track_id=tid, duration_ms=(length+1)*5000, content_bytes=i+1,
                           content_md5=f'{i+1:032x}', content_sha256=f'{i+1:064x}'))
        # Tied tracks, same-score repeated hits, overlapping windows.
        if i < 2:
            vectors[offset:offset+length] = queries[0]
        means.append(vectors[offset:offset+length].astype(np.float64).mean(axis=0))
        for j in range(length):
            segments.append(dict(track_id=tid, segment_id=f's{offset+j}',
                                 start_ms=j*5000, end_ms=j*5000+10000))
        offset += length
    features = folder/'features.npz'
    np.savez(features, segments=vectors, whole=unit(np.array(means)).astype(np.float32))
    meta = dict(schema='sonora-discovery-index-v1', engine_kind='synthetic_fixture',
                model_version='synthetic-vector-v1', index_version=f'bench-{distribution}-{m}',
                dimension=512, tracks=tracks, segments=segments, feature_sha256=file_hash(features),
                fixture_queries={str(i):v.tolist() for i,v in enumerate(queries)})
    manifest = folder/'manifest.json'
    manifest_sha = write_json(manifest, meta)
    index = DiscoveryIndex(manifest)
    return index, dict(manifest_sha256=manifest_sha, feature_sha256=meta['feature_sha256'],
                       shortest=int(sizes.min()), longest=int(sizes.max()),
                       stored_segment_bytes=vectors.nbytes, loaded_segment_bytes=index.segments.nbytes,
                       loaded_dtype=str(index.segments.dtype))

def run_case(out, n, m, distribution):
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        index, info = dataset(Path(tmp), n, m, distribution)
        encoder = FixtureEncoder(index, enabled=True)
        rng = np.random.default_rng(SEED)
        ids = rng.permutation(list(index.tracks)).tolist()
        results = []
        for fraction in (1, 10, 100):
            visible = ids[:n * fraction // 100]
            allowed = [{k:index.tracks[tid][k] for k in ('track_id','content_md5','content_bytes')}
                       for tid in visible]
            for mode in ('segment','whole_track'):
                query = dict(allowed_tracks=allowed, retrieval_mode=mode, index_version=index.meta['index_version'],
                             model_version=index.meta['model_version'])
                reference = {}
                for q in range(5):
                    ranked = index.search(dict(query, query_text=str(q), top_k=20), encoder)['results']
                    require(len(ranked) == min(len(visible), 20))
                    require(len({r['track_id'] for r in ranked}) == len(ranked))
                    require(all(r['track_id'] in visible for r in ranked))
                    if fraction == 100 and q == 0:
                        require([r['track_id'] for r in ranked[:2]] == ['1','2'], 'Tie ordering')
                    reference[q] = ranked
                for k in (1,5,10,20):
                    samples = []
                    for repeat in range(3):
                        times, outer = [], []
                        for q in range(5):
                            request = dict(query, query_text=str(q), top_k=k)
                            start = time.perf_counter_ns()
                            response = index.search(request, encoder)
                            outer.append((time.perf_counter_ns() - start)/1e6)
                            times.append(response['timings_ms']['retrieval'])
                            require(response['results'] == reference[q][:k], 'Prefix or repeat mismatch')
                        samples.append(dict(repeat=repeat+1, retrieval_ms=times, in_process_ms=outer))
                    results.append(dict(mode=mode,k=k,visibility_percent=fraction,visible=len(allowed),
                                        visible_segments=sum(len(index.indices[i]) for i in visible),
                                        rounds=samples,median_ms=float(np.median([r['retrieval_ms'] for r in samples]))))
                write_json(out/f'{distribution}-{m}-{mode}-{fraction}-oracle.json', reference)
        result = dict(distribution=distribution, tracks=n, segments=m, **info, results=results)
        write_json(out/f'{distribution}-{m}.json', result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    require(sys.platform == 'linux' and all(os.environ.get(key) == '1' for key in
            ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS']), 'Use Linux with one BLAS thread')
    out = new_output(args.output, 'b')
    cases = []
    for n,m in SIZES:
        for dist in ('uniform','long_tail'):
            data = run_case(out, n, m, dist)
            cases.append(dict(tracks=n,segments=m,distribution=dist,
                              sha256=file_hash(out/f'{dist}-{m}.json')))
            print(dist,m,'passed',flush=True)
    write_json(out/'summary.json',dict(kind='synthetic_fixture',seed=SEED,numpy=np.__version__,
               process_peak_rss_KiB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,cases=cases))


if __name__ == '__main__':
    main()
