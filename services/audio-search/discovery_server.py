#!/usr/bin/env python3
"""Loopback-only authenticated worker. Browser authorization stays in Java."""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import logging
import re
import time

from discovery_cache import TextVectorCache
from discovery_audio import MAX_QUERY_BYTES, encode_query
from discovery_index import DiscoveryError, DiscoveryIndex, FixtureEncoder, ClapTextEncoder, require, strict_json


TRACE_ID = re.compile(r'[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}')


class Admission:
    """One active request and, only when enabled, one bounded waiter."""

    def __init__(self, wait_ms):
        require(type(wait_ms) is int and 0 <= wait_ms <= 500, 'Invalid admission wait')
        self.wait = wait_ms / 1000
        self.active = threading.BoundedSemaphore(1)
        self.turn = threading.Lock()

    def acquire(self, trace=None):
        def finish(outcome):
            if trace is not None:
                trace['admission_outcome'] = outcome
            return outcome in ('immediate', 'waited')

        if not self.wait:
            return finish('immediate' if self.active.acquire(blocking=False) else 'busy')
        # Hold the turn through both attempts. Only the first contender may wait.
        if not self.turn.acquire(blocking=False):
            return finish('full')
        try:
            if self.active.acquire(blocking=False):
                return finish('immediate')
            return finish('waited' if self.active.acquire(timeout=self.wait) else 'timeout')
        finally:
            self.turn.release()

    def release(self):
        self.active.release()


def make_server(index, encoder, secret, port=8091, *, text_cache_size=0, admission_wait_ms=0):
    audio_encoder = encoder  # Never put private audio or its vector into the text cache.
    require(isinstance(secret, str) and len(secret) >= 32, 'Worker secret must contain at least32 characters', 503)
    require(type(text_cache_size) is int and 0 <= text_cache_size <= 1024, 'Invalid text cache size')
    if text_cache_size:
        require(index.meta['engine_kind'] == 'clap_identity', 'Caching requires real CLAP')
        encoder = TextVectorCache(encoder, text_cache_size)
    gate = Admission(admission_wait_ms)

    class Handler(BaseHTTPRequestHandler):
        trace = None

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, *args):
            pass  # Never log queries or authorization headers.

        def reply(self, status, body):
            raw = (json.dumps(body, allow_nan=False, separators=(',', ':')) + '\n').encode()
            if len(raw) > 65536:
                status, raw = 503, b'{"error_type":"response_too_large","message":"Worker response unavailable"}\n'
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Connection', 'close')
            try:
                self.end_headers()
                self.wfile.write(raw)
            except (ConnectionError, TimeoutError):
                # Java may already have returned 503. Never retry a partial HTTP response.
                self.close_connection = True
                status = 499  # trace only; no second write to a closed socket
            if self.trace is not None:
                self.trace['status'] = status
                logging.getLogger('sonora.discovery').info('discovery_worker %s', json.dumps(self.trace))

        def do_POST(self):
            if not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + secret):
                return self.reply(401, {'error_type': 'unauthorized', 'message': 'Worker authentication required'})
            audio = self.path == '/internal/encode-audio'
            if not audio and self.path != '/internal/search':
                return self.reply(404, {'error_type': 'not_found', 'message': 'Unknown worker route'})
            request_id = self.headers.get('X-Discovery-Trace', '')
            if TRACE_ID.fullmatch(request_id):
                self.trace = {'id': request_id}
            start = time.perf_counter_ns()
            admitted = gate.acquire(self.trace)
            if self.trace is not None:
                self.trace.update(admitted=admitted, admission_ns=time.perf_counter_ns()-start)
            if not admitted:
                return self.reply(503, {'error_type': 'busy', 'message': 'Encoder is busy'})
            try:
                content_type = 'application/octet-stream' if audio else 'application/json'
                require(self.headers.get_content_type() == content_type, 'Unexpected content type')
                require(self.headers.get('Transfer-Encoding') is None, 'Content-Length required')
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                except ValueError:
                    raise DiscoveryError(400, 'invalid_input', 'Content-Length required') from None
                limit = MAX_QUERY_BYTES if audio else 2 * 1024 * 1024
                require(0 < length <= limit, 'Request exceeds worker limit', 413, 'request_too_large')
                raw = self.rfile.read(length)
                require(len(raw) == length, 'Incomplete request')
                if audio:
                    require(index.meta['engine_kind'] == 'clap_identity',
                            'Real CLAP required', 503, 'worker_unavailable')
                    return self.reply(200, dict(index_version=index.meta['index_version'],
                                                model_version=index.meta['model_version'],
                                                vector=encode_query(raw, audio_encoder)))
                body = strict_json(raw)
                result = index.search(body, encoder, trace=self.trace)
                if self.trace is not None and self.trace['allowed']:
                    cached = text_cache_size and 'query_text' in body
                    self.trace['text_cache'] = ('hit' if encoder.last_hit else 'miss') if cached else 'off'
                self.reply(200, result)
            except DiscoveryError as error:
                self.reply(error.status, {'error_type': error.kind, 'message': error.message})
            except Exception:
                self.reply(503, {'error_type': 'worker_unavailable', 'message': 'Search worker unavailable'})
            finally:
                gate.release()

        def do_GET(self):
            self.reply(404, {'error_type': 'not_found', 'message': 'Unknown worker route'})

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--index', type=Path, required=True, help='Private manifest.json')
    parser.add_argument('--trim-text-padding', action='store_true',
                        help='Omit only verified trailing padding from CLAP inference')
    parser.add_argument('--text-cache-size', type=int, default=0,
                        help='Optional per-worker LRU of validated embeddings (0=off, max 1024, TTL 300s)')
    parser.add_argument('--admission-wait-ms', type=int, default=0,
                        help='One optional waiting request (0=fail fast, max 500 ms)')
    parser.add_argument('--port', type=int, default=8091)
    parser.add_argument('--allow-synthetic', action='store_true')
    parser.add_argument('--checkpoint', type=Path)
    parser.add_argument('--offline-cache', type=Path)
    args = parser.parse_args()
    if not 0 <= args.admission_wait_ms <= 500:
        parser.error('admission wait must be 0..500 ms')
    if not 0 <= args.text_cache_size <= 1024:
        parser.error('Text cache size must be 0..1024')
    try:
        index = DiscoveryIndex(args.index)
        if index.meta['engine_kind'] == 'synthetic_fixture':
            require(not args.trim_text_padding, 'Trimming requires real CLAP')
            encoder = FixtureEncoder(index, enabled=args.allow_synthetic)
        else:
            require(not args.allow_synthetic and args.checkpoint and args.offline_cache,
                    'Explicit checkpoint and offline cache required', 503, 'model_unavailable')
            encoder = ClapTextEncoder(args.checkpoint, args.offline_cache,
                                      trim_padding=args.trim_text_padding)
            encoder.verify_index(index)
        server = make_server(index, encoder, os.environ.get('MUSIC_DISCOVERY_SECRET', ''), args.port,
                             text_cache_size=args.text_cache_size, admission_wait_ms=args.admission_wait_ms)
        print(json.dumps({'status': 'listening', 'host': '127.0.0.1', 'port': server.server_port,
                          'engine_kind': index.meta['engine_kind'], 'index_version': index.meta['index_version'],
                          'model_version': index.meta['model_version']}), flush=True)
        server.serve_forever()
    except Exception:
        print(json.dumps({'status': 'blocked', 'error_type': 'index_or_model_unavailable'}), flush=True)
        return 1
    return 0


if __name__ == '__main__':
    logging.basicConfig(level=logging.WARNING, format='%(message)s')
    logging.getLogger('sonora.discovery').setLevel(logging.INFO)
    raise SystemExit(main())
