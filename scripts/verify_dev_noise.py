"""MUS-082-A. Paired local replay on development music with a never-indexed control."""
import argparse
from pathlib import Path
from time import perf_counter_ns

import numpy as np

from dev_noise_alignment import downsample, fallback
from verify_dev20_alignment import MANIFEST, encode_clip
from discovery_alignment import signature, locate
from discovery_audio import decode_query, encode_query
from discovery_build import ROOT, checked_catalog, decode_audio, new_output, private_path, write_json
from discovery_index import (ClapTextEncoder, DiscoveryIndex, SAMPLE_RATE, WINDOW_SAMPLES,
                             file_hash, matrix, require, strict_json, window_bounds)

DATASET = 'a4c5e0a3da9e6b01ed6d7154abb4843c763d22d34905db88813f415e712fbebe'
CATALOG = 'a6ecd80357a30bb33e72526276532e3e9be9671176542316a66f5a718124e0d3'
PRIOR = '0347e3ab8f6fe07c05f485d03a4e049c2fc0e548a4f16973bbf56e5a87ee2648'
START = 17373


def select(rows):
    groups, selected = set(), []
    for row in rows:
        group = row['creator_component']
        require(group and row['official_split'] == 'train'
                and row['audio_license']['family'] in ('by', 'by-sa'))
        if group not in groups:
            groups.add(group)
            selected.append(row)
        if len(selected) == 30:
            return selected
    raise ValueError('Insufficient distinct training groups')


def sources(slot, index, pins):
    base = slot/'mus077/run-02/bound'
    rows, evidence, digest = checked_catalog(base/'catalog.json', base)
    require(digest == index.proof['catalog_sha256'] and len(rows) == len(index.tracks) == 20)
    pins.update(evidence)
    proofs = {r['track_id']: r for r in index.proof['tracks']}
    result = []
    for row in rows:
        tid = row['track_id']
        require(row['content_sha256'] == proofs[tid]['content_sha256'])
        result.append((row['path'], proofs[tid]['pcm_sha256'], tid))

    def read(path, sha):
        path = private_path(path, 'a')
        pins[path] = sha
        require(file_hash(path) == sha)
        return strict_json(path.read_bytes())

    catalog = read(slot/'mus045/corpus/catalog-1.json', CATALOG)
    train = {r['source_track_id']: r for r in catalog['tracks'] if r['split'] == 'train'}
    dataset = read(slot/'mus045/source-02/dataset.json', DATASET)
    for row in select(dataset['selected']['train']):
        tid = row['source_track_id']
        track = train[tid]
        require(track['key'] == 'train/' + tid and row['audio_sha256'] == track['audio_sha256'])
        path = private_path(slot/'mus045/corpus'/track['key']/'attempt-1/audio.mp3', 'a')
        pins[path] = row['audio_sha256']
        require(file_hash(path) == pins[path])
        result.append((path, track['decode']['pcm_sha256'], None))
    require(len({digest for _, digest, _ in result}) == 50)
    return result


def encode_track(pcm, encoder):
    windows = window_bounds(len(pcm))
    vectors = []
    for i in range(0, len(windows), 4):
        batch = windows[i:i+4]
        waveforms = np.zeros((len(batch), WINDOW_SAMPLES), np.float32)
        for j, (start, end) in enumerate(batch):
            waveforms[j, :end-start] = pcm[start:end]
        vectors.append(matrix(encoder.encode_audio(waveforms), (len(batch), 512)).astype(np.float32))
    return matrix(np.concatenate(vectors), (len(windows), 512))


def shortlist(scores, allowed):
    # Per-recording scores are independent. Apply visibility before truncating to five.
    ids = sorted(allowed, key=lambda i: (-scores[i][0], i))[:5]
    require(len(ids) == len(set(ids)) == 5)
    return ids, scores[ids[0]][1]


def spectral(ids, refs, query):
    return [locate(refs[i], query).start_ms for i in ids]


def verify_prior(old, scores, source, refs, query):
    for exclude, key in [(False, 'estimates_ms'), (True, 'excluded_ms')]:
        ids, pos = shortlist(scores, [i for i in range(1, 21) if not exclude or i != source])
        if not exclude:
            require(old['rank'] == (ids.index(source)+1 if source in ids else None)
                    and old['clap_ms'] == pos, '081 ranking regression')
        require(spectral(ids, refs, query) == old[key], '081 alignment regression')


def measure(raw, encoder, vectors, refs, waves, source, prior):
    query = matrix(np.asarray([encode_query(raw, encoder)]), (1, 512))[0]
    scores = {}
    for number, block in vectors.items():
        values = block @ query
        j = int(values.argmax())
        scores[number] = (float(values[j]), j * 5000)
    ids, start = shortlist(scores, vectors)
    begin = perf_counter_ns()
    pcm = decode_query(raw)
    require(len(pcm) == WINDOW_SAMPLES)
    sig = signature(pcm)
    first = spectral(ids, refs, sig)
    middle = perf_counter_ns()
    extra = fallback(first, ids, waves, pcm)
    end = perf_counter_ns()
    result = dict(rank=ids.index(source)+1 if source in ids else None, clap_ms=start,
                  spectral=first, waveform=extra, baseline_ns=middle-begin, total_ns=end-begin)
    if source in vectors:
        other, _ = shortlist(scores, [i for i in vectors if i != source])
        require(source not in other)
        negative = spectral(other, refs, sig)
        result.update(excluded=negative, excluded_waveform=fallback(negative, other, waves, pcm))
    if prior is not None:
        verify_prior(prior, scores, source, refs, sig)
    return result


def run(output):
    out = new_output(output, 'a')
    slot = ROOT/'.local/a'
    assets = private_path(slot/'mus074/dev20', 'a', directory=True)
    manifest = private_path(slot/'mus077/run-02/index/manifest.json', 'a')
    previous = ROOT/'docs/verification/MUS-081-A.json'
    require(file_hash(manifest) == MANIFEST and file_hash(previous) == PRIOR)
    history = {(r['number'], r['case']): r for r in strict_json(previous.read_bytes())['rows']}
    index = DiscoveryIndex(manifest)
    pins = {manifest: MANIFEST, manifest.parent/'features.npz': index.meta['feature_sha256']}
    recordings = sources(slot, index, pins)
    encoder = ClapTextEncoder(assets/'weights/music_audioset_epoch_15_esc_90.14.pt', assets/'cache')
    encoder.verify_index(index)
    refs, waves, vectors, clips = {}, {}, {}, {}
    for i, (path, digest, tid) in enumerate(recordings, 1):
        pcm, info = decode_audio(path)
        require(info['pcm_sha256'] == digest)
        offset = START * SAMPLE_RATE // 1000
        clips[i] = pcm[offset:offset+WINDOW_SAMPLES].copy()
        require(len(clips[i]) == WINDOW_SAMPLES)
        if i <= 40:
            refs[i], waves[i] = signature(pcm), downsample(pcm)
            vectors[i] = index.segments[index.indices[tid]] if tid else encode_track(pcm, encoder)
        print('prepared', i, flush=True)

    rows, replayed = [], 0
    for i, clip in clips.items():
        noise = np.random.default_rng(8100+i).standard_normal(len(clip))
        for snr in (None, 20, 10, 0):
            samples = clip if snr is None else (clip + noise * (
                np.linalg.norm(clip) / (10**(snr/20) * np.linalg.norm(noise)))).astype(np.float32)
            raw = encode_clip(samples, 'MP3', out)
            old = None
            if i <= 20 and snr in (None, 20):
                old = history[i, 'offset_mp3' if snr is None else 'noise20']
                replayed += 1
            result = measure(raw, encoder, vectors, refs, waves, i, old)
            rows.append(dict(number=i, snr=snr, **result))
        print('measured', i, flush=True)
    encoder.verify_assets()
    require(all(file_hash(path) == sha for path, sha in pins.items()))
    report = dict(schema='mus082-v1', manifest=MANIFEST, dataset=DATASET, catalog=CATALOG,
                  model=index.meta['model_version'], replayed=replayed, windows=sum(map(len, vectors.values())),
                  spectral_bytes=sum(r.nbytes for r in refs.values()),
                  waveform_bytes=sum(w.nbytes for w in waves.values()), rows=rows)
    print(write_json(out/'replay.json', report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output)
