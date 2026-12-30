"""Private offline replay. Requires the pinned B development assets. No media output."""
import argparse
from io import BytesIO
from pathlib import Path
import time

import soundfile as sf

from prepare_discovery_assets import ROOT, verify_assets
import discovery_alignment as align
from discovery_audio import decode_query, encode_query
from discovery_build import checked_catalog, decode_audio, new_output, private_path, write_json
from discovery_index import (ClapTextEncoder, DiscoveryIndex, SAMPLE_RATE, WINDOW_SAMPLES,
                             file_hash, require)
from report_discovery_alignment import plan, summarize

SLOT = ROOT/'.local/b/mus068'


def timed(fn, *args):
    start = time.perf_counter_ns()
    value = fn(*args)
    return value, round((time.perf_counter_ns() - start) / 1e6, 4)


def winner(index, vector, allowed):
    body = dict(reference_vector=vector, allowed_tracks=allowed, top_k=1, retrieval_mode='segment',
                index_version=index.meta['index_version'], model_version=index.meta['model_version'])
    row, = index.search(body, None)['results']
    return row['track_id'], row['segments'][0]['start_ms']


def refine(raw, reference):
    # Keep the extra decode in the measured cost: the online encoder returns only a vector.
    return align.locate(reference, align.signature(decode_query(raw)))


def measure(clip, fmt, source, encoder, index, allowed, references):
    buf = BytesIO()
    sf.write(buf, clip, SAMPLE_RATE, format=fmt, subtype='FLOAT' if fmt == 'WAV' else 'MPEG_LAYER_III')
    raw = buf.getvalue()
    vector, encode_ms = timed(encode_query, raw, encoder)
    (first, start), search_ms = timed(winner, index, vector, allowed)
    estimate, extra_ms = timed(refine, raw, references[first])
    other, _ = winner(index, vector, [row for row in allowed if row['track_id'] != source])
    require(other != source)
    negative = refine(raw, references[other])
    return dict(top1=first == source, clap_ms=start, estimate_ms=estimate.start_ms,
                score=round(estimate.score, 6), margin=round(estimate.margin, 6),
                negative_ms=negative.start_ms, negative_score=round(negative.score, 6),
                negative_margin=round(negative.margin, 6), encode_ms=encode_ms,
                search_ms=search_ms, extra_ms=extra_ms)


def main(output, manifest):
    cfg = plan()
    out = new_output(output, 'b')
    assets = SLOT/'assets'
    verify_assets(assets, 'b')
    music = assets/'music'
    catalog, _, _ = checked_catalog(music/'catalog.json', music)
    path = private_path(manifest, 'b')
    index = DiscoveryIndex(path)
    require(index.meta['feature_sha256'] == cfg['feature_sha256'] and len(index.tracks) == 2)
    encoder = ClapTextEncoder(assets/'model/music_audioset_epoch_15_esc_90.14.pt', assets/'hf-cache')
    encoder.verify_index(index)
    allowed, recordings, references = [], {}, {}
    report = dict(schema='sonora-alignment-v1', index=index.meta['index_version'],
                  model=index.meta['model_version'], manifest_sha256=file_hash(path),
                  feature_sha256=index.meta['feature_sha256'], references=[], queries=[])
    for row in catalog:
        # Local index IDs can differ from Java IDs. Bind by full content digest.
        track, = [v for v in index.tracks.values() if v['content_sha256'] == row['content_sha256']]
        tid = track['track_id']
        require(tid not in recordings)
        allowed.append({k: track[k] for k in ('track_id', 'content_bytes', 'content_md5')})
        pcm, _ = decode_audio(row['path'])
        recordings[tid] = pcm
        ref, elapsed = timed(align.signature, pcm)
        references[tid] = ref
        report['references'].append(dict(samples=len(pcm), signature_bytes=ref.nbytes, build_ms=elapsed))
    for split in ('regression', 'unseen'):
        for number, (tid, pcm) in enumerate(recordings.items(), 1):
            for start in cfg[split]:
                offset = start * SAMPLE_RATE // 1000
                clip = pcm[offset:offset+WINDOW_SAMPLES]
                require(len(clip) == WINDOW_SAMPLES)
                for fmt in cfg['formats']:
                    result = measure(clip, fmt, tid, encoder, index, allowed, references)
                    report['queries'].append(dict(split=split, recording=number, format=fmt,
                                                  start_ms=start, **result))
            print(split, number, 'complete', flush=True)
    write_json(out/'result.json', report)
    print(summarize(report))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output', type=Path, required=True)
    cli.add_argument('--manifest', type=Path, default=SLOT/'index-01/manifest.json')
    args = cli.parse_args()
    main(args.output, args.manifest)
