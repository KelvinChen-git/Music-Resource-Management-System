"""Exercise the Linux deployment gate against disposable bundles and a loopback test origin."""
import hashlib
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deploy/linux'))
import monitor
import sonora
import discovery_build
from discovery_index import MODEL_VERSION


class DeploymentCheckTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        slot = root / '.local/b'
        state = slot / 'linux'
        self.current = state / 'current.json'
        self.bundle = state / 'releases/r1'
        web = self.bundle / 'dist'
        web.mkdir(parents=True)
        (web / 'index.html').write_bytes(b'static')
        jar = self.bundle / 'music.jar'
        jar.write_bytes(b'jar')
        credentials = slot / 'mus069/actors/credentials.json'
        credentials.parent.mkdir(parents=True)
        credentials.write_text('{"reader":{"password":"private-example"}}')
        catalog = slot / 'mus071/bound/catalog.json'
        catalog.parent.mkdir(parents=True)
        catalog.write_text('[]')
        self.track = dict(track_id='123', content_bytes=100, content_md5='a'*32,
                          content_sha256='b'*64, duration_ms=2000)
        self.media = '/api' + sonora.preview(self.track)
        record = dict(manifest='index/manifest.json', version='test-index', model=MODEL_VERSION)
        index = SimpleNamespace(meta=dict(index_version=record['version'], model_version=MODEL_VERSION),
                                tracks={'123': self.track}, proof=dict(catalog_sha256=sonora.file_hash(catalog)))
        info = dict(schema='sonora-linux-v1', name='r1', build_sha='c'*40, index=record,
                    jar_sha256=sonora.file_hash(jar),
                    web_sha256=hashlib.sha256(sonora.canonical(sonora.files(web))).hexdigest())
        (self.bundle / 'release.json').write_bytes(sonora.canonical(info))
        self.current.write_bytes(sonora.canonical(dict(active=info, previous=None)))
        self.enterContext(patch.object(discovery_build, 'ROOT', root))
        self.enterContext(patch.multiple(sonora, SLOT=slot, WORK=slot/'mus071', STATE=state,
                                         CURRENT=self.current))
        self.enterContext(patch.object(sonora, 'describe', return_value=(record, index)))
        self.enterContext(patch.object(sonora.baseline, 'port_open', return_value=True))
        self.fault = None

    def reply(self, path, body=None, token=None, **headers):
        if path == '/live':
            return 204, b'', {}
        if path == '/music':
            return 200, b'static', {}
        if path == '/uploads/probe.mp3':
            return 404, b'', {}
        if path == '/api/auth/login':
            return 200, b'{"data":{"token":"private-token"}}', {}
        if not token:
            return 401, b'', {}
        if path == self.media:
            if self.fault == 'media':
                return 404, b'', {}
            return 206, b'x'*32, {'Cache-Control': 'private, no-store', 'Content-Range': 'bytes 0-31/100'}
        mode = body['retrieval_mode']
        if self.fault == 'timeout':
            raise TimeoutError('private-token')
        if self.fault == 'busy' and mode == 'whole_track':
            return 503, b'private response', {}
        if self.fault == 'replace':
            replacement = self.current.with_suffix('.new')
            replacement.write_bytes(self.current.read_bytes())
            replacement.replace(self.current)
        row = dict(self.track, preview_url=self.media, segments=[dict(start_ms=0, end_ms=1000)])
        result = dict(retrieval_mode=mode, engine_kind='clap_identity', model_version=MODEL_VERSION,
                      index_version='wrong' if self.fault == 'version' else 'test-index', results=[row])
        return 200, sonora.canonical({'data': result}), {'Cache-Control': 'private, no-store'}

    def check(self, name='r1', rounds=1, limit=None):
        with patch.object(sonora, 'http', side_effect=self.reply):
            report = monitor.check(name, rounds, limit)
        self.assertNotIn('private', json.dumps(report))
        return report

    def test_real_http_and_separate_samples(self):
        reply = self.reply

        class Origin(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length', 0)))
                token = self.headers.get('Authorization') == 'Bearer private-token'
                code, content, headers = reply(self.path, json.loads(raw) if raw else None, token)
                self.send_response(code)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(content)

            do_POST = do_GET

        with HTTPServer(('127.0.0.1', 0), Origin) as server:
            thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
            thread.start()
            try:
                def connect(host, port, timeout):
                    return HTTPConnection(host, server.server_port, timeout=timeout)
                with patch.object(sonora, 'HTTPConnection', connect):
                    report = monitor.check('r1', 3, None)
            finally:
                server.shutdown()
                thread.join()
        self.assertTrue(report['ok'], report)
        self.assertEqual(report['release']['name'], 'r1')
        self.assertEqual(set(report['search']), {'segment', 'whole_track'})
        for stats in report['search'].values():
            self.assertEqual(stats['validated'], 3)
            self.assertGreater(stats['p95_ms'], 0)
        for value in ('private', 'gentle piano', self.media, self.track['content_sha256']):
            self.assertNotIn(value, json.dumps(report))

    def test_healthy_fallback_is_not_the_requested_release(self):
        with patch.object(sonora, 'http') as http:
            report = monitor.check('r2', 1, None)
            http.assert_not_called()
        self.assertFalse(report['ok'])
        self.assertEqual(report['alerts'][0]['stage'], 'target')

    def test_corrupt_bundle_stops_before_login(self):
        (self.bundle / 'music.jar').write_bytes(b'changed')
        self.assertEqual(self.check()['alerts'][0]['stage'], 'bundle')

    def test_changed_pointer_even_if_same_contents(self):
        self.fault = 'replace'
        self.assertEqual(self.check()['alerts'][0]['stage'], 'pointer_changed')

    def test_missing_or_duplicate_pointer(self):
        self.current.unlink()
        self.assertEqual(self.check()['alerts'][0]['stage'], 'pointer')
        self.current.write_text('{"active": {}, "active": {}}')
        self.assertEqual(self.check()['alerts'][0]['stage'], 'pointer')

    def test_wrong_version_or_revoked_media_excluded_from_metrics(self):
        for self.fault, stage in [('version', 'results'), ('media', 'media')]:
            with self.subTest(stage=stage):
                report = self.check()
                self.assertFalse(report['ok'])
                self.assertEqual(report['alerts'][0]['stage'], stage)
                self.assertIsNone(report['search']['segment']['p95_ms'])

    def test_partial_failure_retains_prior_mode(self):
        self.fault = 'busy'
        report = self.check()
        self.assertEqual(report['search']['segment']['validated'], 1)
        self.assertEqual(report['search']['whole_track']['validated'], 0)
        self.assertEqual(report['alerts'], [dict(stage='search', mode='whole_track',
                                                 search_http=503, timeout=False)])

    def test_timeout_has_no_exception_text_or_stale_http_status(self):
        self.fault = 'timeout'
        report = self.check()
        self.assertEqual(report['alerts'], [dict(stage='search', mode='segment',
                                                 search_http=None, timeout=True)])

    def test_latency_threshold_and_nearest_rank(self):
        with patch.object(sonora.time, 'monotonic_ns',
                          side_effect=[0, 1000000, 0, 2000000, 0, 3000000, 0, 5000000]):
            report = self.check(rounds=2, limit=3)
        self.assertEqual(report['search']['segment']['p50_ms'], 1)
        self.assertEqual(report['search']['segment']['p95_ms'], 3)
        self.assertEqual(report['alerts'], [dict(stage='latency', mode='whole_track')])
        self.assertFalse(report['ok'])


if __name__ == '__main__':
    unittest.main()
