import unittest
from mixed_probe import CASES, workload, schedule, compare, group, observations
from discovery_index import DiscoveryError


class MixedTests(unittest.TestCase):
    def test_boundary_iteration_optional_and_coverage(self):
        bank = workload()
        ids = set()
        for kind, _, seconds in CASES:
            plan = schedule(kind, seconds)
            ids.update(plan[:-1])
            unseen = [k for k in plan if k >= 8]
            self.assertEqual(len(unseen), len(set(unseen)))
            self.assertEqual(len(plan), seconds+1)
            self.assertTrue(all(0 <= k < len(bank) for k in plan))
        self.assertEqual(ids, set(range(200)))

    def test_gains_are_not_rank_comparisons(self):
        good = dict(i=0, q=1, ok=True, results='a')
        bad = dict(i=1, q=12, ok=False)
        self.assertEqual(compare([good,bad], [good, dict(bad,ok=True),good]),
                         dict(common_iterations=2, identical_success_pairs=1,gained=1,lost=0))
        for changed in (dict(good,results='b'), dict(good,q=2),bad):
            with self.assertRaises(DiscoveryError):
                compare([good], [changed])

    def test_rejected_hot_input_is_not_a_hit(self):
        event = {'worker':{'x':dict(status=503,admitted=False,admission_ns=5)}}
        sample = dict(i=0, id='x', ok=False, iteration=0, query=0, status=503, ms=3)
        stats = group(observations([sample],event,[0],1))
        self.assertEqual((stats['busy'], stats['valid'], stats['p95_ms']), (1,0,None))
        with self.assertRaises(DiscoveryError):
            observations([dict(sample,ok=True)],event,[0],1)
        with self.assertRaises(DiscoveryError):
            observations([sample,sample],event,[0,1],1)


if __name__ == '__main__':
    unittest.main()
