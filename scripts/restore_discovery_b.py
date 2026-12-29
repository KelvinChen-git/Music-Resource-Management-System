#!/usr/bin/env python3
"""Run the B-only development stack with preinstalled MySQL 8 (Debian), JDK and 068 assets."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time

import baseline
import dev

ROOT = dev.ROOT
SLOT = ROOT / '.local/b'
WORK = SLOT / 'mus071'
DATA = WORK / 'db'
ASSETS = SLOT / 'mus068/assets'
JAR = ROOT / 'music/target/music-0.0.1-SNAPSHOT.jar'


@contextmanager
def serving(cmd, port, log, env):
    baseline.free_port(port)
    with log.open('x') as handle:
        proc = subprocess.Popen(cmd, env=env, stdout=handle, stderr=subprocess.STDOUT, cwd=ROOT)
        try:
            deadline = time.monotonic() + 180
            while not baseline.port_open(port):
                if proc.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError(f'{port} failed to start: {log.name}')
                time.sleep(.2)
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=40)
                except subprocess.TimeoutExpired:
                    if port == 3308:
                        raise RuntimeError('MySQL shutdown timeout; inspect private log before restarting')
                    proc.kill()
                    proc.wait()


class Database:
    def __init__(self, prefix):
        self.mysql = prefix / 'bin/mysql'
        self.env = dict(os.environ, LD_LIBRARY_PATH=os.pathsep.join(
            str(prefix / name) for name in ('lib/x86_64-linux-gnu', 'lib/mysql/private')))
        self.command = [prefix / 'sbin/mysqld', '--no-defaults', f'--basedir={prefix}',
                        f'--datadir={DATA}', f'--lc-messages-dir={prefix}/share/mysql-8.0',
                        f'--plugin-dir={prefix}/lib/mysql/plugin', '--mysqlx=0', '--socket=',
                        '--secure-file-priv=NULL', '--skip-log-bin', '--innodb-buffer-pool-size=96M']

    @contextmanager
    def start(self, run, *, init=None):
        args = self.command + ['--bind-address=127.0.0.1', '--port=3308', '--skip-name-resolve']
        if init is not None:
            args.append(f'--init-file={init}')
        elif not (DATA / 'auto.cnf').is_file():
            raise RuntimeError('Use init-db on a fresh B slot first')
        with serving(args, 3308, run / 'mysql.log', self.env) as proc:
            yield proc

    def initialize(self, run, config):
        baseline.free_port(3308)
        # Never replace a database, including a partially initialized one.
        DATA.mkdir(mode=0o700)
        root = config['MUSIC_DB_ROOT_PASSWORD']
        user = config['MUSIC_DB_PASSWORD']
        if not all(re.fullmatch('[0-9a-f]{48}', password) for password in (root, user)):
            raise RuntimeError('Expected generated B credentials')
        with (run / 'initialize.log').open('x') as log:
            subprocess.run(self.command + ['--initialize'], env=self.env, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
        with tempfile.NamedTemporaryFile('w', dir=run) as sql:
            sql.write(f"""ALTER USER 'root'@'localhost' IDENTIFIED BY '{root}';
CREATE DATABASE music_dev_b CHARACTER SET utf8mb4;
CREATE USER 'music_dev_b'@'127.0.0.1' IDENTIFIED BY '{user}';
GRANT ALL ON music_dev_b.* TO 'music_dev_b'@'127.0.0.1';
""")
            sql.flush()
            with self.start(run, init=sql.name):
                dev.init_db('b', str(self.mysql))

def prepare_slot():
    """A cloud snapshot may contain only verified read-only 068 assets."""
    if not SLOT.exists():
        dev.setup('b')
        return
    if {p.name for p in SLOT.iterdir()} - {'mus068', 'mus071'}:
        raise RuntimeError('Slot has existing state; reuse it instead of creating configuration')
    # Generate the normal files without moving or rewriting the existing asset tree.
    with tempfile.TemporaryDirectory() as temp:
        try:
            dev.ROOT = Path(temp)
            dev.setup('b')
        finally:
            dev.ROOT = ROOT
        for source in (Path(temp) / '.local/b').iterdir():
            target = SLOT / source.name
            if source.is_dir():
                target.mkdir(mode=0o700)
            else:
                with target.open('x') as f:
                    f.write(source.read_text().replace(temp, str(ROOT)))


def bind(db, java, bcrypt, stop):
    state = SLOT / 'mus069'
    state.mkdir(mode=0o700, exist_ok=True)

    def step(name, *args):
        subprocess.run([sys.executable, ROOT/'scripts/prepare_real_discovery_catalog.py',
                        name, '--mysql', db.mysql, *args], cwd=ROOT, check=True)

    if not (state / 'actors').exists():
        step('seed', '--java', java, '--bcrypt-jar', bcrypt)
    step('import', *(['--stop-after-upload'] if stop else []))
    step('export', '--output', WORK/'bound')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('setup', 'init-db', 'bind', 'run'))
    parser.add_argument('--run', help='Fresh run name, logs stay under .local/b/mus071')
    parser.add_argument('--java', type=Path, default=WORK/'jdk/bin/java')
    parser.add_argument('--mysql-prefix', type=Path, default=WORK/'mysql/usr')
    parser.add_argument('--bcrypt', type=Path, default=SLOT/'maven/repository/org/mindrot/jbcrypt/0.4/jbcrypt-0.4.jar')
    parser.add_argument('--stop-after-upload', action='store_true', help='Exercise bind recovery before metadata')
    args, command = parser.parse_known_args()
    if args.stop_after_upload and args.action != 'bind':
        parser.error('--stop-after-upload only applies to bind')
    if command and (command[0] != '--' or args.action != 'run'):
        parser.error('Only run accepts a child command after --')
    if args.action == 'run' and len(command) < 2:
        parser.error('Provide -- COMMAND to run with the owned stack')
    os.umask(0o077)
    if any(x.is_symlink() for x in (ROOT/'.local', SLOT, WORK, DATA, SLOT/'mus069')):
        parser.error('Unexpected symlink in private state')
    if args.action == 'setup':
        prepare_slot()
        WORK.mkdir(mode=0o700, exist_ok=True)
        return
    if not re.fullmatch('[a-z][a-z0-9-]{0,63}', args.run or ''):
        parser.error('Specify a fresh --run name')
    config = dev.read_env('b')
    baseline.validate('b', config)
    if args.action == 'init-db' and (SLOT / 'mus069').exists():
        parser.error('Existing import state; refusing to pair it with a new database')
    run = WORK / args.run
    run.mkdir(mode=0o700)
    db = Database(args.mysql_prefix.resolve())
    os.environ['LD_LIBRARY_PATH'] = db.env['LD_LIBRARY_PATH']
    if args.action == 'init-db':
        db.initialize(run, config)
        return
    live = args.action == 'run'
    # The child reads test credentials from slot B, not the Java environment.
    key = secrets.token_hex(32)
    env = {**os.environ, **config, 'MUSIC_DISCOVERY_ENABLED': str(live).lower(),
           'MUSIC_DISCOVERY_URL':'http://127.0.0.1:8091', 'MUSIC_DISCOVERY_ALLOW_SYNTHETIC':'false',
           'MUSIC_DISCOVERY_MODEL_VERSION':'clap-A-fae3e9c0-identity-fulltext256-v1',
           'MUSIC_DISCOVERY_INDEX_VERSION':'mus071-real-01', 'MUSIC_DISCOVERY_SECRET':key,
           'LOGGING_LEVEL_SONORA_DISCOVERY':'DEBUG'}
    env.pop('MUSIC_DB_ROOT_PASSWORD', None)
    java = args.java.resolve()
    with db.start(run) as mysql_proc:
        with serving([java, '-jar', JAR, '--spring.profiles.active=local', '--server.address=127.0.0.1'],
                     8081, run/'java.log', env) as java_proc:
            if live:
                child = {k:v for k,v in os.environ.items() if not k.startswith('MUSIC_')}
                subprocess.run(command[1:], cwd=ROOT, check=True, env={**child, 'MUSIC_DISCOVERY_SECRET':key,
                               'B_RUN':str(run), 'B_MYSQL':str(db.mysql),
                               'B_JAVA_PID':str(java_proc.pid), 'B_DB_PID':str(mysql_proc.pid)})
            else:
                bind(db, java, args.bcrypt.resolve(), args.stop_after_upload)


if __name__ == '__main__':
    main()
