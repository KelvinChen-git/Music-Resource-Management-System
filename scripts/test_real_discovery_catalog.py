"""No network, real DB, credentials or model required."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import prepare_real_discovery_catalog as binding
from discovery_index import DiscoveryError


class BindingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / 'uploads').mkdir()
        self.file = self.root / 'uploads/a.mp3'
        self.file.write_bytes(b'abc')
        self.item = dict(content_md5=hashlib.md5(b'abc').hexdigest(), content_bytes=3,
                         content_sha256=hashlib.sha256(b'abc').hexdigest(), title='A', artist='B')
        self.row = dict(owner='3', user='3', file_id='7', music_id='9007199254740993',
                        path='a.mp3', size=3, bytes=3, status=1, deleted=0, removed=0, copies=1,
                        approval='approved', title='A', artist='B', md5=self.item['content_md5'])
        for mock in (patch.object(binding, 'BASE', self.root),
                     patch.object(binding, 'private_path', side_effect=lambda p, *a, **k: p)):
            mock.start()
            self.addCleanup(mock.stop)

    def lookup(self, previous=None, **changes):
        return binding.lookup(lambda _: json.dumps(self.row | changes), self.item, '3', previous or {})

    def test_ids_are_distinct_decimal_strings(self):
        row = self.lookup()
        self.assertEqual((row['file_id'], row['music_id']), ('7', '9007199254740993'))

    def test_ambiguous_or_disappeared_mapping(self):
        for value in ['', (json.dumps(self.row) + '\n') * 2]:
            with self.assertRaises(DiscoveryError):
                binding.lookup(lambda _: value, self.item, '3', {'file_id': '7'})

    def test_withdrawal_is_not_a_retryable_import(self):
        with self.assertRaises(DiscoveryError):
            self.lookup({'approved': True}, approval='pending')
        for field, value in [('owner', '4'), ('user', '4'), ('deleted', 1), ('removed', 1),
                             ('status', 0), ('copies', 2), ('approval', 'rejected'), ('bytes', 2)]:
            with self.subTest(field=field), self.assertRaises(DiscoveryError):
                self.lookup(**{field: value})

    def test_changed_identity_or_content(self):
        for key in ['file_id', 'music_id']:
            with self.assertRaises(DiscoveryError):
                self.lookup({key: '11'})
        self.file.write_bytes(b'acb')
        with self.assertRaises(DiscoveryError):
            self.lookup()

    def test_path_escape_and_links(self):
        outside = self.root / 'outside.mp3'
        outside.write_bytes(b'abc')
        (self.file.parent / 'link.mp3').symlink_to(outside)
        for path in ['../outside.mp3', str(self.file), 'link.mp3']:
            with self.assertRaises(DiscoveryError):
                self.lookup(path=path)


if __name__ == '__main__':
    unittest.main()
