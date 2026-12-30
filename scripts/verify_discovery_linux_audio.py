"""Private two-recording B release drill. Requires the dedicated, seeded development DB."""
import base64
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from io import BytesIO
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import uuid

import soundfile as sf
from restore_discovery_b import Database, ROOT, WORK, baseline
from discovery_real_smoke import RUN, change, verified_state
from discovery_build import decode_audio
from discovery_index import require, strict_json, SAMPLE_RATE, WINDOW_SAMPLES

sys.path.insert(0, str(ROOT/'deploy/linux'))
import sonora
import traffic

NAME = 'b78'
UPLOAD = '/api/discovery/query-audio'
SEARCH = '/api/discovery/search'
MODES = ('segment', 'whole_track')


def submit(data, ext, token, expected=202):
    boundary = secrets.token_hex(20)
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="sample.{ext}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
    headers = {'Content-Type': 'multipart/form-data; boundary=' + boundary}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    conn = HTTPConnection('127.0.0.1', 5174, timeout=45)
    try:
        conn.request('POST', UPLOAD, head + data + f'\r\n--{boundary}--\r\n'.encode(), headers)
        res = conn.getresponse()
        require(res.status == expected, f'Expected upload {expected}, got {res.status}')
        if expected == 202:
            task = strict_json(res.read(4096))['data']
            require(task['status'] == 'queued' and 'no-store' in res.headers['Cache-Control'])
            return task['query_audio_id']
    finally:
        conn.close()


def poll(key, token, expected='ready'):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        status, raw, headers = sonora.http(UPLOAD + '/' + key, token=token)
        require(status == 200 and 'no-store' in headers['Cache-Control'])
        task = strict_json(raw)['data']
        require(task['query_audio_id'] == key)
        if task['status'] not in ('queued', 'processing'):
            require(task['status'] == expected, 'Unexpected encoding state')
            return task
        time.sleep(.15)
    raise TimeoutError('Audio encoding deadline')


def search(token, query, mode='segment', expected=200):
    status, raw, headers = sonora.http(SEARCH, dict(query=query, retrieval_mode=mode), token)
    require(status == expected, f'Expected search {expected}, got {status}')
    if status == 200:
        data = strict_json(raw)['data']
        require(data['retrieval_mode'] == mode and data['engine_kind'] == 'clap_identity'
                and data['index_version'] == 'mus078-real-01' and 'no-store' in headers['Cache-Control'])
        return data['results']


def references(sql, tracks, index, reader):
    queries = {key: dict(kind='audio', reference_track_id=key) for key in tracks}
    a, b = tracks
    for key, other in ((a, b), (b, a)):
        vector = index.whole[index.positions[key]]
        scores = index.segments @ vector
        best = max(index.indices[other], key=lambda i: scores[i])
        for mode in MODES:
            row, = search(reader, queries[key], mode)
            score = scores[best] if mode == 'segment' else index.whole[index.positions[other]] @ vector
            require(row['track_id'] == other and abs(row['score'] - score) <= 1e-6
                    and row['segments'][0]['segment_id'] == index.meta['segments'][best]['segment_id'])
    preview = row['preview_url']  # last result is a
    require(sonora.http(preview, token=reader, Range='bytes=0-31')[0] == 206)
    with change(sql, 'music_resources', 'musicid', a, 'approval_status', 'approved', 'rejected'):
        search(reader, queries[a], expected=404)
        require(not search(reader, queries[b]) and sonora.http(preview, token=reader)[0] == 404)
    require(sonora.http(preview, token=reader, Range='bytes=0-31')[0] == 206)
    return dict(scores_checked=4, revoked_reference=404, preview=[206, 404, 206])


def uploads(tracks, reader, owner):
    submit(b'bad', 'wav', None, 401)
    submit(b'bad', 'bin', reader, 415)
    submit(bytes(10 * 1024 * 1024 + 1), 'wav', reader, 413)
    failed = submit(b'bad', 'wav', reader)
    require(poll(failed, reader, 'failed')['error_type'] == 'unsupported_audio')
    search(reader, dict(kind='audio', query_audio_id=failed), expected=409)
    results = []
    sample = None
    for number, (key, (_, row)) in enumerate(tracks.items(), 1):
        samples, _ = decode_audio(row['path'])
        for start in (5000, 6000, 7500, 15000, 16000, 17500):
            offset = start * SAMPLE_RATE // 1000
            clip = samples[offset:offset + WINDOW_SAMPLES]
            require(len(clip) == WINDOW_SAMPLES)
            for fmt in ('WAV', 'MP3'):
                buf = BytesIO()
                sf.write(buf, clip, SAMPLE_RATE, format=fmt,
                         subtype='FLOAT' if fmt == 'WAV' else 'MPEG_LAYER_III')
                begin = time.monotonic()
                task = submit(buf.getvalue(), fmt.lower(), reader)
                query = dict(kind='audio', query_audio_id=task)
                poll(task, reader)
                ready_ms = round((time.monotonic() - begin) * 1000, 2)
                require(sonora.http(UPLOAD + '/' + task, token=owner)[0] == 404)
                search(owner, query, expected=404)
                rows, whole = [search(reader, query, mode) for mode in MODES]
                require(all(len(r) == 2 and {x['track_id'] for x in r} == set(tracks) for r in (rows, whole)))
                rank = [x['track_id'] for x in rows].index(key) + 1
                match = rows[rank - 1]
                located = match['segments'][0]['start_ms']
                results.append(dict(recording=number, format=fmt, start_ms=start, rank=rank,
                                    whole_rank=[x['track_id'] for x in whole].index(key) + 1,
                                    matched_start_ms=located, score=match['score'], ready_ms=ready_ms))
                if fmt == 'WAV' and start % 5000 == 0:
                    require(rank == 1 and start == located and match['score'] >= .99999,
                            'Uncompressed grid window mismatch')
                    if sample is None:
                        sample = dict(track=key, bytes=base64.b64encode(buf.getvalue()).decode())
        print('Verified recording', number, flush=True)
    return results, sample


def monitor(name, rounds, expected, *flags):
    proc = subprocess.run([sys.executable, 'deploy/linux/monitor.py', name, '--rounds', str(rounds),
                           *flags], capture_output=True, timeout=100, cwd=ROOT)
    report = strict_json(proc.stdout)
    require(proc.returncode == int(bool(expected)) and report['ok'] == (not expected)
            and [a['stage'] for a in report['alerts']] == expected, 'Monitor outcome mismatch')
    return report


def exercise(run):
    start = time.time_ns() // 10**6
    report = dict(healthy=monitor(NAME, 3, []), wrong_target=monitor('wrong', 1, ['target']),
                  forced_threshold=monitor(NAME, 1, ['latency', 'latency'], '--max-p95-ms', '0.001'))
    print('Verified monitor and negative controls', flush=True)
    db = Database(Path(os.environ['MYSQL_PREFIX']))
    os.environ['LD_LIBRARY_PATH'] = db.env['LD_LIBRARY_PATH']
    sql, actors, tracks = verified_state(db.mysql)
    reader, owner = actors['reader'][1], actors['owner'][1]
    index = sonora.validate(sonora.load(NAME))[2]
    report['windows'] = len(index.meta['segments'])
    report['reference'] = references(sql, tracks, index, reader)
    print('Verified references', flush=True)
    report['queries'], sample = uploads(tracks, reader, owner)
    credentials = strict_json((RUN/'actors/credentials.json').read_bytes())['reader']
    result = subprocess.run(['node', 'scripts/linux_audio_browser.cjs'], cwd=ROOT, check=True,
                            input=json.dumps(dict(reader=credentials, sample=sample)).encode(),
                            stdout=subprocess.PIPE, timeout=120)
    report['browser'] = strict_json(result.stdout)
    verified_state(db.mysql)

    def text_query(i):
        body = dict(query=dict(kind='text', text=f'acoustic piano {i}'))
        return sonora.http(SEARCH, body, reader)[0]

    with ThreadPoolExecutor(max_workers=4) as pool:
        burst = sorted(pool.map(text_query, range(4)))
    require(set(burst) == {200, 503}, 'Expected real admission contention')
    report['burst_http'] = burst
    end = time.time_ns() // 10**6 + 1
    with (run/'start/java.log').open() as lines:
        usage = traffic.summarize(lines, end, math.ceil((end - start) / 1000))
    groups = {(x['source'], x['mode']): x for x in usage['groups']}
    require(groups['text', 'segment']['busy_503'] >= burst.count(503), 'Missing busy counters')
    for mode in MODES:
        require(groups['upload', mode]['statuses']['200'] >= len(report['queries'])
                and groups['library', mode]['statuses']['200'] >= 2, 'Missing query counters')
    report['traffic'] = usage
    return report


def main():
    os.umask(0o077)
    name = 'audio-' + uuid.uuid4().hex
    run = sonora.STATE/name
    ports = (3308, 8091, 8081, 5174)
    for port in ports:
        baseline.free_port(port)
    args = ['activate', NAME]
    if sonora.CURRENT.exists():
        require(strict_json(sonora.CURRENT.read_bytes())['active'] == sonora.load(NAME),
                'Refusing to change an existing release')
        args = ['serve']
    begin = time.monotonic()
    proc = subprocess.Popen([sys.executable, 'deploy/linux/sonora.py', *args, '--run', name], cwd=ROOT)
    try:
        events = run/'events.json'
        while not events.exists():
            require(proc.poll() is None and time.monotonic() - begin < 360, 'Supervisor startup failed')
            time.sleep(.2)
        event, = strict_json(events.read_bytes())
        require(event['event'] == 'start' and event['version'] == 'mus078-real-01')
        report = exercise(run)
        require(proc.poll() is None and strict_json(events.read_bytes()) == [event], 'Unexpected failover')
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=150)
    for port in ports:
        baseline.free_port(port)
    require(proc.returncode == 0, 'Unclean shutdown')
    report.update(startup=event, released=list(ports))
    (run/'result.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    print('Passed:', name)


if __name__ == '__main__':
    main()
