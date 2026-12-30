"""Synthetic signals only. No model, network, or actual music in CI."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'services/audio-search'))
from discovery_alignment import locate, signature
from report_discovery_alignment import group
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


class PairedMetricTests(unittest.TestCase):
    def test_missed_track_and_refusal_remain_in_denominator(self):
        rows = [
            dict(top1=True, start_ms=2500, clap_ms=0, estimate_ms=None, negative_ms=None),
            dict(top1=True, start_ms=9000, clap_ms=0, estimate_ms=9000, negative_ms=0),
            dict(top1=False, start_ms=10000, clap_ms=10000, estimate_ms=10000, negative_ms=None),
        ]
        metrics = group(rows, 2500)
        self.assertEqual((metrics['n'], metrics['top1'], metrics['false_accepts']), (3, 2, 1))
        self.assertEqual((metrics['clap']['joint'], metrics['refined']['joint']), (1, 2))
        self.assertEqual(metrics['refined']['median_error_ms'], 1250)

    def test_zero_offset_is_valid_and_empty_hits_have_no_error(self):
        row = dict(top1=True, start_ms=0, clap_ms=15000, estimate_ms=0, negative_ms=None)
        self.assertEqual(group([row], 2500)['refined']['max_error_ms'], 0)
        self.assertIsNone(group([dict(row, top1=False)], 2500)['refined']['max_error_ms'])
