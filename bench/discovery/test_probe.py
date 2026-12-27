import unittest

from probe import summarize
from stages import join
from discovery_index import DiscoveryError


class ProbeStats(unittest.TestCase):
    def setUp(self):
        self.samples = [
            dict(iteration=0, ok=True, status=200, ms=100, timeout=False,
                 stages=dict(query_encoding=60, retrieval=10, total=80)),
            dict(iteration=1, ok=False, status=503, ms=15, timeout=False),
            dict(iteration=2, ok=False, status=200, ms=1500, timeout=False),
            dict(iteration=3, ok=False, status=0, ms=10000, timeout=True)]
        self.metrics = dict(http_reqs=dict(count=4), iterations=dict(count=4),
                            checks=dict(passes=1, fails=3), dropped_iterations=dict(count=2))

    def test_errors_and_drops_never_inflate_success_throughput(self):
        m = summarize(self.samples, self.metrics)
        self.assertEqual((m['p95_ms'],m['failed_p95_ms']), (100,10000))
        self.assertEqual((m['http_503'],m['timeouts'],m['dropped_iterations']), (1,1,2))
        self.assertEqual((m['ok_rps'],m['error_rate']), (1/60,0.75))

    def test_missing_or_replayed_iteration_invalidates_run(self):
        with self.assertRaises(DiscoveryError):
            summarize(self.samples[:-1], self.metrics)
        self.samples[1]['iteration'] = 0
        with self.assertRaises(DiscoveryError):
            summarize(self.samples, self.metrics)

    def test_no_success_has_no_latency_quantile(self):
        self.metrics['checks'] = dict(passes=0, fails=4)
        self.samples[0]['ok'] = False
        self.assertIsNone(summarize(self.samples, self.metrics)['p95_ms'])


    def test_busy_requires_correlated_denial(self):
        key = '00000000-0000-4000-8000-000000000001'
        fail = dict(id=key, ok=False, status=503)
        events = dict(search={}, rpc={key:dict(status=503)}, worker={key:dict(status=503, admitted=False)})
        self.assertEqual(join([fail], events, set())['busy_503'], 1)
        events['worker'][key]['admitted'] = True
        self.assertEqual(join([fail], events, set())['other_503'], 1)
        events['worker'].clear()
        result = join([fail], events, set())
        self.assertEqual((result['busy_503'], result['missing_rpc_or_worker']), (0, 1))
        with self.assertRaises(DiscoveryError):
            join([fail,fail], events, set())


if __name__ == '__main__':
    unittest.main()
