"""Deterministic cache lifecycle and visibility checks, no model or network."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import numpy as np

from make_discovery_fixture import write_fixture
from discovery_cache import TextVectorCache
from discovery_index import DiscoveryError, DiscoveryIndex, FixtureEncoder
from discovery_server import make_server


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.encoder = Mock()
        self.encoder.encode.return_value = np.eye(1, 512, dtype=np.float32)
        self.now = 0
        self.cache = TextVectorCache(self.encoder, 2, clock=lambda: self.now)

    def test_absolute_expiry_and_defensive_copy(self):
        self.cache.encode('A')[0, 0] = 0
        self.now = 299
        self.assertEqual(self.cache.encode('A')[0, 0], 1)
        self.assertTrue(self.cache.last_hit)
        self.now = 300
        self.cache.encode('A')
        self.assertFalse(self.cache.last_hit)
        self.assertEqual(self.encoder.encode.call_count, 2)

    def test_lru_and_exact_input(self):
        for q in ['A', 'a', 'A', 'A!', 'A', 'a']:
            self.cache.encode(q)
        self.assertEqual([c.args[0] for c in self.encoder.encode.call_args_list], ['A','a','A!','a'])

    def test_new_worker_does_not_reuse_old_vectors(self):
        self.cache.encode('A')
        second = Mock()
        second.encode.return_value = np.eye(1,512,k=1)
        self.assertEqual(TextVectorCache(second, 1).encode('A')[0,1], 1)
        second.encode.assert_called_once_with('A')

    def test_error_and_invalid_vectors_not_cached(self):
        bad = DiscoveryError(400, 'query_tokens_exceeded', 'too long')
        self.encoder.encode.side_effect = [bad, np.zeros((1,512)), np.full((1,512), np.nan),
                                           np.ones((1,1)), np.eye(1,512)]
        for _ in range(4):
            with self.assertRaises(DiscoveryError):
                self.cache.encode('A')
        self.cache.encode('A')
        self.assertFalse(self.cache.last_hit)
        self.assertEqual(self.encoder.encode.call_count, 5)

    def test_reject_bad_capacity(self):
        for value in [-1,0,True,1.5,1025]:
            with self.assertRaises(DiscoveryError):
                TextVectorCache(self.encoder, value)

    def test_hit_still_filters_content_and_visibility_and_recomputes_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracks = [dict(track_id=str(i), duration_ms=25000, content_bytes=i+10,
                           content_md5=f'{i:032x}', content_sha256=f'{i:064x}') for i in (1,2,3)]
            folder = Path(tmp).resolve()/'fixture'
            meta = write_fixture(folder, tracks)
            index = DiscoveryIndex(folder/'manifest.json')
            encoder = FixtureEncoder(index, enabled=True)
            with self.assertRaises(DiscoveryError):
                make_server(index, encoder, 's'*64, 0, text_cache_size=1)
            # Direct unit coverage only; synthetic workers cannot opt in.
            wrapped = Mock(wraps=encoder)
            cache = TextVectorCache(wrapped, 1)
            allowed = [{k:t[k] for k in ('track_id','content_bytes','content_md5')} for t in tracks]
            query = dict(index_version=meta['index_version'], model_version=meta['model_version'],
                         allowed_tracks=allowed, query_text='synthetic tone 440', top_k=3, retrieval_mode='segment')
            self.assertEqual(len(index.search(query, cache)['results']), 3)
            query.update(allowed_tracks=[dict(allowed[0], content_bytes=99),allowed[1]],
                         retrieval_mode='whole_track', top_k=1)
            after = index.search(query, cache)['results']
            self.assertEqual([r['track_id'] for r in after], ['2'])
            self.assertEqual(after, index.search(query, encoder)['results'])
            self.assertTrue(cache.last_hit)
            self.assertEqual(index.search(dict(query, allowed_tracks=[]), cache)['results'], [])
            with self.assertRaises(DiscoveryError):
                index.search(dict(query, index_version='wrong'), cache)
            wrapped.encode.assert_called_once()


if __name__ == '__main__':
    unittest.main()
