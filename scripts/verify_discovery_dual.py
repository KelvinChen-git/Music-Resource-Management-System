"""MUS-080 private, paired single/dual phase replay. No server or media output."""
import argparse
from io import BytesIO
from pathlib import Path

import numpy as np
import soundfile as sf

from verify_discovery_alignment import SLOT, refine, timed, winner
from prepare_discovery_assets import verify_assets
from dev_noise_alignment import downsample, match
from discovery_alignment import dual_query, locate_dual, signature
from discovery_audio import decode_query, encode_query
from discovery_build import checked_catalog, decode_audio, new_output, write_json, private_path
from discovery_index import ClapTextEncoder, DiscoveryIndex, WINDOW_SAMPLES, file_hash, require
from report_discovery_dual import cases, plan, summarize


def dual(raw, ref, samples):
    query = dual_query(decode_query(raw))
    return locate_dual(ref, samples, query)


def sample(pcm, start, fmt, snr, number):
    clip = pcm[start * 48:start * 48 + WINDOW_SAMPLES]
    require(len(clip) == WINDOW_SAMPLES)
    if snr is not None:
        noise = np.random.default_rng(80000 + 1000 * number + start).standard_normal(len(clip))
        scale = np.linalg.norm(clip) / (10**(snr/20) * np.linalg.norm(noise))
        clip = (clip + noise * scale).astype(np.float32)
    buf = BytesIO()
    sf.write(buf, clip, 48000, format=fmt, subtype='FLOAT' if fmt == 'WAV' else 'MPEG_LAYER_III')
    return buf.getvalue()


def compare(raw, tid, refs, lengths, waves, noisy, reverse):
    methods = [('single', refine, (raw, refs[tid])), ('dual', dual, (raw, refs[tid], lengths[tid]))]
    data = {}
    for name, fn, args in methods[::-1] if reverse else methods:
        estimate, ms = timed(fn, *args)
        data[name] = dict(pos=estimate.start_ms, score=estimate.score, gap=estimate.margin, ms=ms)
    if noisy and data['dual']['pos'] is None:
        # Only A's per-track matcher, not a simulation of five eligible tracks.
        pos, ms = timed(lambda: match(waves[tid], downsample(decode_query(raw))))
        data['wave'] = dict(pos=pos, ms=ms)
    return data


def run(output):
    cfg = plan()
    out = new_output(output, 'b')
    assets = SLOT/'assets'
    verify_assets(assets, 'b')
    music = assets/'music'
    catalog, _, _ = checked_catalog(music/'catalog.json', music)
    path = private_path(SLOT/'index-01/manifest.json', 'b')
    index = DiscoveryIndex(path)
    require(index.meta['feature_sha256'] == cfg['feature_sha256'] and len(index.tracks) == 2)
    encoder = ClapTextEncoder(assets/'model/music_audioset_epoch_15_esc_90.14.pt', assets/'hf-cache')
    encoder.verify_index(index)
    allowed, pcm, refs, waves = [], {}, {}, {}
    for row in catalog:
        track, = [v for v in index.tracks.values() if v['content_sha256'] == row['content_sha256']]
        tid = track['track_id']
        require(tid not in pcm)
        allowed.append({k: track[k] for k in ('track_id', 'content_bytes', 'content_md5')})
        pcm[tid], _ = decode_audio(row['path'])
        refs[tid] = signature(pcm[tid])
        waves[tid] = downsample(pcm[tid])
    lengths = {tid: len(samples) for tid, samples in pcm.items()}
    results = dict(schema='mus080-v1', index=index.meta['index_version'], model=index.meta['model_version'],
                   features=index.meta['feature_sha256'], manifest=file_hash(path),
                   samples=list(lengths.values()), reference_bytes=sum(r.nbytes for r in refs.values()),
                   wave_bytes=sum(w.nbytes for w in waves.values()), rows=[])
    for i, (split, number, start, fmt, snr) in enumerate(cases(cfg)):
        source = list(pcm)[number-1]
        raw = sample(pcm[source], start, fmt, snr, number)
        require(len(decode_query(raw)) == WINDOW_SAMPLES)
        vector, encode_ms = timed(encode_query, raw, encoder)
        first, clap = winner(index, vector, allowed)
        other, _ = winner(index, vector, [v for v in allowed if v['track_id'] != source])
        require(other != source)
        args = refs, lengths, waves, snr is not None, i % 2
        positive = compare(raw, first, *args)
        negative = compare(raw, other, *args)
        results['rows'].append(dict(split=split, recording=number, start=start, format=fmt, snr=snr,
                                    top1=first == source, clap=clap, encode_ms=encode_ms,
                                    positive=positive, negative=negative))
        if (i+1) % 12 == 0:
            print('Processed', i+1, flush=True)
    write_json(out/'result.json', results)
    print(summarize(results))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output', type=Path, required=True)
    run(cli.parse_args().output)
