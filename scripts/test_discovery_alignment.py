"""Synthetic signals only. No model, network, or actual music in CI."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'services/audio-search'))
from discovery_alignment import locate, signature
from discovery_index import DiscoveryError, SAMPLE_RATE as RATE


class AlignmentTests(unittest.TestCase):
    def setUp(self):
        self.pcm = np.random.default_rng(79).normal(0, .05, 5 * RATE).astype(np.float32)

    def test_gain_offset_and_complete_tail(self):
        reference = signature(self.pcm)
        for start in (0, 1233, 3000):
            offset = start * RATE // 1000
            query = signature(self.pcm[offset:offset+2*RATE] * .75)
            estimate = locate(reference, query)
            self.assertIsNotNone(estimate.start_ms)
            self.assertLessEqual(abs(estimate.start_ms - start), 5)

    def test_competing_repeat_abstains(self):
        query = signature(self.pcm[:RATE])
        result = locate(signature(np.tile(self.pcm, 2)), query)
        self.assertIsNone(result.start_ms)
        self.assertGreater(result.score, .95)
        self.assertAlmostEqual(result.margin, 0.)

    def test_silence_unrelated_and_short_reference(self):
        ref = signature(self.pcm[:2*RATE])
        for pcm in (np.zeros(RATE), self.pcm[2*RATE:3*RATE], self.pcm):
            self.assertIsNone(locate(ref, signature(pcm)).start_ms)

    def test_invalid_input(self):
        for pcm in (self.pcm[:RATE-1], np.full(RATE, np.nan), self.pcm[:, None]):
            with self.assertRaises(DiscoveryError):
                signature(pcm)
