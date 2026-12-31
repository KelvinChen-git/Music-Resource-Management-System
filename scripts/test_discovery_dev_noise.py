"""Synthetic-only tests. No private assets, CLAP checkpoint or network required."""
import unittest

import numpy as np

from dev_noise_alignment import RATE, downsample, fallback, match
from report_dev_noise import negative, paired, p95, validate_pair, summarize, MANIFEST
from verify_dev_noise import select, shortlist
from discovery_index import DiscoveryError


class WaveformTests(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(82)
        self.x = self.rng.normal(0, .05, RATE*4).astype(np.float32)

    def test_gain_offset_noise_and_boundaries(self):
        for start in (0, 2346, len(self.x)-RATE):
            q = self.x[start:start+RATE]*.4 + .01 + self.rng.normal(0, .005, RATE)
            self.assertEqual(match(self.x, q), start//2)

    def test_rejects_silence_near_silence_and_short_reference(self):
        for x in [np.zeros(RATE), np.ones(RATE), self.x[:RATE] * 1e-6]:
            self.assertIsNone(match(x, x))
            self.assertIsNone(match(x, self.x[:RATE]))
        self.assertIsNone(match(self.x[:RATE], self.x))
        self.assertIsNone(match(self.x, self.x[:RATE-1]))

    def test_rejects_repetition_and_unrelated_query(self):
        self.assertIsNone(match(np.tile(self.x, 2), self.x[:RATE]))
        self.assertIsNone(match(self.x, self.rng.normal(size=RATE)))

    def test_anti_alias_and_validation(self):
        pcm = self.rng.normal(size=48000*4).astype(np.float32)
        self.assertEqual(len(downsample(pcm)), RATE*4)
        pos = 48*1073
        self.assertEqual(match(downsample(pcm), downsample(pcm[pos:pos+48000])), 1073)
        for x in [pcm[:480], pcm[:, None], np.full(48000, np.nan), np.ones(48000, dtype=int)]:
            with self.assertRaises(ValueError):
                downsample(x)
        with self.assertRaises(ValueError):
            match(self.x, np.full(RATE, np.inf))

    def test_no_override_or_duplicate_scan(self):
        for existing in [[0, None, None, None, None], [20, 0, None, None, None]]:
            self.assertIsNone(fallback(existing, range(5), {}, None))
        with self.assertRaises(ValueError):
            fallback([None]*5, [0]*5, {}, None)


class NoiseReplayTests(unittest.TestCase):
    def test_select_once_per_component(self):
        rows = [dict(official_split='train', creator_component=str(i//2),
                     audio_license=dict(family='by')) for i in range(60)]
        self.assertEqual(select(rows), rows[::2])
        with self.assertRaises(ValueError):
            select(rows[:-2])
        rows[0]['official_split'] = 'test'
        with self.assertRaises(DiscoveryError):
            select(rows)

    def test_filter_before_truncation_and_ties(self):
        scores = {i: (.9, i*5000) for i in range(6)}
        self.assertEqual(shortlist(scores, reversed(range(6))), ([0, 1, 2, 3, 4], 0))
        self.assertEqual(shortlist(scores, range(1, 6)), ([1, 2, 3, 4, 5], 5000))

    def test_missing_rank_ambiguous_negative_and_losses(self):
        def row(rank, offsets):
            return dict(rank=rank, clap_ms=15000, spectral=[None]*5, waveform=offsets,
                        excluded=[None]*5, excluded_waveform=[0, 0, None, None, None])
        rows = [row(None, [17373]+[None]*4), row(5, [None]*4+[17373]),
                row(1, [None, 17373, None, None, None]), row(1, [0]+[None]*4)]
        stats = paired(rows)
        self.assertEqual((stats['n'], stats['covered'], stats['gained'], stats['lost']), (4, 3, 1, 2))
        self.assertEqual(stats['combined']['wrong_track'], 2)
        self.assertEqual(stats['combined']['wrong_time'], 1)
        self.assertEqual(stats['lost_top1'], 1)
        self.assertEqual(stats['excluded']['ambiguous'], 4)
        self.assertEqual(stats['excluded']['new'], 0)
        self.assertEqual(negative(rows, 'spectral', 'waveform')['new'], 4)

    def test_expansion_depends_on_both_groups_and_independent_negatives(self):
        rows = []
        for number in range(1, 51):
            for snr in (None, 20, 10, 0):
                row = dict(number=number, snr=snr, clap_ms=0, rank=None, spectral=[None]*5,
                           waveform=[None]*5, baseline_ns=1, total_ns=2)
                if number <= 40:
                    row.update(rank=2, excluded=[None]*5, excluded_waveform=[None]*5)
                    row['waveform'][1] = 17373
                rows.append(row)
        report = dict(schema='mus082-v1', manifest=MANIFEST, replayed=40,
                      model='clap-A-fae3e9c0-identity-fulltext256-v1',
                      catalog='a6ecd80357a30bb33e72526276532e3e9be9671176542316a66f5a718124e0d3',
                      dataset='a4c5e0a3da9e6b01ed6d7154abb4843c763d22d34905db88813f415e712fbebe',
                      windows=1500, spectral_bytes=100, waveform_bytes=200, rows=rows)
        self.assertTrue(summarize(report)['expand'])
        rows[-1]['waveform'][0] = 0
        self.assertFalse(summarize(report)['expand'])
        rows[-1]['waveform'][0] = None
        for row in rows[80:160]:
            row['waveform'][1] = None
        self.assertFalse(summarize(report)['expand'])
        for changed in (rows[1:], rows + rows[:1], rows[:-1]+[dict(rows[-1], rank=1)]):
            with self.assertRaises(ValueError):
                summarize(dict(report, rows=changed))

    def test_cannot_skip_or_overwrite_and_p95_is_nearest_rank(self):
        validate_pair([None]*5, [1, None, None, None, None])
        for x, y in [([None]*5, None), ([0]*5, [None]*5), ([None]*5, [None]*4), ([1]*5, None)]:
            with self.assertRaises(ValueError):
                validate_pair(x, y)
        self.assertEqual(p95([i*1000000 for i in range(1, 21)]), 19)


if __name__ == '__main__':
    unittest.main()
