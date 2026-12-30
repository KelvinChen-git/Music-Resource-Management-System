"""A-only offline replay of the frozen MUS-081 protocol. No network or media export."""
import argparse
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter_ns

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/audio-search'))
from discovery_alignment import locate, signature
from discovery_audio import decode_query, encode_query
from discovery_build import ROOT, checked_catalog, decode_audio, new_output, private_path, write_json
from discovery_index import ClapTextEncoder, DiscoveryIndex, SAMPLE_RATE, file_hash, require

MANIFEST = '3fc1df924c2ec3dc8e44350e7cff19bd5bef3332c94888bde600fe41a9f89d64'
# Label, start in ms, duration in seconds, libmp3lame bitrate or SoundFile format.
CASES = (
    ('wav', 5000, 10, 'WAV'),
    ('mp3', 5000, 10, 'MP3'),
    ('cbr64', 5000, 10, 64),
    ('cbr128', 5000, 10, 128),
    ('cbr192', 5000, 10, 192),
    ('offset_wav', 17373, 10, 'WAV'),
    ('offset_mp3', 17373, 10, 'MP3'),
    ('noise20', 17373, 10, 'MP3'),
    ('short5', 17373, 5, 'MP3'),
    ('short3', 17373, 3, 'MP3'),
)


def noisy(samples, number):
    rng = np.random.default_rng(8100 + number)
    noise = rng.standard_normal(len(samples))
    return (samples + noise * (np.linalg.norm(samples) / (10 * np.linalg.norm(noise)))).astype(np.float32)


def encode_clip(samples, fmt, out):
    import soundfile as sf

    if isinstance(fmt, int):
        # Seekable output lets LAME record encoder delay and padding for exact trimming.
        with tempfile.TemporaryDirectory(dir=out) as scratch:
            path = Path(scratch) / 'query.mp3'
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'f32le', '-ar', str(SAMPLE_RATE),
                            '-ac', '1', '-i', 'pipe:0', '-map_metadata', '-1', '-c:a', 'libmp3lame',
                            '-b:a', f'{fmt}k', str(path)], check=True, timeout=15,
                           input=samples.astype('<f4', copy=False).tobytes())
            raw = path.read_bytes()
            require(abs(len(raw) * 8 * SAMPLE_RATE / len(samples) / 1000 - fmt) < 2,
                    'Unexpected effective bitrate')
            return raw
    buffer = BytesIO()
    sf.write(buffer, samples, SAMPLE_RATE, format=fmt, subtype='FLOAT' if fmt == 'WAV' else 'MPEG_LAYER_III')
    return buffer.getvalue()


def candidates(index, vector, allowed):
    result = index.search(dict(reference_vector=vector, allowed_tracks=allowed, top_k=5,
                               retrieval_mode='segment', index_version=index.meta['index_version'],
                               model_version=index.meta['model_version']), None)
    rows = result['results']
    ids = [row['track_id'] for row in rows]
    require(len(ids) == len(set(ids)) == 5 and set(ids) <= {r['track_id'] for r in allowed},
            'Expected five distinct allowed candidates')
    return ids, rows[0]['segments'][0]['start_ms']


def scan(raw, samples, ids, references):
    start = perf_counter_ns()
    pcm = decode_query(raw)
    require(len(pcm) == samples, 'Query duration changed')
    query = signature(pcm)
    matches, elapsed = [], []
    for tid in ids:
        matches.append(locate(references[tid], query).start_ms)
        elapsed.append(perf_counter_ns() - start)
    return matches, elapsed[0], elapsed[-1]


def measure(raw, samples, source, encoder, index, allowed, references):
    vector = encode_query(raw, encoder)
    ids, clap = candidates(index, vector, allowed)
    matches, first_ns, five_ns = scan(raw, samples, ids, references)
    # Re-run ranking with the source excluded, so the sixth song can enter the shortlist.
    other, _ = candidates(index, vector, [r for r in allowed if r['track_id'] != source])
    negative, _, _ = scan(raw, samples, other, references)
    return dict(rank=ids.index(source) + 1 if source in ids else None, clap_ms=clap,
                estimates_ms=matches, excluded_ms=negative, first_ns=first_ns, five_ns=five_ns)


def run(output):
    import soundfile as sf

    out = new_output(output, 'a')
    base = private_path(ROOT/'.local/a/mus077/run-02', 'a', directory=True)
    assets = private_path(ROOT/'.local/a/mus074/dev20', 'a', directory=True)
    manifest = base/'index/manifest.json'
    require(file_hash(manifest) == MANIFEST, 'Expected MUS-077-A dev20 index')
    index = DiscoveryIndex(manifest)
    catalog, pins, digest = checked_catalog(base/'bound/catalog.json', base/'bound')
    require(digest == index.proof['catalog_sha256'] and len(catalog) == len(index.tracks) == 20
            and len(index.meta['segments']) == 624, 'Unexpected development collection')
    encoder = ClapTextEncoder(assets/'weights/music_audioset_epoch_15_esc_90.14.pt', assets/'cache')
    encoder.verify_index(index)
    proofs = {p['track_id']: p for p in index.proof['tracks']}
    references, allowed = {}, []
    for row in catalog:
        tid = row['track_id']
        require(row['content_sha256'] == index.tracks[tid]['content_sha256'])
        pcm, info = decode_audio(row['path'])
        require(info['pcm_sha256'] == proofs[tid]['pcm_sha256'])
        references[tid] = signature(pcm)
        allowed.append({k: index.tracks[tid][k] for k in ('track_id', 'content_bytes', 'content_md5')})

    rows = []
    for number, row in enumerate(catalog, 1):
        tid = row['track_id']
        pcm, info = decode_audio(row['path'])
        require(info['pcm_sha256'] == proofs[tid]['pcm_sha256'])
        for case, start, seconds, fmt in CASES:
            offset = start * SAMPLE_RATE // 1000
            samples = seconds * SAMPLE_RATE
            clip = pcm[offset:offset+samples]
            require(len(clip) == samples)
            raw = encode_clip(noisy(clip, number) if case == 'noise20' else clip, fmt, out)
            result = measure(raw, samples, tid, encoder, index, allowed, references)
            rows.append(dict(case=case, number=number, **result))
        print(number, 'complete', flush=True)
    encoder.verify_assets()
    require(all(file_hash(p) == sha for p, sha in pins.items()) and file_hash(manifest) == MANIFEST
            and file_hash(base/'index/features.npz') == index.meta['feature_sha256'], 'Assets changed')
    report = dict(manifest_sha256=MANIFEST, model=index.meta['model_version'], index=index.meta['index_version'],
                  soundfile=sf.__version__, libsndfile=sf.__libsndfile_version__,
                  ffmpeg=subprocess.check_output(['ffmpeg', '-version'], text=True).splitlines()[0],
                  signature_bytes=sum(x.nbytes for x in references.values()), rows=rows)
    print(write_json(out/'replay.json', report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output)
