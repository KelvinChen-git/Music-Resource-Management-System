"""Private temporary-query checks. Only aggregate counts are retained."""
import base64
import http.client
from io import BytesIO
import numpy as np
import secrets
import time

from discovery_build import decode_audio
from discovery_index import require, strict_json, SAMPLE_RATE, WINDOW_SAMPLES


def verify_uploads(client, users, tracks, query, index, worker, secret):
    import soundfile as sf

    reader, owner = users['reader']['token'], users['owner']['token']
    path = '/discovery/query-audio'

    def submit(data, suffix, expected=202, token=reader):
        boundary = secrets.token_hex(20)
        head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                f'filename="sample.{suffix}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
        status, headers, raw = client.request(path, token, head + data + f'\r\n--{boundary}--\r\n'.encode(),
            {'Content-Type': 'multipart/form-data; boundary=' + boundary})
        require(status == expected, f'Upload expected {expected}, got {status}')
        if expected != 202:
            return
        receipt = strict_json(raw)['data']
        require(set(receipt) == {'query_audio_id', 'status'} and receipt['status'] == 'queued'
                and 'no-store' in headers['Cache-Control'])
        return receipt['query_audio_id']

    def poll(tid, expected='ready', token=reader):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            status, headers, raw = client.request(path + '/' + tid, token)
            require(status == 200 and 'no-store' in headers['Cache-Control'])
            task = strict_json(raw)['data']
            require(task['query_audio_id'] == tid and set(task) <= {'query_audio_id', 'status', 'error_type'})
            if task['status'] not in ('queued', 'processing'):
                require(task['status'] == expected, 'Unexpected encoding result: ' + task.get('error_type', 'unknown'))
                return task
            time.sleep(.15)
        raise TimeoutError('Audio encoding deadline')

    submit(b'bad', 'wav', 401, None)
    submit(b'bad', 'bin', 415)
    submit(bytes(10 * 1024 * 1024 + 1), 'wav', 413)
    failed = submit(b'not a wav', 'wav')
    require(poll(failed, 'failed')['error_type'] == 'unsupported_audio')
    require(client.request('/discovery/search', reader,
                           dict(query=dict(kind='audio', query_audio_id=failed)))[0] == 409)
    def check_order(data, modes):
        # Repeat private encoding, then score all candidates independently of index.search.
        conn = http.client.HTTPConnection('127.0.0.1', worker, timeout=45)
        try:
            conn.request('POST', '/internal/encode-audio', data,
                         {'Authorization': 'Bearer ' + secret, 'Content-Type': 'application/octet-stream'})
            response = conn.getresponse()
            require(response.status == 200)
            vector = np.asarray(strict_json(response.read(65537))['vector'])
        finally:
            conn.close()
        seg = index.segments @ vector
        for mode, rows in modes.items():
            scores = {}
            for tid in index.tracks:
                best = max(index.indices[tid], key=lambda i: seg[i])
                scores[tid] = seg[best] if mode == 'segment' else index.whole[index.positions[tid]] @ vector
            require([r['track_id'] for r in rows] == sorted(scores, key=lambda t: (-scores[t], int(t))))
            for r in rows:
                tid = r['track_id']
                best = max(index.indices[tid], key=lambda i: seg[i])
                require(abs(r['score'] - scores[tid]) <= 1e-6
                        and r['segments'][0]['segment_id'] == index.meta['segments'][best]['segment_id']
                        and abs(r['segments'][0]['score'] - seg[best]) <= 1e-6)

    # Same 5–15s interval in both formats. Lossy compression can change the ranking.
    checks = {fmt: dict(tracks=0, top_one=0, top_five=0, exact_window=0) for fmt in ('WAV', 'MP3')}
    browser = None
    for i, track in enumerate(tracks):
        samples, _ = decode_audio(track['path'])
        clip = samples[SAMPLE_RATE*5:SAMPLE_RATE*5 + WINDOW_SAMPLES]
        for fmt, token, other in [('WAV', reader, owner), ('MP3', owner, reader)]:
            buf = BytesIO()
            sf.write(buf, clip, SAMPLE_RATE, format=fmt, subtype='FLOAT' if fmt == 'WAV' else 'MPEG_LAYER_III')
            data = buf.getvalue()
            tid = submit(data, fmt.lower(), token=token)
            source = dict(kind='audio', query_audio_id=tid)
            require(client.request(path + '/' + tid, other)[0] == 404)
            require(client.request('/discovery/search', other, dict(query=source))[0] == 404)
            poll(tid, token=token)
            modes = {mode: query(client, token, mode, source=source) for mode in ('segment', 'whole_track')}
            check_order(data, modes)
            rows = modes['segment']
            rank = [r['track_id'] for r in rows].index(track['track_id']) + 1
            exact = rank == 1 and rows[0]['segments'][0]['start_ms'] == 5000
            if fmt == 'WAV':
                require(exact and rows[0]['score'] >= .99999, 'Uncompressed known window mismatch')
                if i == 0:
                    browser = dict(bytes=base64.b64encode(data).decode('ascii'), track=track['track_id'])
            stats = checks[fmt]
            stats['tracks'] += 1
            stats['top_one'] += int(rank == 1)
            stats['top_five'] += int(rank <= 5)
            stats['exact_window'] += int(exact)
    return checks, browser
