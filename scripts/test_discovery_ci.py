"""The synthetic CI job may remove only the project it created."""
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import ci_discovery as ci


class ComposeDatabaseTest(unittest.TestCase):
    def setUp(self):
        self.mysql = SimpleNamespace(mysql=Path('/usr/bin/mysql'))
        self.cfg = {'MUSIC_DB_PORT': '3308', 'MUSIC_DB_PASSWORD': 'example'}
        self.enterContext(patch.object(ci.baseline, 'free_port'))
        self.compose = self.enterContext(patch.object(ci.subprocess, 'run'))
        self.init = self.enterContext(patch.object(ci.dev, 'init_db'))
        self.query = Mock(return_value='1')
        self.enterContext(patch.object(ci.dev, 'database_query', return_value=self.query))

    def assert_cleaned(self):
        start, stop = self.compose.call_args_list
        up, down = start.args[0], stop.args[0]
        self.assertRegex(up[up.index('--project-name') + 1], r'^sonora-ci-[0-9a-f]{24}$')
        self.assertEqual(up[:up.index('up')], down[:down.index('down')])
        self.assertIn('--volumes', down)
        self.assertEqual(start.kwargs['env']['MUSIC_DB_PORT'], '3308')
        self.assertNotIn(self.cfg['MUSIC_DB_PASSWORD'], up)

    def test_login_before_initialization_and_cleanup_on_smoke_failure(self):
        self.query.side_effect = [subprocess.CalledProcessError(1, 'mysql'), '1']
        with patch.object(ci.time, 'sleep'), self.assertRaisesRegex(RuntimeError, 'smoke failed'):
            with ci.database(self.mysql, self.cfg, compose=True):
                self.assertEqual(self.query.call_count, 2)
                self.init.assert_called_once_with('b', self.mysql.mysql)
                raise RuntimeError('smoke failed')
        self.assert_cleaned()

    def test_start_failure_cleans_partial_project_without_touching_database(self):
        self.compose.side_effect = [subprocess.CalledProcessError(1, 'docker'), None]
        with self.assertRaises(subprocess.CalledProcessError):
            with ci.database(self.mysql, self.cfg, compose=True):
                self.fail('Unexpected ready state')
        self.query.assert_not_called()
        self.init.assert_not_called()
        self.assert_cleaned()


if __name__ == '__main__':
    unittest.main()
