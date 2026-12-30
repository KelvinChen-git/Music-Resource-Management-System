"""Linux B deployment: stage an immutable build, verify the full private stack, supervise it."""
import argparse
from contextlib import ExitStack
from dataclasses import dataclass, field
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

from runtime import ROOT, stack
from restore_discovery_b import WORK, SLOT, Database, baseline
from discovery_release import describe, preview
from discovery_index import DiscoveryError, file_hash, regular, require, strict_json
from discovery_build import private_path
from discovery_job import atomic, canonical, exclusive

STATE = SLOT/'linux'
CURRENT = STATE/'current.json'


def release_dir(name):
    require(re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,62}', name or ''), 'Invalid release name')
    return private_path(STATE/'releases'/name, 'b')


def files(root):
    result = {}
    for path in sorted(root.rglob('*')):
        require(not path.is_symlink(), 'Unexpected link in bundle')
        if not path.is_dir():
            result[path.relative_to(root).as_posix()] = file_hash(regular(path))
    return result


def sha(root):
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=root, text=True).strip()
    require(not git('status', '--porcelain'), 'Use a clean source checkout')
    return git('rev-parse', 'HEAD')


def stage(name, build, manifest):
    before = sha(build)
    record, index = describe(manifest)
    require(index.proof['catalog_sha256'] == file_hash(WORK/'bound/catalog.json'), 'Unexpected binding')
    target = release_dir(name)
    target.mkdir(mode=0o700)
    source = build/'web/dist'
    static = files(source)
    require('index.html' in static and not source.is_symlink(), 'Missing web build')
    jar = regular(build/'music/target/music-0.0.1-SNAPSHOT.jar')
    jar_hash = file_hash(jar)
    shutil.copyfile(jar, target/'music.jar')
    shutil.copytree(source, target/'dist', symlinks=True)
    require(file_hash(target/'music.jar') == jar_hash and files(target/'dist') == static
            and before == sha(build), 'Build changed during staging')
    info = {'schema': 'sonora-linux-v1', 'name': name, 'build_sha': before, 'runtime_sha': sha(ROOT),
            'jar_sha256': jar_hash, 'web_sha256': hashlib.sha256(canonical(static)).hexdigest(),
            'inputs': {p: file_hash(build/p) for p in ('web/package-lock.json', 'music/pom.xml')},
            'index': record}
    atomic(target/'release.json', canonical(info))
    print(json.dumps(info))


def validate(info):
    directory = release_dir(info['name'])
    require(info['schema'] == 'sonora-linux-v1' and info['jar_sha256'] == file_hash(directory/'music.jar')
            and info['web_sha256'] == hashlib.sha256(canonical(files(directory/'dist'))).hexdigest(),
            'Bundle hash mismatch')
    path = SLOT/info['index']['manifest']
    record, index = describe(path)
    require(record == info['index'] and index.proof['catalog_sha256'] == file_hash(WORK/'bound/catalog.json'),
            'Index binding changed')
    return directory, path, index


def http(path, body=None, token=None, **headers):
    conn = HTTPConnection('127.0.0.1', 5174, timeout=15)
    try:
        if token:
            headers['Authorization'] = 'Bearer ' + token
        headers['Content-Type'] = 'application/json'
        conn.request('POST' if body else 'GET', path, canonical(body) if body else None, headers)
        reply = conn.getresponse()
        return reply.status, reply.read(2**20), reply.headers
    finally:
        conn.close()


def live():
    require(all(baseline.port_open(p) for p in (3308, 8081, 8091, 5174))
            and http('/live')[0] == 204, 'Stack not listening')


@dataclass
class Probe:
    stage: str = 'live'
    mode: str | None = None
    search_status: int | None = None
    search_ms: dict = field(default_factory=lambda: {'segment': [], 'whole_track': []})


def ready(info, index, count=2, *, probe=None):
    if probe is None:
        probe = Probe()
    live()
    probe.stage = 'static'
    page = http('/music')
    require(page[0] == 200 and page[1] == (release_dir(info['name'])/'dist/index.html').read_bytes()
            and http('/uploads/probe.mp3')[0] == 404, 'Unexpected static origin')
    probe.stage = 'login'
    credentials = strict_json(regular(SLOT/'mus069/actors/credentials.json').read_bytes())['reader']
    code, body, _ = http('/api/auth/login', credentials)
    require(code == 200, 'Probe login failed')
    token = strict_json(body)['data']['token']
    route = '/api/discovery/search'
    q = {'query': {'kind': 'text', 'text': 'gentle piano and acoustic strings'}, 'top_k': 10}
    probe.stage = 'anonymous_search'
    require(http(route, q)[0] == 401, 'Anonymous query accepted')
    for step in range(count):
        mode = ('segment', 'whole_track')[step % 2]
        probe.stage, probe.mode, probe.search_status = 'search', mode, None
        started = time.monotonic_ns()
        status, raw, headers = http(route, dict(q, retrieval_mode=mode), token)
        elapsed_ms = (time.monotonic_ns() - started) / 1e6
        probe.search_status = status
        require(status == 200 and 'no-store' in headers['Cache-Control'], 'Search unavailable')
        probe.stage = 'results'
        data = strict_json(raw)['data']
        require(data['engine_kind'] == 'clap_identity' and data['retrieval_mode'] == mode
                and data['model_version'] == info['index']['model']
                and data['index_version'] == info['index']['version'] and data['results'],
                'Wrong model/version or no visible probe track')
        for row in data['results']:
            probe.stage = 'clip'
            track = index.tracks[row['track_id']]
            require(track['content_sha256'] == row['content_sha256'] and row['segments']
                    and all(0 <= c['start_ms'] < c['end_ms'] <= track['duration_ms'] for c in row['segments'])
                    and row['preview_url'] == '/api' + preview(track), 'Invalid clip')
            path = row['preview_url']
            probe.stage = 'media'
            code, chunk, headers = http(path, token=token, Range='bytes=0-31')
            require(code == 206 and len(chunk) == 32 and 'no-store' in headers['Cache-Control']
                    and headers['Content-Range'] == f"bytes 0-31/{track['content_bytes']}"
                    and http(path)[0] == 401, 'Media authorization/range failed')
        # A fast 200 with invalid content or broken media is not a successful sample.
        probe.search_ms[mode].append(elapsed_ms)


def supervised_ready(info, index):
    # The single worker permit is shared with async audio encoding. A busy
    # response alone must not cause a cold restart of an otherwise healthy pair.
    for attempt in range(3):
        probe = Probe()
        try:
            return ready(info, index, probe=probe)
        except DiscoveryError:
            if attempt == 2 or probe.stage != 'search' or probe.search_status != 503:
                raise
            time.sleep(2 ** attempt)


def load(name):
    raw = regular(release_dir(name)/'release.json').read_bytes()
    info = strict_json(raw)
    require(info['name'] == name)
    return info


def run(args):
    os.umask(0o077)
    private_path(STATE, 'b').mkdir(mode=0o700, exist_ok=True)
    if args.action == 'stage':
        private_path(STATE/'releases', 'b').mkdir(mode=0o700, exist_ok=True)
        return stage(args.name, args.build.resolve(), args.manifest)
    if args.action in ('live', 'ready'):
        if args.action == 'live':
            live()
        else:
            current = strict_json(regular(CURRENT).read_bytes())['active']
            ready(current, validate(current)[2])
        print('ok')
        return
    with exclusive(WORK), ExitStack() as owner:
        started = time.monotonic()
        require(re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,62}', args.run or ''), 'Fresh --run required')
        run_dir = private_path(STATE/args.run, 'b')
        run_dir.mkdir(mode=0o700)
        require(not CURRENT.is_symlink())
        state = strict_json(regular(CURRENT).read_bytes()) if CURRENT.exists() else {}
        if args.action == 'drill':
            require(not state, 'Drill requires an unused deployment slot')
        mysql = Database(Path(os.environ['MYSQL_PREFIX']).resolve())
        db = owner.enter_context(mysql.start(run_dir))
        pair = owner.enter_context(ExitStack())
        events = []

        def launch(info, previous, event, begin, checks=2):
            directory, path, index = validate(info)
            pair.close()
            processes = pair.enter_context(stack(run_dir/event, Path(os.environ['JAVA_HOME']),
                os.environ.get('NGINX', '/usr/sbin/nginx'), directory/'music.jar', directory/'dist',
                path, index.meta))
            ready(info, index, checks)
            atomic(CURRENT, canonical({'active': info, 'previous': previous}))
            metrics = {'event': event, 'version': info['index']['version'], 'successes': checks,
                       'elapsed_s': time.monotonic() - begin}
            events.append(metrics)
            atomic(run_dir/'events.json', canonical(events))
            print(json.dumps(metrics), flush=True)
            return processes, index

        def recover(info, begin):
            # A failed candidate is never re-selected automatically.
            return launch(info, None, 'recover', begin, checks=5)

        def supervise(processes, target, index, previous, begin):
            try:
                require(all(p.poll() is None for p in processes))
                supervised_ready(target, index)
            except Exception:
                if not previous:
                    raise
                restored, fallback = recover(previous, begin)
                return restored, previous, fallback, None
            return processes, target, index, previous

        old = state.get('active')
        if args.action == 'drill':
            a, b = load(args.name), load(args.candidate)
            require(a['index']['version'] != b['index']['version'], 'Two different releases required')
            launch(a, None, 'first', started)
            processes, index = launch(b, a, 'promote', time.monotonic())
            begin = time.monotonic()
            processes[0].kill()
            processes[0].wait(timeout=10)
            require(not baseline.port_open(8091))
            try:
                live()
            except DiscoveryError:
                pass
            else:
                raise RuntimeError('Failed worker incorrectly reported live')
            restored, active, _, _ = supervise(processes, b, index, a, begin)
            require(active == a and all(p.poll() is None for p in restored))
            return
        target, previous = old, state.get('previous')
        if args.action == 'activate':
            target, previous = load(args.name), old
        elif args.action == 'rollback':
            target, previous = previous, old
        require(target and target != previous, 'No distinct target release')
        try:
            processes, index = launch(target, previous, 'start', started)
        except Exception:
            if not previous:
                raise
            processes, index = recover(previous, time.monotonic())
            target, previous = previous, None
        while True:
            time.sleep(30)
            require(db.poll() is None, 'Database stopped')
            processes, target, index, previous = supervise(
                processes, target, index, previous, time.monotonic())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest='action', required=True)
    stage_cmd = cmd.add_parser('stage')
    stage_cmd.add_argument('name')
    stage_cmd.add_argument('--build', type=Path, required=True)
    stage_cmd.add_argument('--manifest', type=Path, required=True)
    for name in ('activate', 'serve', 'rollback', 'drill'):
        action = cmd.add_parser(name)
        action.add_argument('--run', default='run-' + str(time.time_ns()))
        if name in ('activate', 'drill'):
            action.add_argument('name')
        if name == 'drill':
            action.add_argument('candidate')
    cmd.add_parser('live')
    cmd.add_parser('ready')
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        run(args)
    except Exception as error:
        print(json.dumps({'status': 'failed', 'type': type(error).__name__}), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
