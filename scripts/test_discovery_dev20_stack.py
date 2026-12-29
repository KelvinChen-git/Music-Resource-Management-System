"""Offline checks for the isolated dev20 drill, without real credentials or media."""
from copy import deepcopy
import os
from pathlib import Path
import socket
import unittest
from unittest.mock import patch

from dev20_stack import HOST, environment, server
from discovery_index import DiscoveryError
from verify_dev20_stack import BASE, check_rows, run_drill


class DrillIsolationTests(unittest.TestCase):
    def test_no_ambient_credentials(self):
        with patch.dict(os.environ, MUSIC_DB_PASSWORD='other', MUSIC_JWT_SECRET='other',
                        MYSQL_PWD='other', VITE_PROXY_TARGET='other'):
            child = environment(MUSIC_DB_PASSWORD='test')
            self.assertEqual(child['MUSIC_DB_PASSWORD'], 'test')
            self.assertFalse({'MUSIC_JWT_SECRET', 'MYSQL_PWD', 'VITE_PROXY_TARGET'} & child.keys())

    def test_wrong_target_or_online_cache_refused_before_creation(self):
        with patch('verify_dev20_stack.new_output') as create, patch.dict(os.environ, HF_HUB_OFFLINE='0'):
            for path in (BASE.parent / 'run-elsewhere', BASE / 'tools', BASE / 'run-online'):
                with self.assertRaises(DiscoveryError):
                    run_drill(path, Path('unused'))
            create.assert_not_called()

    def test_busy_port_refused_before_launch(self):
        with socket.socket() as held, patch('dev20_stack.subprocess.Popen') as launch:
            held.bind((HOST, 0))
            held.listen()
            with self.assertRaises(OSError):
                with server(BASE, 'unreachable', [], held.getsockname()[1]):
                    self.fail('Existing service accepted')
            launch.assert_not_called()


class SearchChecks(unittest.TestCase):
    def setUp(self):
        self.rows, self.expected, self.windows = [], {}, set()
        for tid, score in [('1', .8), ('2', .6)]:
            attrs = dict(content_bytes=123, content_md5='a'*32, content_sha256=tid*64)
            source = dict(title='Title ' + tid, artist='Artist')
            self.expected[tid] = dict(**attrs, source=source)
            clips = [dict(segment_id=i, start_ms=start, end_ms=start+10)
                     for i, start in enumerate((0, 10))]
            self.windows.update((tid, i, start, start+10) for i, start in enumerate((0, 10)))
            self.rows.append(dict(**attrs, **source, track_id=tid, duration_ms=20,
                                  score=score, segments=clips))

    def test_adjacent_clips(self):
        check_rows(self.rows, self.expected, self.windows)

    def test_duplicate_missing_or_reordered(self):
        for rows in (self.rows[:1], self.rows[:1]*2, self.rows[::-1]):
            with self.assertRaises(DiscoveryError):
                check_rows(rows, self.expected, self.windows)

    def test_wrong_metadata_content_bounds_and_scores(self):
        for change in (dict(title='stale'), dict(content_sha256='c'*64), dict(score=float('nan')),
                       dict(duration_ms=15), dict(segments=[])):
            with self.assertRaises(DiscoveryError):
                check_rows([dict(self.rows[0], **change), self.rows[1]], self.expected, self.windows)

    def test_index_membership_and_overlap(self):
        rows = deepcopy(self.rows)
        rows[0]['segments'][1].update(start_ms=5, end_ms=15)
        with self.assertRaises(DiscoveryError):
            check_rows(rows, self.expected, self.windows)
        self.windows.add(('1', 1, 5, 15))
        with self.assertRaises(DiscoveryError):
            check_rows(rows, self.expected, self.windows)
