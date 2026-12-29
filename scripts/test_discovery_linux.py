"""Linux probe transport and private staging guards; no credentials or model required."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'deploy/linux'))
import sonora


class LinuxProbeTest(unittest.TestCase):
    def test_real_http_propagates_bearer_range_and_denial(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                allowed = self.headers.get('Authorization') == 'Bearer fake'
                partial = self.headers.get('Range') == 'bytes=0-1'
                self.send_response((206 if partial else 200) if allowed else 401)
                self.end_headers()
                if allowed:
                    self.wfile.write(b'ab' if partial else b'abc')

        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
            thread.start()
            try:
                def local(host, port, timeout):
                    self.assertEqual((host, port), ('127.0.0.1', 5174))
                    return HTTPConnection(host, server.server_port, timeout=timeout)
                with patch.object(sonora, 'HTTPConnection', local):
                    self.assertEqual(sonora.http('/media')[0], 401)
                    self.assertEqual(sonora.http('/media', token='fake', Range='bytes=0-1')[:2], (206, b'ab'))
            finally:
                server.shutdown()
                thread.join()

    def test_static_bundle_refuses_link_to_files_outside_web_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'web'
            root.mkdir()
            (root/'exposed').symlink_to(Path(tmp))
            with self.assertRaises(sonora.DiscoveryError):
                sonora.files(root)

    def test_unsafe_release_names(self):
        for name in ('../outside', 'v1/child', '.', '', 'x'*64):
            with self.subTest(name=name), self.assertRaises(sonora.DiscoveryError):
                sonora.release_dir(name)


if __name__ == '__main__':
    unittest.main()
