#!/usr/bin/env python3
"""Test-only deterministic barrier between Java (:8081) and the actual worker (:8091).

Start Java with MUSIC_DISCOVERY_URL=http://127.0.0.1:8092 for this run only.
The relay does not synthesize search results and never listens beyond loopback.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import threading

from discovery_real_smoke import QUERY, ROUTE, request, verified_state
from prepare_real_discovery_catalog import api, new_output, require, strict_json, write_json


def run(mysql, output, secret):
    require(len(secret) >= 32, 'Missing worker key')
    out = new_output(output, 'b')
    sql, actors, tracks = verified_state(mysql)
    admin, reader = actors['admin'][1], actors['reader'][1]
    tid, other = tracks
    ready, release = threading.Event(), threading.Event()
    report = {'status': 'failed', 'checks': []}
    action = None
    observed = []

    class Relay(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.connection.settimeout(10)
            if self.path != '/internal/search' or not hmac.compare_digest(
                    self.headers.get('Authorization', ''), 'Bearer ' + secret):
                self.send_error(403)
                return
            size = int(self.headers['Content-Length'])
            require(0 < size <= 2 * 1024 * 1024)
            payload = strict_json(self.rfile.read(size))
            if action in ('index_version', 'model_version'):
                payload[action] = 'intentional-mismatch'
            worker = http.client.HTTPConnection('127.0.0.1', 8091, timeout=7)
            try:
                worker.request('POST', self.path, json.dumps(payload).encode(),
                               {'Authorization': 'Bearer ' + secret, 'Content-Type':'application/json'})
                response = worker.getresponse()
                raw = response.read(65537)
                require(len(raw) <= 65536)
                data = strict_json(raw)
                observed.append((response.status, data.get('error_type')))
                if action == 'withdraw':
                    require(response.status == 200 and data['engine_kind'] == 'clap_identity'
                            and {x['track_id'] for x in data['results']} == set(tracks))
                    ready.set()
                    require(release.wait(5), 'Fault injection barrier timed out')
                self.send_response(response.status)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            finally:
                worker.close()

    def query():
        status, _, raw = request(ROUTE, reader, QUERY)
        return status, strict_json(raw)['data']

    def audit(decision):
        require(api(f'/music-resources/{tid}/{decision}', admin, {}) is True)

    server = HTTPServer(('127.0.0.1',8092), Relay)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        try:
            for action in ('index_version', 'model_version'):
                observed.clear()
                require(query()[0] == 503 and observed == [(503,'version_mismatch')], action)
                report['checks'].append(action + ' actual worker rejection propagated')
            action = 'withdraw'
            with ThreadPoolExecutor(1) as pool:
                future = pool.submit(query)
                require(ready.wait(9), 'Worker did not return both tracks')
                try:
                    audit('reject')
                    release.set()
                    status, data = future.result(timeout=10)
                    require(status == 200 and [r['track_id'] for r in data['results']] == [other])
                    report['checks'].append('admin revoked after real ranking, before Java second read')
                finally:
                    release.set()
                    if sql(f'SELECT approval_status FROM music_resources WHERE musicid={tid};') == 'rejected':
                        audit('approve')
            action = 'restored'
            require({r['track_id'] for r in query()[1]['results']} == set(tracks))
            report['checks'].append('actual approval restores both results')
            verified_state(mysql)
        finally:
            release.set()
            server.shutdown()
            server.server_close()
            thread.join()
        require(query()[0] == 503, 'Missing worker endpoint must not fall back')
        report['checks'].append('disconnected gateway returns 503')
        report['status'] = 'passed'
    finally:
        write_json(out / 'faults.json', report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    run(args.mysql, args.output, os.environ['MUSIC_DISCOVERY_SECRET'])
