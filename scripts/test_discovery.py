"""Synthetic index and real loopback worker checks. Never loads a semantic model."""
import copy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/audio-search"))

import numpy as np
from discovery_index import DiscoveryError, DiscoveryIndex, FixtureEncoder, strict_json
from discovery_cache import TextVectorCache
from discovery_server import Admission, make_server
from make_discovery_fixture import write_fixture


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / 'index'
        self.tracks = [{'track_id': str(i), 'duration_ms': 25000, 'content_bytes': 1000 + i,
                        'content_md5': ('%032x' % i), 'content_sha256': ('%064x' % i)} for i in (1, 2, 3)]
        self.meta = write_fixture(self.root, self.tracks)
        self.index = DiscoveryIndex(self.root / 'manifest.json')
        self.encoder = FixtureEncoder(self.index, enabled=True)

    def body(self, **overrides):
        return {'query_text': 'synthetic tone 440', 'retrieval_mode': 'segment', 'top_k': 3,
                'index_version': self.meta['index_version'], 'model_version': self.meta['model_version'],
                'allowed_tracks': [{k: row[k] for k in ('track_id', 'content_md5', 'content_bytes')}
                                   for row in self.tracks], **overrides}

    def rewrite(self, meta):
        (self.root / 'manifest.json').write_text(json.dumps(meta))

    def audio_body(self, **overrides):
        body = self.body()
        del body['query_text']
        ref = {k: v for k, v in self.tracks[0].items() if k != 'duration_ms'}
        return {**body, 'reference_track': ref, **overrides}

    def test_audio_uses_whole_vector_without_text_and_excludes_self_before_top_k(self):
        # Query 1 is the first basis vector. Candidate 3 has one strong clip but lower mean.
        self.set_scores('2', [(.6, 1)] * 5)
        self.set_scores('3', [(.1, 1), (.9, 1)] + [(.1, 1)] * 3)
        for mode, winner in [('whole_track', '2'), ('segment', '3')]:
            result = self.index.search(self.audio_body(top_k=1, retrieval_mode=mode), None)
            self.assertEqual([r['track_id'] for r in result['results']], [winner])
            self.assertEqual(result['timings_ms']['query_encoding'], 0)
        self.assertEqual(result['results'][0]['segments'][0]['start_ms'], 5000)

    def test_audio_reference_is_separate_from_filtered_candidates(self):
        allowed = self.body()['allowed_tracks']
        result = self.index.search(self.audio_body(allowed_tracks=allowed[1:]), None)
        self.assertEqual([r['track_id'] for r in result['results']], ['2', '3'])
        self.index.tracks['2']['content_sha256'] = self.index.tracks['1']['content_sha256']
        allowed[2]['content_bytes'] += 1
        self.assertEqual(self.index.search(self.audio_body(allowed_tracks=allowed), None)['results'], [])

    def test_audio_rejects_mixed_or_untrusted_queries(self):
        body = self.audio_body()
        for update in ({'query_text': 'text'}, {'reference_track': None}, {'reference_track': '1'},
                       {'reference_track': dict(body['reference_track'], path='/ignored')},
                       {'reference_track': dict(body['reference_track'], track_id='01')},
                       {'reference_track': dict(body['reference_track'], content_bytes=True)}):
            with self.assertRaises(DiscoveryError) as error:
                self.index.search({**body, **update}, None)
            self.assertEqual(error.exception.status, 400)

    def test_audio_missing_or_stale_reference_fails_even_with_no_results(self):
        body = self.audio_body(allowed_tracks=[])
        for update in ({'track_id': '999'}, {'content_md5': 'f'*32}, {'content_bytes': 23},
                       {'content_sha256': 'a'*64}):
            with self.assertRaises(DiscoveryError) as error:
                self.index.search({**body, 'reference_track': {**body['reference_track'], **update}}, None)
            self.assertEqual((error.exception.status, error.exception.kind), (409, 'reference_unavailable'))

    def test_private_http_audio_requires_auth_and_handles_version_mismatch(self):
        port = self.server()
        body = json.dumps(self.audio_body())
        self.assertEqual(self.request(port, body, secret='invalid')[0], 401)
        self.assertEqual(self.request(port, json.dumps(self.audio_body(index_version='old')))[0], 503)
        status, result = self.request(port, body)
        self.assertEqual(status, 200)
        self.assertEqual([r['track_id'] for r in result['results']], ['2', '3'])

    def test_temporary_vector_is_exclusive_finite_and_unit_length(self):
        body = self.body()
        del body['query_text']
        valid = [1.0] + [0.0]*511
        result = self.index.search(dict(body, reference_vector=valid), None)
        self.assertEqual(result['results'][0]['track_id'], '1')
        for invalid in ([0]*512, [float('nan')] + valid[1:], valid[1:], [True]+valid[1:], 'path'):
            with self.assertRaises(DiscoveryError):
                self.index.search(dict(body, reference_vector=invalid), None)
        with self.assertRaises(DiscoveryError):
            self.index.search(self.audio_body(reference_vector=valid), None)

    def test_encoding_route_refuses_anonymous_and_synthetic(self):
        port = self.server()
        for token, expected in (('invalid', 401), ('s'*64, 503)):
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
            try:
                conn.request('POST', '/internal/encode-audio', b'bytes',
                             {'Content-Type': 'application/octet-stream', 'Authorization': 'Bearer ' + token})
                self.assertEqual(conn.getresponse().status, expected)
            finally:
                conn.close()

    def test_exact_segment_results_and_nondoverlapping_times(self):
        result = self.index.search(self.body(), self.encoder)
        self.assertEqual([r['track_id'] for r in result['results']], ['1', '2', '3'])
        self.assertEqual(result['results'][0]['score'], 1.)
        self.assertEqual(result['engine_kind'], 'synthetic_fixture')
        for row in result['results']:
            self.assertEqual(len(row['segments']), 3)
            ordered = sorted(row['segments'], key=lambda s: s['start_ms'])
            self.assertEqual([(s['start_ms'], s['end_ms']) for s in ordered], [(0, 10000), (10000, 20000), (20000, 25000)])

    def test_whole_mode_and_numeric_id_tie_order(self):
        result = self.index.search(self.body(retrieval_mode='whole_track', query_text='synthetic tone 660'), self.encoder)
        self.assertEqual([r['track_id'] for r in result['results']], ['2', '1', '3'])

    def test_current_allowed_content_is_filtered_before_topk(self):
        allowed = self.body()['allowed_tracks']
        allowed[0]['content_md5'] = 'f' * 32
        result = self.index.search(self.body(allowed_tracks=allowed, top_k=1), self.encoder)
        self.assertEqual(result['results'][0]['track_id'], '2')
        self.assertNotIn('1', [r['track_id'] for r in result['results']])

    def near_encoder(self):
        def vector(sign):
            v = np.zeros((1, 512))
            v[0, :2] = [1, sign * 4e-6]
            return v / np.linalg.norm(v)
        return SimpleNamespace(encode=Mock(return_value=vector(1)),
                               fixed_encode=Mock(return_value=vector(-1)))

    def set_scores(self, tid, scores):
        self.index.segments = self.index.segments.copy()
        self.index.whole = self.index.whole.copy()
        # Unit rows with controlled score margins; only signs of coordinate 1 differ.
        for i, (score, sign) in zip(self.index.indices[tid], scores, strict=True):
            self.index.segments[i] = 0
            self.index.segments[i, :2] = [score, sign * np.sqrt(1-score**2)]
        mean = self.index.segments[self.index.indices[tid]].mean(axis=0)
        self.index.whole[self.index.positions[tid]] = mean / np.linalg.norm(mean)

    def test_near_top_k_cutoff_rechecks_cache_hits_and_filters(self):
        for tid, sign in [('1',1), ('2',-1)]:
            self.set_scores(tid, [(x,sign) for x in (.8,.6,.5,.4,.3)])
        enc = self.near_encoder()
        cache = TextVectorCache(enc, 2)
        allowed = self.body()['allowed_tracks'][:2]
        for mode in ('segment','whole_track'):
            request = self.body(allowed_tracks=allowed, top_k=1, retrieval_mode=mode)
            raw = self.index.search(request, SimpleNamespace(encode=enc.encode))
            self.assertEqual(raw['results'][0]['track_id'], '1')
            trace = {}
            out = self.index.search(request, cache, trace=trace)
            self.assertTrue(trace['fixed_recheck'])
            self.assertEqual(out['results'][0]['track_id'], '2')
        self.assertTrue(cache.last_hit)
        self.assertEqual(enc.fixed_encode.call_count, 2)
        # Track 2 was revoked; the same cached query now has a single decisive candidate.
        allowed.pop()
        self.assertEqual(self.index.search(request,cache)['results'][0]['track_id'], '1')
        self.assertEqual(enc.fixed_encode.call_count, 2)

    def test_close_overlapping_clips_recheck_before_exclusion(self):
        self.set_scores('1', [(.8,1),(.8,-1),(.6,1),(.5,1),(.3,1)])
        request = self.body(allowed_tracks=self.body()['allowed_tracks'][:1])
        enc = self.near_encoder()
        for mode in ('segment','whole_track'):
            request['retrieval_mode'] = mode
            first = self.index.search(request, enc)['results'][0]['segments'][0]
            self.assertEqual(first['start_ms'],5000)
        self.assertEqual(enc.fixed_encode.call_count,2)

    def test_recheck_error_never_returns_unverified_result(self):
        enc = self.near_encoder()
        enc.fixed_encode.side_effect = DiscoveryError(503,'unavailable','failed')
        with self.assertRaises(DiscoveryError):
            self.index.search(self.body(),enc)
        enc.fixed_encode.assert_called_once()

    def test_no_call_on_empty_and_only_one_recheck_for_exact_ties(self):
        enc = self.near_encoder()
        self.index.search(self.body(allowed_tracks=[]),enc)
        enc.encode.assert_not_called()
        enc.fixed_encode.assert_not_called()
        self.index.search(self.body(),enc)
        enc.encode.assert_called_once()
        enc.fixed_encode.assert_called_once()

    def test_empty_allowed_set_does_not_encode(self):
        result = self.index.search(self.body(allowed_tracks=[], query_text='not in fixture'), self.encoder)
        self.assertEqual(result['results'], [])
        self.assertEqual(result['timings_ms']['query_encoding'], 0)

    def test_version_mismatch_fails_closed(self):
        for key in ('index_version', 'model_version'):
            with self.assertRaises(DiscoveryError) as error:
                self.index.search(self.body(**{key: 'different'}), self.encoder)
            self.assertEqual((error.exception.status, error.exception.kind), (503, 'version_mismatch'))

    def test_invalid_inputs_and_modes_rejected(self):
        for change in ({'query_text': ''}, {'query_text': 'a' * 1001}, {'top_k': True}, {'top_k': 0},
                       {'top_k': 21}, {'retrieval_mode': 'hybrid'}, {'extra': True}):
            with self.subTest(change=change), self.assertRaises(DiscoveryError):
                self.index.search(self.body(**change), self.encoder)

    def test_duplicate_allowed_id_and_noncanonical_id_rejected(self):
        allowed = self.body()['allowed_tracks']
        with self.assertRaises(DiscoveryError): self.index.search(self.body(allowed_tracks=allowed + [allowed[0]]), self.encoder)
        allowed[0]['track_id'] = '01'
        with self.assertRaises(DiscoveryError): self.index.search(self.body(allowed_tracks=allowed), self.encoder)

    def test_fixture_needs_explicit_opt_in_and_has_no_unknown_query_fallback(self):
        with self.assertRaises(DiscoveryError): FixtureEncoder(self.index)
        with self.assertRaises(DiscoveryError) as error:
            self.index.search(self.body(query_text='calm piano'), self.encoder)
        self.assertEqual(error.exception.kind, 'fixture_query_unavailable')

    def test_index_time_duplicate_and_feature_pin_refused(self):
        for change in ('time', 'duplicate', 'pin'):
            meta = copy.deepcopy(self.meta)
            if change == 'time': meta['segments'][0]['end_ms'] = 25001
            if change == 'duplicate': meta['segments'][1] = copy.deepcopy(meta['segments'][0])
            if change == 'pin': meta['feature_sha256'] = '0' * 64
            self.rewrite(meta)
            with self.subTest(change=change), self.assertRaises(DiscoveryError): DiscoveryIndex(self.root / 'manifest.json')

    def test_nonfinite_and_wrong_whole_recipe_refused(self):
        for corrupt in ('nan', 'wrong_whole'):
            with np.load(self.root / 'features.npz', allow_pickle=False) as f:
                segments, whole = f['segments'].copy(), f['whole'].copy()
            if corrupt == 'nan': segments[0, 0] = np.nan
            else: segments[:] = 0; segments[:, 0] = 1; whole[:] = 0; whole[:, 1] = 1
            np.savez(self.root / 'features.npz', segments=segments, whole=whole)
            meta = copy.deepcopy(self.meta)
            meta['feature_sha256'] = hashlib.sha256((self.root / 'features.npz').read_bytes()).hexdigest()
            self.rewrite(meta)
            with self.subTest(corrupt=corrupt), self.assertRaises(DiscoveryError): DiscoveryIndex(self.root / 'manifest.json')

    def test_index_symlinks_and_existing_output_refused(self):
        link = self.root.parent / 'linked.json'; link.symlink_to(self.root / 'manifest.json')
        with self.assertRaises(DiscoveryError): DiscoveryIndex(link)
        with self.assertRaises(FileExistsError): write_fixture(self.root, self.tracks)

    def test_duplicate_and_nonfinite_json_refused(self):
        for raw in ('{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}', '{'):
            with self.assertRaises(DiscoveryError): strict_json(raw)

    def server(self):
        server = make_server(self.index, self.encoder, 's' * 64, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        return server.server_port

    def request(self, port, raw=None, secret='s' * 64, **headers):
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
        try:
            raw = json.dumps(self.body()) if raw is None else raw
            connection.request('POST', '/internal/search', raw,
                               {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + secret, **headers})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_one_waiter_without_barging(self):
        gate = Admission(500)
        self.assertTrue(gate.acquire())
        waiting = threading.Event()
        acquire = gate.active.acquire

        def signal(**kwargs):
            if 'timeout' in kwargs:
                waiting.set()
            return acquire(**kwargs)

        gate.active.acquire = signal
        with ThreadPoolExecutor(1) as pool:
            trace, rejected = {}, {}
            pending = pool.submit(gate.acquire, trace)
            try:
                self.assertTrue(waiting.wait(2))
                self.assertFalse(gate.acquire(rejected))
                self.assertEqual(rejected['admission_outcome'], 'full')
                self.assertFalse(pending.done())
            finally:
                gate.release()
            self.assertTrue(pending.result(timeout=2))
            self.assertEqual(trace['admission_outcome'], 'waited')
            gate.release()

    def test_timeout_releases_waiting_place_but_not_active_permit(self):
        for bad in (-1, 501, True, 1.5):
            with self.assertRaises(DiscoveryError):
                Admission(bad)
        gate = Admission(10)
        self.assertTrue(gate.acquire())
        trace = {}
        self.assertFalse(gate.acquire(trace))
        self.assertEqual(trace['admission_outcome'], 'timeout')
        self.assertFalse(gate.active.acquire(blocking=False))
        gate.release()
        self.assertTrue(gate.acquire())
        gate.release()

    def test_tracing_distinguishes_busy_without_leaking_inputs(self):
        port = self.server()
        entered, release = threading.Event(), threading.Event()
        encode = self.encoder.encode

        def hold(text):
            entered.set()
            self.assertTrue(release.wait(4))
            return encode(text)

        self.encoder.encode = hold
        headers = {'X-Discovery-Trace': '00000000-0000-4000-8000-000000000001'}
        with self.assertLogs('sonora.discovery', level='INFO') as log:
            with ThreadPoolExecutor(1) as pool:
                outstanding = pool.submit(self.request, port, **headers)
                try:
                    self.assertTrue(entered.wait(3))
                    status, body = self.request(port, **{'X-Discovery-Trace': headers['X-Discovery-Trace'][:-1]+'2'})
                    self.assertEqual((status, body['error_type']), (503, 'busy'))
                finally:
                    release.set()
                status, result = outstanding.result()
                self.assertEqual(status, 200)
                self.assertNotIn('admitted', result)
            self.assertEqual(self.request(port, **{'X-Discovery-Trace':'untrusted'})[0], 200)
        events = [json.loads(record.getMessage().split(' ',1)[1]) for record in log.records]
        self.assertEqual(len(events), 2)
        by_status = {e['status']: e for e in events}
        self.assertEqual(by_status[200]['admission_outcome'], 'immediate')
        self.assertEqual(by_status[503]['admission_outcome'], 'busy')
        self.assertNotIn('admission_outcome', result)
        self.assertFalse(by_status[503]['admitted'])
        self.assertTrue(by_status[200]['admitted'])
        self.assertEqual(by_status[200]['allowed'], 3)
        for key in ('scoring_ns', 'clips_ns', 'topk_ns'):
            self.assertGreaterEqual(by_status[200][key], 0)
        for value in ('untrusted', 'synthetic tone', 's'*64, 'content_md5'):
            self.assertNotIn(value, str(events))

    def test_actual_worker_http_requires_private_auth(self):
        port = self.server()
        status, body = self.request(port, secret='wrong')
        self.assertEqual(status, 401)
        self.assertEqual(body['error_type'], 'unauthorized')
        status, body = self.request(port)
        self.assertEqual(status, 200)
        self.assertEqual(body['results'][0]['track_id'], '1')

    def test_actual_worker_http_rejects_duplicate_and_oversized_body(self):
        port = self.server()
        self.assertEqual(self.request(port, raw='{"x":1,"x":2}')[0], 400)
        self.assertEqual(self.request(port, raw='{}', **{'Content-Length': str(2 * 1024 * 1024 + 1)})[0], 413)


if __name__ == '__main__':
    unittest.main()
