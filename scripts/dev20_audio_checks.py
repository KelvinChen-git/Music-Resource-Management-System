"""Private temporary-query checks. Only aggregate counts are retained."""
import base64
from io import BytesIO
import secrets
import time

from discovery_build import decode_audio
from discovery_index import require, strict_json, SAMPLE_RATE, WINDOW_SAMPLES


def verify_uploads(client, users, tracks, query):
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

    def poll(tid, expected='ready'):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            status, headers, raw = client.request(path + '/' + tid, reader)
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
    # Take a known window from each authorized local fixture. Never write the clip to disk.
    checks = []
    for i, fmt in enumerate(('WAV', 'MP3')):
        track = tracks[i]
        samples, _ = decode_audio(track['path'])
        clip = samples[SAMPLE_RATE*5:SAMPLE_RATE*5 + WINDOW_SAMPLES]
        buf = BytesIO()
        sf.write(buf, clip, SAMPLE_RATE, format=fmt, subtype='FLOAT' if fmt == 'WAV' else 'MPEG_LAYER_III')
        tid = submit(buf.getvalue(), fmt.lower())
        source = dict(kind='audio', query_audio_id=tid)
        require(client.request(path + '/' + tid, owner)[0] == 404)
        require(client.request('/discovery/search', owner, dict(query=source))[0] == 404)
        poll(tid)
        rows = query(client, reader, 'segment', source=source)
        require(len(rows) == 20 and rows[0]['track_id'] == track['track_id']
                and rows[0]['segments'][0]['start_ms'] == 5000, 'Known window did not rank first')
        whole = query(client, reader, 'whole_track', source=source)
        require(len(whole) == 20)
        checks.append(dict(format=fmt, segment_top_one=True, first_window_ms=5000, whole_count=len(whole)))
        if fmt == 'WAV':
            browser = dict(bytes=base64.b64encode(buf.getvalue()).decode('ascii'), track=track['track_id'])
    return checks, browser
