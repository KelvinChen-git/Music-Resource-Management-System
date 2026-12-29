"""State-machine tests; no model, network, server or real database."""
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch, call

from discovery_release import Pair, canonical, require, DiscoveryError


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        pair = self.pair = object.__new__(Pair)
        pair.pointer = Path(directory.name) / 'current.json'
        self.old, self.new = {'version': 'old'}, {'version': 'new'}
        pair.state = {'schema': 'b-pair-v1', 'jar_sha256': '0'*64,
                      'active': self.old, 'previous': None}
        pair.pointer.write_bytes(canonical(pair.state))
        pair.encoder = pair.sql = pair.token = pair.index = None
        pair.stack, pair.jar = ExitStack(), '0'*64
        pair.resolve, pair.start = Mock(), Mock()
        p = patch('discovery_release.preflight')
        self.preflight = p.start()
        self.addCleanup(p.stop)

    def test_failed_candidate_cannot_replace_healthy_pointer(self):
        pair = self.pair
        before = pair.pointer.read_bytes()
        pair.start.side_effect = [RuntimeError('candidate failed'), None]
        pair.activate(self.new)
        self.assertEqual(pair.start.call_args_list, [call(self.new), call(self.old)])
        self.assertEqual(before, pair.pointer.read_bytes())

    def test_bad_cache_does_not_stop_running_pair(self):
        pair = self.pair
        pair.java = Mock()
        pair.java.poll.return_value = None
        stopped = Mock()
        pair.stack.callback(stopped)
        self.preflight.side_effect = DiscoveryError(503, 'cache', 'wrong assets')
        pair.activate(self.new)
        stopped.assert_not_called()
        pair.start.assert_not_called()
        self.assertEqual(json.loads(pair.pointer.read_bytes())['active'], self.old)

    def test_failed_rollback_never_commits_and_restart_can_retry(self):
        pair = self.pair
        pair.activate(self.new)
        before = pair.pointer.read_bytes()
        def fail(*args):
            require(False, 'unhealthy')
        with patch('discovery_release.health', side_effect=fail), self.assertRaises(DiscoveryError):
            pair.check_or_revert()
        self.assertEqual(before, pair.pointer.read_bytes())
        pair.start.side_effect = [OSError('missing index'), None]
        with patch('discovery_release.health'):
            pair.resume()
        state = json.loads(pair.pointer.read_bytes())
        self.assertEqual((state['active'], state['previous'], state['failed']), (self.old, None, self.new))
        with patch('discovery_release.health', side_effect=fail), self.assertRaises(DiscoveryError):
            pair.check_or_revert()
        self.assertEqual(json.loads(pair.pointer.read_bytes()), state)

    def test_explicit_reverse_switch_preserves_forward_version(self):
        pair = self.pair
        pair.activate(self.new)
        pair.activate(pair.state['previous'])
        state = json.loads(pair.pointer.read_bytes())
        self.assertEqual((state['active'], state['previous']), (self.old, self.new))


if __name__ == '__main__':
    unittest.main()
