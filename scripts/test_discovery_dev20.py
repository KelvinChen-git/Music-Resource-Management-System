"""Synthetic evidence and vectors only. No audio decoder, network, DB or weights."""
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import prepare_discovery_dev20 as stage
from discovery_build import ROOT
from discovery_index import DiscoveryError
from verify_discovery_dev20 import align, compare


def save(path, data):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


class StageTests(unittest.TestCase):
    def setUp(self):
        parent = stage.ROOT / '.local/a'
        parent.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.slot = root / '.local/a'
        self.target = self.slot / 'prepared'
        self.src = self.slot / 'mus032/batch-01'
        self.src.mkdir(parents=True)
        self.catalog = self.slot / 'mus033/import/catalog.json'
        self.catalog.parent.mkdir(parents=True)
        snapshot = save(self.src / 'proof.html', b'synthetic source snapshot')
        tracks, self.rows = [], []
        for i in range(20):
            name = f'{i}.mp3'
            data = f'synthetic bytes {i}'.encode()
            digest = save(self.src / name, data)
            url = f'https://example.org/{i}'
            license_url = 'https://creativecommons.org/licenses/by/4.0/'
            tracks.append(dict(source_id=i, source_url=url, license_url=license_url, title='title',
                               artist='artist', attribution='credit', changes='none',
                               audio_filename=name, sha256=digest, bytes=len(data)))
            self.rows.append(dict(sourceProvider='incompetech', sourceId=i, musicId=100+i,
                                  sourceUrl=url, licenseUrl=license_url, sha256=digest,
                                  contentBytes=len(data), fullBytesVerified=True, rangeVerified=True))
        manifest = dict(tracks=tracks, snapshots={'proof.html': dict(sha256=snapshot)})
        self.pin = save(self.src / 'manifest.json', manifest)
        self.enterContext(patch.multiple(stage, ROOT=root, SOURCE_SHA=self.pin))
        self.pin_import()

    def pin_import(self):
        digest = save(self.catalog, dict(source_manifest_sha256=self.pin, slot='a', audioTracks=self.rows))
        self.enterContext(patch.object(stage, 'IMPORT_SHA', digest))

    def test_proof_and_no_overwrite(self):
        result = stage.prepare(self.target)
        catalog = self.target / 'catalog.json'
        rows, _, digest = stage.checked_catalog(catalog, self.target)
        self.assertEqual(result, dict(scope='private_worker_only', tracks=20, catalog_sha256=digest))
        self.assertEqual([r['track_id'] for r in rows], list(map(str, range(100, 120))))
        self.assertEqual(rows[0]['source']['evidence'][0]['filename'], 'proof.html')
        with self.assertRaises(FileExistsError):
            stage.prepare(self.target)

    def test_changed_private_inputs(self):
        for path in (self.catalog, self.src / 'manifest.json', self.src / 'proof.html', self.src / '19.mp3'):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b' ')
                target = self.slot / ('new-' + path.name)
                with self.assertRaises(DiscoveryError):
                    stage.prepare(target)
                self.assertFalse((target / 'catalog.json').exists())
                path.write_bytes(original)

    def test_partial_historical_verification(self):
        self.rows[-1]['rangeVerified'] = False
        self.pin_import()
        with self.assertRaises(DiscoveryError):
            stage.prepare(self.target)
        self.assertFalse((self.target / 'catalog.json').exists())

    def test_duplicate_source(self):
        self.rows.append(self.rows[0])
        self.pin_import()
        with self.assertRaises(DiscoveryError):
            stage.prepare(self.target)
        self.assertFalse(self.target.exists())

    def test_duplicate_music_id(self):
        self.rows[-1]['musicId'] = self.rows[0]['musicId']
        self.pin_import()
        with self.assertRaises(DiscoveryError):
            stage.prepare(self.target)
        self.assertFalse((self.target / 'catalog.json').exists())

    def test_slot_and_read_limit(self):
        with self.assertRaises(DiscoveryError):
            stage.prepare(ROOT / '.local/b/outside-slot')
        with self.assertRaises(DiscoveryError):
            stage.pinned(self.src / 'manifest.json', self.pin, limit=1)


class ReplayTests(unittest.TestCase):
    def test_join_by_bytes_then_times(self):
        old = [dict(track_id='old', content_sha256='x', duration_ms=15, source_provider='incompetech')]
        clips = [dict(track_id='old', start_ms=i, end_ms=i+10) for i in (0, 5)]
        index = SimpleNamespace(meta=dict(tracks=[dict(old[0], track_id='1')],
                                         segments=[dict(c, track_id='1') for c in reversed(clips)]))
        self.assertEqual(align(index, old, clips), ([0], [1, 0]))
        index.meta['segments'][0]['start_ms'] = 4
        with self.assertRaises(DiscoveryError):
            align(index, old, clips)
        index.meta['segments'].pop(0)
        with self.assertRaises(DiscoveryError):
            align(index, old, clips)

    def test_rank_score_and_clip_drift(self):
        clip = dict(start_ms=0, end_ms=10, score=0.7)
        row = dict(track_id='1', score=0.5, segments=[clip])
        expected = [('1', 0.5, (0, 10, 0.7))]
        self.assertEqual(compare([row], expected), 0)
        for changed in (dict(track_id='2'), dict(score=0.51), dict(segments=[dict(clip, end_ms=9)]),
                        dict(segments=[dict(clip, score=float('nan'))])):
            with self.assertRaises(DiscoveryError):
                compare([dict(row, **changed)], expected)
