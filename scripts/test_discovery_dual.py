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


class DualMetricsTests(unittest.TestCase):
    def test_abstentions_wrong_tracks_and_zero_offset(self):
        from report_discovery_dual import metrics

        def observation(top, start, window, pos, wave):
            return dict(top1=top, start=start, clap=window,
                        positive=dict(dual=dict(pos=pos, ms=2), wave=dict(pos=wave, ms=3)),
                        negative=dict(dual=dict(pos=None, ms=5), wave=dict(pos=wave, ms=3)))

        rows = [observation(True, 0, 15000, None, 0),
                observation(True, 5000, 5000, None, None),
                observation(False, 2000, 2000, None, 2000)]
        before = metrics(rows, 'dual')
        self.assertEqual((before['joint'], before['n'], before['p95_ms']), (1, 3, 2))
        after = metrics(rows, 'combined')
        self.assertEqual((after['joint'], after['n'], after['p95_ms']), (2, 3, 5))
        self.assertEqual((after['wrong'], after['false']), (1, 2))

    def test_new_interval_group_is_disjoint(self):
        from report_discovery_dual import plan

        cfg = plan()
        prior = cfg['regression'] + cfg['unseen']
        for start in cfg['nonoverlap_ms']:
            self.assertTrue(all(abs(start - old) >= cfg['duration_ms'] for old in prior))
            prior.append(start)
        self.assertEqual({x % 10 for x in cfg['phase_sweep_ms']}, set(range(10)))
