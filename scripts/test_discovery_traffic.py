"""No network, private data or model."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'deploy/linux'))
import sonora
import traffic


class TrafficTests(unittest.TestCase):
    def test_half_open_window_success_latency_and_busy(self):
        def event(offset, status=200, busy='false', us=1250):
            return (f'private prefix sonora_query_v1 at={1700000000000+offset} source=upload '
                    f'mode=segment status={status} busy={busy} us={us}')
        data = traffic.summarize([event(-1), event(0), event(1, 503, 'true', 999999),
                                  event(2, 503), event(2000)], 1700000002000, 2)
        row, = data['groups']
        self.assertEqual((data['requests'], row['statuses'], row['busy_503']), (3, {'200': 1, '503': 2}, 1))
        self.assertEqual((row['successful_rps'], row['p95_ms']), (.5, 1.25))
        self.assertNotIn('private', str(data))
        with self.assertRaises(ValueError):
            traffic.summarize([event(0, busy='true')], 1700000002000, 2)

    def test_only_transient_search_503_is_retried(self):
        for stage, status, failures, calls in [('search', 503, 1, 2), ('search', 503, 3, 3),
                                               ('media', 200, 1, 1), ('search', 401, 1, 1)]:
            def check(info, index, *, probe):
                probe.stage, probe.search_status = stage, status
                sonora.require(ready.call_count > failures)
            with self.subTest(stage=stage, status=status), patch.object(sonora, 'ready', side_effect=check) as ready, \
                    patch.object(sonora.time, 'sleep'):
                if calls > failures:
                    sonora.supervised_ready({}, None)
                else:
                    with self.assertRaises(sonora.DiscoveryError):
                        sonora.supervised_ready({}, None)
                self.assertEqual(ready.call_count, calls)
