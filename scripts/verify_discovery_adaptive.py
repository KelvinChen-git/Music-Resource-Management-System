"""MUS-083. Private B replay; only anonymous scalar observations leave memory."""
import argparse
from pathlib import Path
import tracemalloc

from verify_discovery_dual import sample, dual, SLOT, timed, winner
from prepare_discovery_assets import verify_assets
from discovery_alignment import dual_query, signature
from discovery_adaptive import locate_adaptive
from discovery_audio import decode_query, encode_query
from discovery_build import checked_catalog, decode_audio, new_output, write_json, private_path
from discovery_index import ClapTextEncoder, DiscoveryIndex, file_hash, require
from report_discovery_adaptive import observations, summarize, plan


def adaptive(raw, ref, length):
    return locate_adaptive(ref, length, dual_query(decode_query(raw)))


def compare(raw, ref, length, order, repeats):
    durations = [[], []]
    positions = [[], []]
    for j in range(repeats):
        for i in ((0, 1) if (j + order) % 2 == 0 else (1, 0)):
            result, ms = timed((dual, adaptive)[i], raw, ref, length)
            durations[i].append(ms)
            positions[i].append(result.start_ms)
            if i:
                scan = result
    require(all(len(set(p)) == 1 for p in positions), 'Unstable repeats')
    return dict(full=positions[0][0], adaptive=positions[1][0], ms=durations, mode=scan.mode,
                bins=scan.possible, evaluated=scan.evaluated)


def peak(fn, *args):
    # Warmed, separate from timings. Not process RSS or total native allocations.
    tracemalloc.start()
    try:
        fn(*args)
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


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
    allowed, pcm, refs = [], {}, {}
    for row in catalog:
        track, = [v for v in index.tracks.values() if v['content_sha256'] == row['content_sha256']]
        tid = track['track_id']
        require(tid not in pcm)
        allowed.append({k: track[k] for k in ('track_id', 'content_bytes', 'content_md5')})
        pcm[tid], _ = decode_audio(row['path'])
        refs[tid] = signature(pcm[tid])
    lengths = {tid: len(samples) for tid, samples in pcm.items()}
    results = dict(schema='mus083-v1', index=index.meta['index_version'], model=index.meta['model_version'],
                   features=index.meta['feature_sha256'], manifest=file_hash(path),
                   samples=list(lengths.values()), reference_bytes=sum(r.nbytes for r in refs.values()),
                   rows=[])
    for i, (split, number, start, fmt, snr) in enumerate(observations()):
        source = list(pcm)[number-1]
        raw = sample(pcm[source], start, fmt, snr, number)
        vector = encode_query(raw, encoder)
        first, clap = winner(index, vector, allowed)
        other, _ = winner(index, vector, [v for v in allowed if v['track_id'] != source])
        require(other != source)
        yes = compare(raw, refs[first], lengths[first], i, 2)
        no = compare(raw, refs[other], lengths[other], i, 1)
        results['rows'].append(dict(case=[split, number, start, fmt, snr], top1=first == source,
                                    clap=clap, positive=yes, negative=no))
        if (i+1) % 20 == 0:
            print('Processed', i+1, flush=True)
    results['peak_bytes'] = []
    for number, tid in enumerate(pcm, 1):
        raw = sample(pcm[tid], 48995, 'MP3', None, number)
        results['peak_bytes'].append([peak(fn, raw, refs[tid], lengths[tid]) for fn in (dual, adaptive)])
    write_json(out/'result.json', results)
    print(summarize(results))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output', type=Path, required=True)
    run(cli.parse_args().output)
