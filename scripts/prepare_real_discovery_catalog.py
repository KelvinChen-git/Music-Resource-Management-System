#!/usr/bin/env python3
"""MUS-069: bind the two verified development recordings through the real B API.

Requires an isolated V001/V002 B database, running Java and the private MUS-068
bundle. Never writes a music/upload row via SQL. No downloads or public files.
"""
import argparse
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from baseline import validate
from dev import ROOT, database_query, read_env
from prepare_discovery_assets import verify_assets, load_plan
from discovery_build import checked_catalog, new_output, private_path, write_json
from discovery_index import file_hash, regular, require, strict_json, track_id

BASE = ROOT / '.local/b'
RUN = BASE / 'mus069'
ASSETS = BASE / 'mus068/assets'
ROLES = [('owner', 'USER'), ('reader', 'USER'), ('admin', 'ADMIN')]


def checkpoint(path, value):
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as f:
        json.dump(value, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def request(path, token=None, body=None, *, raw=None, mime='application/json', headers=None):
    conn = http.client.HTTPConnection('127.0.0.1', 8081, timeout=60)
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    h = {'Content-Type': mime, **(headers or {})}
    if token:
        h['Authorization'] = 'Bearer ' + token
    try:
        conn.request('POST' if data is not None else 'GET', '/api' + path, data, h)
        response = conn.getresponse()
        content = response.read(32 * 1024 * 1024 + 1)
        require(len(content) <= 32 * 1024 * 1024, 'Response too large')
        return response.status, response.headers, content
    finally:
        conn.close()


def api(path, *args, **kwargs):
    status, _, raw = request(path, *args, **kwargs)
    require(status == 200, f'{path.split("?")[0]} HTTP {status}')
    value = strict_json(raw)
    require(value.get('code') == 200, f'{path.split("?")[0]} business failure')
    return value['data']


def seed(sql, java, bcrypt):
    """Seed test identities/taxonomy only. Never email or modify existing users."""
    require(sql('SELECT (SELECT COUNT(*) FROM users)+(SELECT COUNT(*) FROM file_upload)'
                '+(SELECT COUNT(*) FROM music_resources)+(SELECT COUNT(*) FROM music_tags);') == '0',
            'Dedicated empty slot required')
    state = new_output(RUN / 'actors', 'b')
    helper = state / 'Hash.java'
    helper.write_text('class Hash { public static void main(String[] a) { '
                      'System.out.print(org.mindrot.jbcrypt.BCrypt.hashpw(System.getenv("TEST_PASS"),'
                      'org.mindrot.jbcrypt.BCrypt.gensalt())); } }')
    actors = {}
    statements = ['START TRANSACTION;']
    for name, role in ROLES:
        password = 'Aa1!' + secrets.token_hex(10)
        email = f'mus069-{name}@example.invalid'
        hashed = subprocess.check_output([java, '--class-path', bcrypt, helper],
                                         env={**os.environ, 'TEST_PASS': password}, text=True)
        require(re.fullmatch(r'\$2a\$\d\d\$[./A-Za-z0-9]{53}', hashed), 'Invalid bcrypt result')
        statements.append("INSERT INTO users(name,email,password,role,is_locked,verification_status,"
                          f"created_at,updated_at) VALUES('MUS069 {name}','{email}','{hashed}',"
                          f"'{role}',0,1,NOW(),NOW());")
        actors[name] = {'email': email, 'password': password}
    statements.extend(["SET @owner=(SELECT userid FROM users WHERE email='mus069-owner@example.invalid');",
                       "INSERT INTO music_tags(tag_name,userid) VALUES('MUS069 common',@owner),"
                       "('MUS069 first',@owner);", "COMMIT;"])
    write_json(state / 'credentials.json', actors)
    sql('\n'.join(statements))


def identities(sql):
    credentials = strict_json(regular(RUN / 'actors/credentials.json').read_bytes())
    require(sql('SELECT COUNT(*) FROM users;') == '3', 'Dedicated test identities required')
    actors = {}
    for name, role in ROLES:
        credentials_row = credentials[name]
        email = f'mus069-{name}@example.invalid'
        require(credentials_row['email'] == email, 'Unexpected identity')
        token = api('/auth/login', body=credentials_row)['token']
        profile = api('/auth/profile', token)
        uid = track_id(str(profile['userid']))
        require(profile['email'] == email and profile['role'] == role
                and sql(f"SELECT userid FROM users WHERE email='{email}' AND role='{role}' "
                        "AND is_locked=0 AND verification_status=1;") == uid, 'Actor mismatch')
        actors[name] = (uid, token)
    return actors


def lookup(sql, item, owner, previous):
    """Only a unique, completed, owner-matching path may join these two IDs."""
    owner = track_id(owner)
    md5 = item['content_md5']
    require(re.fullmatch('[0-9a-f]{32}', md5))
    rows = sql(f"""SELECT JSON_OBJECT('file_id',CAST(f.id AS CHAR),'owner',CAST(f.owner_user_id AS CHAR),
        'path',f.file_path,'size',f.file_size,'md5',f.file_md5,'status',f.status,'deleted',f.deleted,
        'copies',(SELECT COUNT(*) FROM file_upload x WHERE x.file_path=f.file_path),
        'music_id',CAST(m.musicid AS CHAR),'user',CAST(m.userid AS CHAR),'approval',m.approval_status,
        'removed',m.is_deleted,'title',m.title,'artist',m.artist,'bytes',m.file_size)
        FROM file_upload f LEFT JOIN music_resources m ON m.file_path=f.file_path
        WHERE f.file_md5='{md5}';""").splitlines()
    require(len(rows) <= 1, 'Ambiguous upload or resource binding')
    if not rows:
        require(not previous.get('file_id'), 'Previously recorded upload missing')
        return None
    row = strict_json(rows[0].encode())
    fid = track_id(row['file_id'])
    require(row['copies'] == 1 and row['owner'] == owner and row['status'] == 1
            and row['deleted'] == 0 and row['size'] == item['content_bytes'] and row['md5'] == md5
            and previous.get('file_id', fid) == fid, 'Upload changed, incomplete or not owned')
    upload = private_path(BASE / 'uploads', 'b', directory=True)
    path = regular(upload / row['path'])
    require(path.resolve().is_relative_to(upload) and not Path(row['path']).is_absolute()
            and path.stat().st_size == item['content_bytes'] and file_hash(path) == item['content_sha256'],
            'Physical upload differs from source')
    if row['music_id'] is not None:
        mid = track_id(row['music_id'])
        require(row['user'] == owner and row['removed'] == 0 and row['approval'] in ('pending', 'approved')
                and row['title'] == item['title'] and row['artist'] == item['artist']
                and row['bytes'] == item['content_bytes'] and previous.get('music_id', mid) == mid,
                'Resource identity, state or content changed')
    else:
        require(not previous.get('music_id'), 'Previously recorded resource missing')
    if previous.get('approved'):
        require(row['approval'] == 'approved', 'Earlier approval withdrawn; never silently restore')
    row['path'] = path
    return row


def import_tracks(sql, actors, plan, stop_after_upload=False):
    owner, token = actors['owner']
    admin = actors['admin'][1]
    tag_ids = sql(f"SELECT tagid FROM music_tags WHERE userid={owner} AND tag_name IN "
                  "('MUS069 common','MUS069 first') ORDER BY tag_name;").splitlines()
    require(len(tag_ids) == 2, 'Dedicated taxonomy missing')
    path = RUN / 'import.json'
    ledger = strict_json(regular(path).read_bytes()) if path.exists() else {}
    for i, item in enumerate(plan):
        sid = item['source_id']
        initial = {'source_id': sid, 'content_sha256': item['content_sha256'], 'owner': owner}
        record = ledger.setdefault(sid, initial.copy())
        require(all(record[k] == v for k, v in initial.items()), 'Old receipt conflicts with source')
        row = lookup(sql, item, owner, record)
        if row is None:
            require(not record.get('upload_started'), 'Uncertain upload; reconcile before retry')
            record['upload_started'] = True
            checkpoint(path, ledger)
            raw = regular(ASSETS / 'music' / (sid + '.mp3')).read_bytes()
            require(hashlib.sha256(raw).hexdigest() == item['content_sha256'])
            boundary = secrets.token_hex(24)
            binary = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                      f'filename="{sid}.mp3"\r\nContent-Type: audio/mpeg\r\n\r\n').encode()
            result = api('/file/upload', token, raw=binary + raw + f'\r\n--{boundary}--\r\n'.encode(),
                         mime='multipart/form-data; boundary=' + boundary)
            record['file_id'] = track_id(str(result['id']))
            row = lookup(sql, item, owner, record)
        require(record.get('upload_started'), 'Untracked existing upload; refuse adoption')
        record['file_id'] = row['file_id']
        checkpoint(path, ledger)
        if row['music_id'] is None:
            if stop_after_upload:
                raise InterruptedError('Intentional stop before metadata')
            record['metadata_started'] = True
            checkpoint(path, ledger)
            api('/music-resources/metadata?fileId=' + row['file_id'], token,
                {'title': item['title'], 'artist': item['artist'], 'album': 'MUS069',
                 'categoryId': 1 if not i else None, 'tagIds': list(map(int, tag_ids[:2-i]))})
            row = lookup(sql, item, owner, record)
        require(record.get('metadata_started') and row['music_id'], 'Untracked or missing resource')
        record['music_id'] = row['music_id']
        checkpoint(path, ledger)
        if row['approval'] == 'pending':
            require(api('/music-resources/' + row['music_id'] + '/approve', admin, {}) is True,
                    'Admin approval failed')
        row = lookup(sql, item, owner, record)
        require(row['approval'] == 'approved', 'Not approved')
        record['approved'] = True
        checkpoint(path, ledger)
    return ledger


def export_catalog(sql, ledger, plan, output):
    source = ASSETS / 'music'
    rows, pins, catalog_sha = checked_catalog(source / 'catalog.json', source)
    require(len(rows) == len(plan) == len(ledger) == 2, 'Expected exactly two fixed recordings')
    target = new_output(output, 'b')
    copied, tracks = {}, []
    for item, original in zip(plan, rows):
        sid = item['source_id']
        record = ledger[sid]
        require(record['approved'] is True and record['content_sha256'] == item['content_sha256']
                and original['content_sha256'] == item['content_sha256'], 'Incomplete receipt')
        actual = lookup(sql, item, record['owner'], record)
        mid = actual['music_id']
        require(actual['approval'] == 'approved' and mid == record['music_id']
                and actual['file_id'] == record['file_id'], 'Binding changed')
        proof = {**original['source'], 'track_id': mid}
        for ev in proof['evidence']:
            name = ev['filename']
            if name in copied:
                require(copied[name] == ev['sha256'])
                continue
            raw = regular(source / name).read_bytes()
            require(hashlib.sha256(raw).hexdigest() == ev['sha256'])
            with (target / name).open('xb') as f:
                f.write(raw)
            copied[name] = ev['sha256']
        audio_name = sid + '.mp3'
        with (target / audio_name).open('xb') as f:
            f.write(actual['path'].read_bytes())
        proof_name = sid + '.source.json'
        tracks.append({'track_id': mid, 'audio_filename': audio_name,
                       'proof_filename': proof_name, 'proof_sha256': write_json(target / proof_name, proof),
                       **{k: item[k] for k in ('content_bytes', 'content_md5', 'content_sha256')}})
    require(all(file_hash(path) == pin for path, pin in pins.items()), 'Source changed during export')
    for item in plan:
        record = ledger[item['source_id']]
        lookup(sql, item, record['owner'], record)
    pending = target / 'catalog.pending'
    write_json(pending, {'schema': 'sonora-discovery-catalog-v1', 'tracks': tracks})
    _, _, digest = checked_catalog(pending, target)
    write_json(target / 'binding.json', {'source_catalog_sha256': catalog_sha, 'bindings': ledger,
                                         'bound_catalog_sha256': digest})
    pending.rename(target / 'catalog.json')
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['seed', 'import', 'export'])
    parser.add_argument('--mysql', required=True)
    parser.add_argument('--java', default='java')
    parser.add_argument('--bcrypt-jar', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--stop-after-upload', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    validate('b', read_env('b'))
    private_path(RUN, 'b', directory=True)
    sql = database_query('b', args.mysql)
    require(sql('SELECT GROUP_CONCAT(version ORDER BY version) FROM development_schema_version;') == '1,2',
            'Expected V001 and V002')
    with (RUN / 'import.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == 'seed':
            require(args.bcrypt_jar and args.bcrypt_jar.is_file(), 'Provide project jbcrypt jar')
            seed(sql, args.java, args.bcrypt_jar)
            print('Seeded three isolated test identities and two tags')
            return
        verify_assets(ASSETS, 'b')
        music = load_plan()['music']
        if args.action == 'import':
            ledger = import_tracks(sql, identities(sql), music, args.stop_after_upload)
            print(json.dumps({'status': 'approved', 'tracks': len(ledger)}))
        else:
            require(args.output is not None, 'Provide a fresh --output directory')
            ledger = strict_json(regular(RUN / 'import.json').read_bytes())
            owner = sql("SELECT userid FROM users WHERE email='mus069-owner@example.invalid' "
                        "AND role='USER' AND is_locked=0;")
            require(all(v['owner'] == track_id(owner) for v in ledger.values()), 'Owner changed')
            print(json.dumps({'catalog_sha256': export_catalog(sql, ledger, music, args.output)}))


if __name__ == '__main__':
    main()
