"""Synthetic tests for the MUS-081-A policy, controls, coverage and replay."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from verify_dev20_alignment import candidates, measure, noisy
from discovery_index import DiscoveryError
from report_dev20_alignment import MANIFEST, START, decision, group, summarize


def row(rank=1, offset=5000, estimates=None, excluded=None):
    accepted = estimates is not None and rank is not None and estimates[rank - 1] is not None
    return dict(case='mp3', number=1, rank=rank, clap_ms=offset,
                estimates_ms=estimates or [None]*5, excluded_ms=excluded or [None]*5,
                source_score=(.9 if accepted else .5) if rank else None, source_margin=.2 if rank else None,
                first_ns=100, five_ns=200)


class Dev20AlignmentTests(unittest.TestCase):
    def test_decision_keeps_zero_and_abstains_on_competition(self):
        self.assertEqual(decision([None, 0], 5000), (2, 0, 'accepted'))
        self.assertEqual(decision([0, None, 1000], 5000), (1, 5000, 'ambiguous'))
        self.assertEqual(decision([None], 5000), (1, 5000, 'none'))

    def test_source_absent_fallback_and_negative_competition(self):
        rows = [row(None, excluded=[None, 0, None, None, None]),
                row(5, estimates=[None]*4+[5010], excluded=[0, 250, None, None, None]),
                row(1, estimates=[None, 5000, None, None, None]), row(1, 0)]
        stats = group(rows)
        self.assertEqual((stats['n'], stats['covered'], stats['recovered'], stats['lost']), (4, 3, 1, 1))
        self.assertEqual((stats['negative_any'], stats['negative_unique'], stats['negative_first']), (2, 1, 1))
        self.assertEqual(stats['five'], dict(top1=2, joint=1, tight=1, exact=0, accepted=2, wrong_accept=1))
        self.assertEqual(stats['none'], 2)

    def test_tolerance_and_ambiguous_return_to_raw_offset(self):
        rows = [row(estimates=[x, None, None, None, None]) for x in (5050, 5060, 2500, 2490)]
        rows.append(row(1, 0, [5000, 0, None, None, None]))
        stats = group(rows)
        self.assertEqual(stats['first']['joint'], 4)
        self.assertEqual(stats['five']['joint'], 3)
        self.assertEqual(stats['five']['tight'], 1)
        self.assertEqual(stats['ambiguous'], 1)

    def test_ineligible_or_duplicate_candidate_cannot_be_scanned(self):
        allowed = [dict(track_id=str(i)) for i in range(5)]
        rows = [dict(**item, segments=[dict(start_ms=0)]) for item in allowed]
        index = SimpleNamespace(meta=dict(index_version='i', model_version='m'),
                                search=lambda body, encoder: dict(results=rows))
        self.assertEqual(candidates(index, [], allowed), (list('01234'), 0))
        for invalid in ('hidden', '1'):
            rows[0]['track_id'] = invalid
            with self.assertRaises(DiscoveryError):
                candidates(index, [], allowed)

    def test_exclusion_precedes_search_and_refills_fifth(self):
        allowed = [dict(track_id=str(i)) for i in range(6)]
        observed = []

        def search(body, encoder):
            shortlist = body['allowed_tracks'][:5]
            observed.append([item['track_id'] for item in shortlist])
            return dict(results=[dict(**item, segments=[dict(start_ms=0)]) for item in shortlist])

        index = SimpleNamespace(meta=dict(index_version='i', model_version='m'), search=search)
        match = SimpleNamespace(start_ms=100, score=.8, margin=.1)
        miss = SimpleNamespace(start_ms=None, score=.6, margin=.2)
        with patch('verify_dev20_alignment.encode_query', return_value=[]), patch(
                'verify_dev20_alignment.scan', side_effect=[
                    ([miss, match, miss, miss, miss], 10, 50), ([miss]*5, 12, 60)]):
            result = measure(b'', 0, '1', None, index, allowed, {})
        self.assertEqual(observed, [list('01234'), list('02345')])
        self.assertEqual(result['rank'], 2)
        self.assertEqual(result['source_score'], .8)
        self.assertEqual(result['excluded_ms'], [None]*5)

    def test_confidence_reasons_are_disjoint(self):
        rows = [dict(row(), source_score=s, source_margin=m)
                for s, m in [(.77, .08), (.78, .07), (.77, .07)]]
        result = group(rows)
        self.assertEqual([result[k] for k in ('low_score', 'low_margin', 'low_both')], [1, 1, 1])

    def test_noise_is_seeded_and_scaled(self):
        samples = np.full(4800, .01, dtype=np.float32)
        result = noisy(samples, 1)
        np.testing.assert_array_equal(result, noisy(samples, 1))
        self.assertFalse(np.array_equal(result, noisy(samples, 2)))
        ratio = np.linalg.norm(samples) / np.linalg.norm(result - samples)
        self.assertAlmostEqual(20 * np.log10(ratio), 20, places=4)

    def test_replay_requires_complete_pairs_and_prior_counts(self):
        rows = [dict(row(), case=c, number=i) for c in START for i in range(1, 21)]
        report = dict(rows=rows, manifest_sha256=MANIFEST, signature_bytes=1)
        with self.assertRaisesRegex(ValueError, '077'):
            summarize(report)
        for r in rows:
            if r['case'] == 'mp3':
                if r['number'] > 11:
                    r['clap_ms'] = 0
                if r['number'] > 15:
                    r['rank'] = 2
        self.assertEqual(summarize(report)['total']['n'], 200)
        for change in (dict(rank=True), dict(estimates_ms=[1]*5), dict(excluded_ms=[]),
                       dict(source_score=.78), dict(source_margin=float('nan')),
                       dict(first_ns=201), dict(number=2)):
            with self.assertRaises(ValueError):
                summarize(dict(report, rows=[dict(rows[0], **change)] + rows[1:]))
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            summarize(dict(report, rows=rows[:-1]))


if __name__ == '__main__':
    unittest.main()
