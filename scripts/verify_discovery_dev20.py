"""Replay MUS-035 development queries against the private worker search function."""
import argparse
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from prepare_discovery_dev20 import pinned
from discovery_build import ROOT, private_path
from discovery_index import ClapTextEncoder, DiscoveryIndex, MODEL_VERSION, require, strict_json

TOLERANCE = 1e-6


def reference():
    run = strict_json((ROOT / 'docs/verification/MUS-035-results.json').read_bytes())['run']

    def read(name):
        return pinned(ROOT / '.local/a/mus035/run-02' / name, run['artifact_sha256'][name])

    tracks = strict_json(read('corpus-manifest.json'))['tracks']
    windows = strict_json(read('segments.json'))
    queries = strict_json(read('queries.json'))['queries']
    with np.load(BytesIO(read('vectors.npz')), allow_pickle=False) as data:
        whole, segments, text = (data[key + '_vectors'] for key in ('whole', 'segment', 'text'))
    require(len(tracks) == len(whole) == 40 and len(windows) == len(segments) == 1557
            and len(queries) == len(text) == 8)
    return tracks, windows, queries, whole, segments, text


def align(index, tracks, windows):
    # Historical IDs may differ. Join by content before matching clip boundaries.
    by_hash = {r['content_sha256']: i for i, r in enumerate(tracks)
               if r['source_provider'] == 'incompetech'}
    require(set(by_hash) == {t['content_sha256'] for t in index.meta['tracks']},
            'Historical recording set differs')
    selected = [by_hash[t['content_sha256']] for t in index.meta['tracks']]
    old_ids = {t['track_id']: tracks[i]['track_id'] for t, i in zip(index.meta['tracks'], selected)}
    require(len(set(old_ids.values())) == len(selected) and all(
        t['duration_ms'] == tracks[i]['duration_ms'] for t, i in zip(index.meta['tracks'], selected)))
    offsets = {(w['track_id'], w['start_ms'], w['end_ms']): i for i, w in enumerate(windows)
               if w['track_id'] in old_ids.values()}
    rows = []
    for w in index.meta['segments']:
        key = old_ids[w['track_id']], w['start_ms'], w['end_ms']
        require(key in offsets, 'Clip boundaries differ')
        rows.append(offsets.pop(key))
    require(not offsets, 'Historical clip coverage differs')
    return selected, rows


def compare(rows, expected):
    require([r['track_id'] for r in rows] == [t for t, _, _ in expected], 'Ranking differs')
    errors = []
    for row, (_, score, window) in zip(rows, expected):
        clip = row['segments'][0]
        require((clip['start_ms'], clip['end_ms']) == window[:2], 'Best clip differs')
        errors.extend((abs(row['score'] - score), abs(clip['score'] - window[2])))
    require(all(e <= TOLERANCE for e in errors), 'Score drift exceeds tolerance')
    return float(max(errors))


def replay(index, encoder):
    tracks, windows, queries, whole, segments, text = reference()
    selected, rows = align(index, tracks, windows)
    require(len(selected) == 20 and len(rows) == 624)
    delta = max(float(np.max(abs(old - current))) for old, current in (
        (whole[selected], index.whole), (segments[rows], index.segments)))
    require(delta <= TOLERANCE, 'Audio vectors differ')
    allowed = [{k: t[k] for k in ('track_id', 'content_md5', 'content_bytes')}
               for t in index.meta['tracks']]
    errors = []
    for query, vector in zip(queries, text, strict=True):
        # Score the original offline vectors independently, over just these 20 recordings.
        best = {}
        for i in rows:
            w = windows[i]
            item = (w['start_ms'], w['end_ms'], float(segments[i] @ vector))
            tid = w['track_id']
            if tid not in best or item[2] > best[tid][2]:
                best[tid] = item
        for mode in ('segment', 'whole_track'):
            expected = []
            for track, i in zip(allowed, selected):
                clip = best[tracks[i]['track_id']]
                score = float(whole[i] @ vector) if mode == 'whole_track' else clip[2]
                expected.append((track['track_id'], score, clip))
            expected.sort(key=lambda r: (-r[1], int(r[0])))
            result = index.search(dict(query_text=query['text'], allowed_tracks=allowed,
                retrieval_mode=mode, top_k=len(allowed), index_version=index.meta['index_version'],
                model_version=MODEL_VERSION), encoder)
            errors.append(compare(result['results'], expected))
    return dict(scope='development_parity_only', rankings=len(errors), tracks=len(selected),
                segments=len(rows), best_clips=len(errors) * len(selected),
                max_vector_error=delta, max_score_error=max(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('--index', '--checkpoint', '--offline-cache'):
        parser.add_argument(flag, type=Path, required=True)
    args = parser.parse_args()
    index = DiscoveryIndex(private_path(args.index, 'a'))
    require(index.meta['engine_kind'] == 'clap_identity')
    encoder = ClapTextEncoder(private_path(args.checkpoint, 'a'),
                              private_path(args.offline_cache, 'a', directory=True))
    encoder.verify_index(index)
    result = replay(index, encoder)
    encoder.verify_assets()
    print(json.dumps(result, allow_nan=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'status': 'failed', 'error_type': type(error).__name__,
                          'detail': getattr(error, 'kind', None)}))
        raise SystemExit(1)
