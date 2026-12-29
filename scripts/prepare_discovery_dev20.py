"""Repackage the pinned MUS-032/033 recordings for private A worker tests only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/audio-search'))
from discovery_build import ROOT, basename, checked_catalog, new_output, private_path, write_json
from discovery_index import MAX_BYTES, regular, require, strict_json, track_id


SOURCE_SHA = '2747406a250ddd5a704fd2ba045c2f16741c373635e6c467eaae34a69bef867a'
IMPORT_SHA = '1cf24cff5eeceaca587d607e5dae96a47da3ee806b067158f700eba773321cc3'


def pinned(path, expected, limit=16 * 1024 * 1024):
    with regular(private_path(path, 'a')).open('rb') as source:
        raw = source.read(limit + 1)
    require(0 < len(raw) <= limit, 'Development input size outside bounds')
    require(hashlib.sha256(raw).hexdigest() == expected, 'Development input changed')
    return raw


def prepare(output):
    slot = ROOT / '.local/a'
    source = slot / 'mus032/batch-01'
    manifest = strict_json(pinned(source / 'manifest.json', SOURCE_SHA))
    imported = strict_json(pinned(slot / 'mus033/import/catalog.json', IMPORT_SHA))
    require(imported['source_manifest_sha256'] == SOURCE_SHA and imported['slot'] == 'a')
    matches = [row for row in imported['audioTracks'] if row['sourceProvider'] == 'incompetech']
    bindings = {row['sourceId']: row for row in matches}
    require(len(matches) == len(bindings) == len(manifest['tracks']) == 20
            and set(bindings) == {row['source_id'] for row in manifest['tracks']})
    target = new_output(output, 'a')
    evidence = []
    for name, snapshot in manifest['snapshots'].items():
        name = basename(name)
        raw = pinned(source / name, snapshot['sha256'], 4 * 1024 * 1024)
        with (target / name).open('xb') as dest:
            dest.write(raw)
        evidence.append({'filename': name, 'sha256': snapshot['sha256']})

    tracks = []
    for item in manifest['tracks']:
        binding = bindings[item['source_id']]
        require(binding['fullBytesVerified'] is True and binding['rangeVerified'] is True
                and binding['sha256'] == item['sha256'] and binding['contentBytes'] == item['bytes']
                and binding['sourceUrl'] == item['source_url'] and binding['licenseUrl'] == item['license_url'],
                'Source and historical import disagree')
        filename = basename(item['audio_filename'])
        audio = pinned(source / filename, item['sha256'], MAX_BYTES)
        with (target / filename).open('xb') as dest:
            dest.write(audio)
        identity = dict(track_id=track_id(str(binding['musicId'])), content_bytes=item['bytes'],
                        content_md5=hashlib.md5(audio).hexdigest(), content_sha256=item['sha256'])
        proof = {key: item[key] for key in ('source_url', 'license_url', 'title', 'artist',
                                             'attribution', 'changes')}
        proof.update(identity, schema='sonora-discovery-source-proof-v1', evidence=evidence)
        proof_name = Path(filename).with_suffix('.source.json').name
        tracks.append(dict(identity, audio_filename=filename, proof_filename=proof_name,
                           proof_sha256=write_json(target / proof_name, proof)))

    # These IDs record historical imports, never a current Java approval or access grant.
    pending = target / 'catalog.pending'
    write_json(pending, dict(schema='sonora-discovery-catalog-v1', tracks=tracks))
    rows, _, digest = checked_catalog(pending, target)
    pending.rename(target / 'catalog.json')
    return dict(scope='private_worker_only', tracks=len(rows), catalog_sha256=digest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    os.umask(0o077)
    try:
        print(json.dumps(prepare(parser.parse_args().output)))
    except Exception as error:
        print(json.dumps({'status': 'failed', 'error_type': type(error).__name__}))
        raise SystemExit(1)
