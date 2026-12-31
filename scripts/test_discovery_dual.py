"""Synthetic dual-phase boundary and ambiguity checks."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'services/audio-search'))
from discovery_alignment import dual_query, locate_dual, signature
from discovery_index import DiscoveryError, SAMPLE_RATE


class DualTests(unittest.TestCase):
    def setUp(self):
        self.pcm = np.random.default_rng(80).normal(0, .1, SAMPLE_RATE).astype(np.float32)
        self.query = dual_query(self.pcm)

    def estimate(self, ref):
        return locate_dual(signature(ref), len(ref), self.query)

    def test_odd_and_even_last_complete_overlap(self):
        for ms in (0, 5, 20, 995):
            ref = np.pad(self.pcm, (ms * 48, 0))
            self.assertEqual(self.estimate(ref).start_ms, ms)

    def test_ambiguous_across_phases(self):
        ref = np.concatenate([self.pcm, np.zeros(240), self.pcm])
        result = self.estimate(ref)
        self.assertIsNone(result.start_ms)
        self.assertGreater(result.score, .95)
        self.assertLess(result.margin, .08)

    def test_shorter_than_query_and_mismatched_metadata(self):
        ref = signature(self.pcm)
        self.assertIsNone(locate_dual(ref, len(self.pcm), dual_query(np.pad(self.pcm, (0, 1)))).start_ms)
        with self.assertRaises(DiscoveryError):
            locate_dual(ref, 2*SAMPLE_RATE, self.query)

    def test_unrelated_and_silent(self):
        for ref in (self.pcm[::-1], np.zeros(SAMPLE_RATE)):
            self.assertIsNone(self.estimate(ref).start_ms)
