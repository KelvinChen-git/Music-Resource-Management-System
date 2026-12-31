"""Synthetic equivalence and ambiguity checks, no model or private media."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'services/audio-search'))
from discovery_alignment import DualQuery, dual_query, signature, locate_dual, HOP, _scores
from discovery_adaptive import locate_adaptive, _primary
from discovery_index import SAMPLE_RATE as RATE, DiscoveryError


class AdaptiveTest(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(83)
        self.audio = self.rng.normal(0, .1, 5*RATE).astype(np.float32)

    def compare(self, ref, pcm):
        features = signature(ref)
        query = dual_query(pcm)
        result = locate_adaptive(features, len(ref), query)
        self.assertEqual(result.start_ms, locate_dual(features, len(ref), query).start_ms)
        return result

    def test_phase_and_tail(self):
        for offset in (0, 240, 480, 713, 1283, 3001):
            for extra in (0, 239, 240, 479):
                size = RATE+extra
                ref = self.audio[:size+offset]
                result = self.compare(ref, ref[offset:])
                if offset % 240 == 0:
                    self.assertEqual(result.start_ms, offset//48)

    def test_competing_phase_must_veto(self):
        q = self.audio[:RATE]
        ref = np.concatenate([q, np.zeros(240), q])
        self.assertIsNone(self.compare(ref, q).start_ms)

    def test_dark_silence_and_repetition(self):
        self.assertIsNone(self.compare(self.audio, np.zeros(RATE)).start_ms)
        self.assertIsNone(self.compare(self.audio, self.audio[:RATE][::-1]).start_ms)
        repeat = np.tile(self.audio[:HOP], 200)
        self.assertIsNone(self.compare(repeat, repeat[:RATE]).start_ms)

    def test_fft_scores_match_direct(self):
        for size in (RATE, 10*RATE):
            pcm = self.rng.normal(0, .03, size+RATE).astype(np.float32)
            a, b = signature(pcm), signature(pcm[240:240+size])
            np.testing.assert_array_equal(_primary(a, b), _scores(a, b))

    def test_long_and_short_candidates(self):
        q = np.tile(self.audio, 3)
        self.assertEqual(self.compare(q, q[:-1]).mode, 'long')
        self.assertEqual(self.compare(self.audio, q).mode, 'short')

    def test_skipped_sparse_and_dense_scans(self):
        # Exactly one second: 93 primary rows, 92 shifted rows.
        p = np.zeros((93, 24), np.int8)
        p[:, 0] = 127
        query = DualQuery(RATE, p, p[1:])
        ref = np.zeros((493, 24), np.int8)
        for width, route in ((0, 'skip'), (93, 'sparse'), (493, 'full')):
            ref[:width, 0] = 127
            measured = locate_adaptive(ref, 5*RATE, query)
            self.assertEqual(measured.mode, route)
            self.assertEqual(measured.start_ms, locate_dual(ref, 5*RATE, query).start_ms)

    def test_second_phase_only_duplicate_vetoes_strong_first(self):
        # The second copy can only match the shifted signature, not the primary one.
        p = np.zeros((93, 24), np.int8)
        p[:, 0] = 127
        shifted = np.roll(p[1:], 1, axis=1)
        ref = np.zeros((493, 24), np.int8)
        ref[:93] = p
        ref[300:392] = shifted
        pair = DualQuery(RATE, p, shifted)
        self.assertIsNone(locate_adaptive(ref, 5*RATE, pair).start_ms)
        self.assertIsNone(locate_dual(ref, 5*RATE, pair).start_ms)

    def test_invalid_norm_denied(self):
        ref = signature(self.audio)
        ref[0] = 127
        with self.assertRaises(DiscoveryError):
            locate_adaptive(ref, len(self.audio), dual_query(self.audio[:RATE]))
