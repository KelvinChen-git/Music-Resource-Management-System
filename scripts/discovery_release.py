"""Paired Java/CLAP maintenance restart for the isolated B slot. Loopback only."""
import argparse
from contextlib import contextmanager, ExitStack
import http.client
import json
import os
from pathlib import Path
import secrets
import threading
import time

from restore_discovery_b import ASSETS, WORK, SLOT, JAR, Database, serving, baseline, dev
from discovery_real_smoke import QUERY, ROUTE, request, identities
from discovery_build import new_output, private_path
from discovery_index import (ClapTextEncoder, DiscoveryIndex, DiscoveryError, MODEL_VERSION,
                             file_hash, regular, require, strict_json)
from discovery_job import exclusive, atomic, canonical
from discovery_server import make_server


@contextmanager
def worker(index, encoder, key, port):
    with make_server(index, encoder, key, port, text_cache_size=8) as server:
        server.daemon_threads = False  # Drain request handlers before reusing the encoder.
        thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def describe(path):
    path = regular(private_path(path, 'b'))
    require(path.name == 'manifest.json', 'Only completed indexes')
    sha = file_hash(path)
    index = DiscoveryIndex(path)
    require(index.proof and file_hash(path) == sha, 'Unverified manifest')
    return {'manifest': str(path.relative_to(SLOT)), 'sha256': sha,
            'version': index.meta['index_version'], 'model': MODEL_VERSION}, index


def preflight(index, encoder):
    encoder.verify_assets()
    encoder.verify_index(index)
    key = secrets.token_hex(32)
    allowed = [{k: row[k] for k in ('track_id', 'content_bytes', 'content_md5')}
               for row in index.tracks.values()]
    with worker(index, encoder, key, 0) as port:
        for mode, rows in (('segment', allowed), ('whole_track', allowed), ('segment', [])):
            payload = canonical({'query_text': QUERY['query']['text'], 'allowed_tracks': rows,
                                 'retrieval_mode': mode, 'top_k': 10, 'model_version': MODEL_VERSION,
                                 'index_version': index.meta['index_version']})
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
            try:
                conn.request('POST', '/internal/search', payload,
                             {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
                response = conn.getresponse()
                data = strict_json(response.read())
                require(response.status == 200 and data['retrieval_mode'] == mode
                        and data['index_version'] == index.meta['index_version']
                        and len(data['results']) == min(10, len(rows)), 'Private candidate failed')
            finally:
                conn.close()


def visible(sql):
    return set(sql("""SELECT m.musicid FROM music_resources m JOIN file_upload f ON m.file_path=f.file_path
        WHERE m.approval_status='approved' AND m.is_deleted=0 AND f.deleted=0 AND f.status=1;""").splitlines())


def health(sql, token, index, count=2):
    expected = visible(sql)
    require(expected <= set(index.tracks), 'Index missing approved B recording')
    for n in range(count):
        mode = ('segment', 'whole_track')[n % 2]
        status, headers, raw = request(ROUTE, token, {**QUERY, 'retrieval_mode': mode})
        require(status == 200 and 'no-store' in headers['Cache-Control'], 'Search unavailable')
        reply = strict_json(raw)
        data = reply['data']
        require(reply['code'] == 200 and data['engine_kind'] == 'clap_identity'
                and data['model_version'] == MODEL_VERSION and data['retrieval_mode'] == mode
                and data['index_version'] == index.meta['index_version']
                and len(data['results']) == len(expected)
                and {row['track_id'] for row in data['results']} == expected,
                'Incorrect version or visibility')
        for row in data['results']:
            track = index.tracks[row['track_id']]
            require(all(row[k] == track[k] for k in ('content_sha256', 'content_bytes', 'content_md5'))
                    and row['segments'] and all(0 <= s['start_ms'] < s['end_ms'] <= track['duration_ms']
                                                for s in row['segments']), 'Incorrect content or interval')
    return expected


def preview(track):
    return (f"/discovery/tracks/{track['track_id']}/media?content_md5={track['content_md5']}"
            f"&content_sha256={track['content_sha256']}")


def permissions(token, index, expected):
    require(request(ROUTE, None, QUERY)[0] == 401, 'Anonymous search')
    for tid, track in index.tracks.items():
        path = preview(track)
        require(request(path)[0] == 401, 'Anonymous media')
        status, _, raw = request(path, token, headers={'Range': 'bytes=0-31'})
        require((status == 206 and len(raw) == 32) if tid in expected else status == 404,
                'Unexpected media access')


class Pair:
    """Own just this B pair; current.json is the last committed healthy selection."""
    def __init__(self, run, config, mysql, encoder):
        self.run, self.config, self.mysql, self.encoder = run, config, mysql, encoder
        self.sql = dev.database_query('b', mysql)
        self.pointer = WORK / 'current.json'
        self.stack = ExitStack()
        self.starts = 0
        self.jar = file_hash(regular(JAR))
        require(not self.pointer.is_symlink(), 'Unexpected pointer link')
        self.state = strict_json(regular(self.pointer).read_bytes()) if self.pointer.exists() else None
        if self.state:
            require(self.state['schema'] == 'b-pair-v1' and self.state['jar_sha256'] == self.jar,
                    'Java artifact changed; paired restart requires pinned jar')

    def resolve(self, record):
        actual, index = describe(SLOT / record['manifest'])
        require(actual == record and file_hash(regular(JAR)) == self.jar, 'Release modified')
        require(index.proof['catalog_sha256'] == file_hash(regular(WORK/'bound/catalog.json')),
                'Different resource bindings')
        self.encoder.verify_index(index)
        return index

    def start(self, record):
        index = self.resolve(record)
        self.starts += 1
        key = secrets.token_hex(32)
        env = {**os.environ, **self.config, 'MUSIC_DISCOVERY_ENABLED': 'true',
               'MUSIC_DISCOVERY_URL': 'http://127.0.0.1:8091', 'MUSIC_DISCOVERY_ALLOW_SYNTHETIC': 'false',
               'MUSIC_DISCOVERY_MODEL_VERSION': MODEL_VERSION, 'MUSIC_DISCOVERY_INDEX_VERSION': record['version'],
               'MUSIC_DISCOVERY_SECRET': key}
        env.pop('MUSIC_DB_ROOT_PASSWORD', None)
        self.worker = ExitStack()
        self.stack.enter_context(self.worker)
        self.worker.enter_context(worker(index, self.encoder, key, 8091))
        self.java = self.stack.enter_context(serving(
            [WORK/'jdk/bin/java', '-jar', JAR, '--spring.profiles.active=local', '--server.address=127.0.0.1'],
            8081, self.run / f'java-{self.starts}.log', env))
        self.token = identities(self.sql)['reader'][1]
        self.index = index
        permissions(self.token, index, health(self.sql, self.token, index))

    def activate_path(self, path):
        try:
            target, _ = describe(path)
        except (DiscoveryError, OSError, ValueError):
            if not self.state:
                raise
            if not hasattr(self, 'java') or self.java.poll() is not None:
                self.resume()
            print(json.dumps({'invalid_candidate': True, 'retained': self.state['active']['version']}), flush=True)
            return
        self.activate(target)

    def activate(self, target):
        old = self.state['active'] if self.state else None
        require(not old or old['version'] != target['version'], 'Expected distinct release versions')
        try:
            preflight(self.resolve(target), self.encoder)
        except Exception:
            if not old:
                raise
            if not hasattr(self, 'java') or self.java.poll() is not None:
                self.start(old)
            print(json.dumps({'preflight_failed': target['version'], 'retained': old['version']}), flush=True)
            return
        self.activation_start = time.monotonic()
        self.stack.close()
        try:
            self.start(target)
            state = {'schema': 'b-pair-v1', 'jar_sha256': self.jar, 'active': target, 'previous': old}
            atomic(self.pointer, canonical(state))
            self.state = state
        except Exception:
            self.stack.close()
            if not old:
                raise
            self.start(old)
            atomic(self.pointer, canonical(self.state))
            print(json.dumps({'activation_failed': target['version'], 'restored': old['version']}), flush=True)

    def resume(self):
        try:
            self.start(self.state['active'])
        except Exception:
            if not self.state['previous']:
                raise
            self.revert()

    def check_or_revert(self, *, refresh=False):
        # Roll back once on paired search failure; never bounce between two failing releases.
        try:
            if refresh:
                self.token = identities(self.sql)['reader'][1]
            health(self.sql, self.token, self.index)
            return False
        except (DiscoveryError, OSError, http.client.HTTPException):
            if not self.state['previous']:
                raise
        self.revert()
        return True

    def revert(self):
        failed, previous = self.state['active'], self.state['previous']
        self.stack.close()
        self.start(previous)
        health(self.sql, self.token, self.index, 5)
        state = dict(self.state, active=previous, previous=None, failed=failed)
        atomic(self.pointer, canonical(state))
        self.state = state


@contextmanager
def session(run_name):
    os.umask(0o077)
    require(run_name.isascii() and run_name.replace('-', '').isalnum() and len(run_name) <= 64)
    run = new_output(WORK / run_name, 'b')
    config = dev.read_env('b')
    baseline.validate('b', config)
    with exclusive(WORK):
        db = Database(WORK/'mysql/usr')
        os.environ['LD_LIBRARY_PATH'] = db.env['LD_LIBRARY_PATH']
        encoder = ClapTextEncoder(ASSETS/'model/music_audioset_epoch_15_esc_90.14.pt', ASSETS/'hf-cache')
        with db.start(run):
            pair = Pair(run, config, db.mysql, encoder)
            with pair.stack:
                yield pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--activate', type=Path)
    action.add_argument('--rollback', action='store_true')
    action.add_argument('--serve', action='store_true')
    args = parser.parse_args()
    with session(args.run) as pair:
        if args.activate:
            pair.activate_path(args.activate)
        elif args.rollback:
            require(pair.state and pair.state['previous'], 'No previous release')
            pair.activate(pair.state['previous'])
        else:
            require(pair.state, 'Activate an index first')
            pair.resume()
        print(json.dumps({'active': pair.state['active']['version']}), flush=True)
        while True:
            time.sleep(30)
            if pair.check_or_revert(refresh=True):
                print(json.dumps({'restored': pair.state['active']['version']}), flush=True)


if __name__ == '__main__':
    main()
