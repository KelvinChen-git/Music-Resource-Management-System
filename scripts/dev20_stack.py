"""Run a disposable local MySQL and Java pair for the A development corpus."""
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile
import time

import dev
from prepare_discovery_dev20 import prepare
from discovery_build import ROOT, checked_catalog, new_output, write_json
from discovery_index import MODEL_VERSION, file_hash, regular, require, strict_json, track_id
from upload_ownership_migration import migrate

HOST = '127.0.0.1'
VERSION = 'mus075-a-dev20-v1'


def port():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def environment(**values):
    keys = ('PATH', 'HOME', 'TMPDIR', 'LANG', 'JAVA_HOME', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS',
            'OPENBLAS_NUM_THREADS', 'HF_HUB_OFFLINE', 'HF_HUB_CACHE', 'TRANSFORMERS_OFFLINE')
    return {**{k: os.environ[k] for k in keys if k in os.environ}, **values}


@contextmanager
def server(run, name, command, number, *, cwd=ROOT, **settings):
    with socket.socket() as probe:
        probe.bind((HOST, number))  # Never adopt an already running service.
    with (run / (name + '.log')).open('x') as log:
        process = subprocess.Popen(command, cwd=cwd, env=environment(**settings),
                                   stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 120
            while True:
                require(process.poll() is None and time.monotonic() < deadline, name + ' failed to start')
                try:
                    with socket.create_connection((HOST, number), timeout=1):
                        break
                except OSError:
                    time.sleep(.2)
            yield
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=45)
            with socket.socket() as probe:
                probe.settimeout(1)
                require(probe.connect_ex((HOST, number)) != 0, name + ' still listening')


@contextmanager
def database(run):
    data = run / 'data'
    data.mkdir(mode=0o700)
    number = port()
    password = secrets.token_hex(32)
    base = Path(shutil.which('mysqld')).resolve().parents[1]
    command = [base / 'bin/mysqld', '--no-defaults', f'--basedir={base}', f'--datadir={data}',
               '--mysqlx=0', '--skip-log-bin', '--secure-file-priv=NULL', '--innodb-buffer-pool-size=96M']
    with (run / 'initialize.log').open('x') as log:
        subprocess.run([*command, '--initialize'], check=True, env=environment(),
                       stdout=log, stderr=subprocess.STDOUT, timeout=90)
    client = [base / 'bin/mysql', '--no-defaults', '--protocol=TCP', '--host=' + HOST,
              f'--port={number}', '--user=dev20', '--database=dev20', '--batch', '--skip-column-names']

    def sql(statement):
        return subprocess.run(client, input=statement, env=environment(MYSQL_PWD=password),
                              capture_output=True, text=True, check=True, timeout=20).stdout.strip()

    with tempfile.NamedTemporaryFile('w', dir=run) as init:
        init.write(f"""ALTER USER 'root'@'localhost' IDENTIFIED BY '{secrets.token_hex(32)}';
CREATE DATABASE dev20 CHARACTER SET utf8mb4;
CREATE USER 'dev20'@'127.0.0.1' IDENTIFIED BY '{password}';
GRANT ALL ON dev20.* TO 'dev20'@'127.0.0.1';
""")
        init.flush()
        args = [*command, f'--bind-address={HOST}', f'--port={number}', '--skip-name-resolve',
                '--socket=', f'--init-file={init.name}', '--pid-file=' + str(run / 'mysql.pid')]
        with server(run, 'mysql', args, number):
            require(sql('SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()') == '0')
            sql(dev.SQL.read_text())
            migrate(lambda text: sql(text).splitlines())
            yield sql, dict(MUSIC_DB_HOST=HOST, MUSIC_DB_PORT=str(number), MUSIC_DB_NAME='dev20',
                            MUSIC_DB_USER='dev20', MUSIC_DB_PASSWORD=password)


class Client:
    def __init__(self, number):
        self.number = number

    def request(self, path, token=None, body=None, headers=None):
        conn = http.client.HTTPConnection(HOST, self.number, timeout=45)
        h = {'Content-Type': 'application/json', **(headers or {})}
        if token:
            h['Authorization'] = 'Bearer ' + token
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
        try:
            conn.request('GET' if body is None else 'POST', '/api' + path, body, h)
            response = conn.getresponse()
            data = response.read(2**20 + 1)
            require(len(data) <= 2**20, 'Unexpected response size')
            return response.status, response.headers, data
        finally:
            conn.close()

    def api(self, *args, **kwargs):
        status, _, raw = self.request(*args, **kwargs)
        require(status == 200, f'Unexpected HTTP {status}')
        value = strict_json(raw)
        require(value['code'] == 200, 'Java business error')
        return value['data']


def actors(run, sql, api):
    helper = run / 'Hash.java'
    helper.write_text('class Hash { public static void main(String[] args) { '
                      'System.out.print(org.mindrot.jbcrypt.BCrypt.hashpw(System.getenv("TEST_PASS"),'
                      'org.mindrot.jbcrypt.BCrypt.gensalt())); } }')
    bcrypt = Path.home() / '.m2/repository/org/mindrot/jbcrypt/0.4/jbcrypt-0.4.jar'
    accounts = {}
    for name in ('owner', 'reader', 'admin'):
        role = 'ADMIN' if name == 'admin' else 'USER'
        login = dict(email=f'{name}@example.invalid', password='Aa1!' + secrets.token_hex(12))
        hashed = subprocess.check_output(['java', '--class-path', bcrypt, helper],
                                         text=True, env=environment(TEST_PASS=login['password']))
        require(hashed.startswith('$2a$') and len(hashed) == 60 and "'" not in hashed)
        sql("INSERT INTO users(name,email,password,role,is_locked,verification_status,created_at,updated_at)"
            f" VALUES ('{name}','{login['email']}','{hashed}','{role}',0,1,NOW(),NOW())")
        token = api('/auth/login', body=login)['token']
        profile = api('/auth/profile', token)
        require(profile['email'] == login['email'] and profile['role'] == role)
        accounts[name] = dict(login=login, token=token, uid=track_id(str(profile['userid'])))
    return accounts


def bind(run, sql, api, users):
    source = run / 'source'
    prepare(source)
    originals, pins, digest = checked_catalog(source / 'catalog.json', source)
    require(digest == 'dc978a4b9a0b68035e9fce0d5b7501276f7727f7f61d8cc01dedbc6a4da24684')
    target = new_output(run / 'bound', 'a')
    owner = users['owner']
    tracks = []
    for i, item in enumerate(originals):
        proof = item['source']
        boundary = secrets.token_hex(24)
        header = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                  f'filename="track{i}.mp3"\r\nContent-Type: audio/mpeg\r\n\r\n').encode()
        body = header + item['path'].read_bytes() + f'\r\n--{boundary}--\r\n'.encode()
        result = api('/file/upload', owner['token'], body,
                     {'Content-Type': 'multipart/form-data; boundary=' + boundary})
        fid = track_id(str(result['id']))
        api('/music-resources/metadata?fileId=' + fid, owner['token'],
            dict(title=proof['title'], artist=proof['artist'], album='MUS075', tagIds=[]))
        # Check the physical upload and its pending DB row before the admin request.
        row = sql(f"""SELECT m.musicid,f.file_path FROM file_upload f
            JOIN music_resources m ON f.file_path=m.file_path AND f.owner_user_id=m.userid
            WHERE f.id={fid} AND f.owner_user_id={owner['uid']} AND f.deleted=0 AND f.status=1
            AND f.file_md5='{item['content_md5']}' AND f.file_size={item['content_bytes']}
            AND m.approval_status='pending' AND m.is_deleted=0 AND m.file_size=f.file_size""")
        mid, filename = row.split('\t')
        mid = track_id(mid)
        upload = regular(run / 'uploads' / filename)
        require(upload.resolve().is_relative_to(run / 'uploads') and file_hash(upload) == item['content_sha256'])
        require(api('/music-resources/' + mid + '/approve', users['admin']['token'], {}) is True)
        require(sql(f'SELECT approval_status FROM music_resources WHERE musicid={mid}') == 'approved')
        for ev in proof['evidence']:
            name = ev['filename']
            if not (target / name).exists():
                shutil.copyfile(source / name, target / name)
        audio_name, proof_name = mid + '.mp3', mid + '.source.json'
        shutil.copyfile(upload, target / audio_name)
        tracks.append(dict(track_id=mid, audio_filename=audio_name, proof_filename=proof_name,
                           proof_sha256=write_json(target / proof_name, dict(proof, track_id=mid)),
                           **{k: item[k] for k in ('content_bytes', 'content_md5', 'content_sha256')}))
    require(all(file_hash(p) == sha for p, sha in pins.items()))
    pending = target / 'catalog.pending'
    write_json(pending, dict(schema='sonora-discovery-catalog-v1', tracks=tracks))
    rows, _, _ = checked_catalog(pending, target)
    require(len(rows) == 20)
    pending.rename(target / 'catalog.json')
    return rows


@contextmanager
def stack(run, worker, secret):
    with database(run) as (sql, cfg):
        java = port()
        for child in ('uploads', 'chunks'):
            (run / child).mkdir(mode=0o700)
        args = ['java', '-jar', ROOT / 'music/target/music-0.0.1-SNAPSHOT.jar',
                '--spring.profiles.active=local', '--server.address=' + HOST]
        with server(run, 'java', args, java, cwd=run, **cfg, MUSIC_SERVER_PORT=str(java),
                    MUSIC_UPLOAD_PATH=str(run / 'uploads'), MUSIC_UPLOAD_TEMP_PATH=str(run / 'chunks'),
                    MUSIC_JWT_SECRET=secrets.token_hex(64), MUSIC_DISCOVERY_ENABLED='true',
                    MUSIC_DISCOVERY_ALLOW_SYNTHETIC='false', MUSIC_DISCOVERY_SECRET=secret,
                    MUSIC_DISCOVERY_URL=f'http://{HOST}:{worker}', MUSIC_DISCOVERY_INDEX_VERSION=VERSION,
                    MUSIC_DISCOVERY_MODEL_VERSION=MODEL_VERSION):
            client = Client(java)
            users = actors(run, sql, client.api)
            rows = bind(run, sql, client.api, users)
            yield client, users, rows
