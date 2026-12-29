"""Disposable Linux integration test. No live asset, existing DB or deployment input."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time

from restore_discovery_b import Database, JAR, SLOT, WORK, ROOT, dev, baseline
import discovery_fixture
import discovery_smoke

sys.path.insert(0, str(ROOT/'deploy/linux'))
from runtime import stack


@contextmanager
def database(mysql, cfg, compose):
    if not compose:
        init = WORK/'init'
        init.mkdir()
        mysql.initialize(init, cfg)
        with mysql.start(WORK):
            yield
        return

    baseline.free_port(3308)
    project = 'sonora-ci-' + secrets.token_hex(12)
    command = ['docker', 'compose', '--project-name', project,
               '--env-file', str(SLOT/'compose.env'), '--file', str(ROOT/'compose.dev.yml')]
    # Pin all Compose substitutions to this validated slot, even in a sourced shell.
    env = {**os.environ, **{k: v for k, v in cfg.items() if k.startswith('MUSIC_DB_')}}
    try:
        subprocess.run([*command, 'up', '--wait', '--wait-timeout', '120', 'mysql'], env=env, check=True)
        # The image can answer a local socket health check during its first-time setup.
        query = dev.database_query('b', mysql.mysql)
        deadline = time.monotonic() + 60
        while True:
            try:
                if query('SELECT 1') == '1':
                    break
            except subprocess.CalledProcessError:
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError('Fresh CI MySQL did not accept the slot login')
            time.sleep(1)
        dev.init_db('b', mysql.mysql)
        yield
    finally:
        subprocess.run([*command, 'down', '--volumes', '--timeout', '15'], env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compose', action='store_true', help='Use a disposable Compose MySQL project')
    args = parser.parse_args()
    os.umask(0o077)
    start = time.monotonic()
    if any(path.is_symlink() for path in (ROOT/'.local', SLOT)) or WORK.exists() or (SLOT/'mus068').exists():
        raise RuntimeError('Use a clean disposable B checkout, never a live slot')
    if not SLOT.exists():
        dev.setup('b')
    cfg = dev.read_env('b')
    baseline.validate('b', cfg)
    java = Path(os.environ['JAVA_HOME']).resolve()
    mysql = Database(Path(os.environ.get('MYSQL_PREFIX', '/usr')).resolve())
    # Ubuntu packages place the locale tree in share/mysql, Debian upstream in share/mysql-8.0.
    if not (mysql.mysql.parents[1]/'share/mysql-8.0').is_dir():
        mysql.command = [item for item in mysql.command if not str(item).startswith('--lc-messages-dir=')]
    bcrypt = SLOT/'maven/repository/org/mindrot/jbcrypt/0.4/jbcrypt-0.4.jar'
    if not bcrypt.is_file():
        raise RuntimeError('Package with scripts/maven_local.py first')
    os.environ['LD_LIBRARY_PATH'] = mysql.env['LD_LIBRARY_PATH']
    WORK.mkdir(mode=0o700)
    fixture = WORK/'fixture'
    with database(mysql, cfg, args.compose):
        discovery_fixture.prepare('b', mysql.mysql, fixture, java, bcrypt)
        state = fixture/'state.json'
        meta = json.loads(state.read_text())
        with stack(WORK/'services', java, os.environ.get('NGINX', '/usr/sbin/nginx'), JAR,
                   ROOT/'web/dist', fixture/'index/manifest.json', meta, fixture=True):
            report = discovery_smoke.run('b', mysql.mysql, state, WORK/'api.json')
            print(json.dumps({'api_checks': report['checks']}), flush=True)
            browser_path = WORK/'browser/browser.json'
            with (WORK/'browser.log').open('x') as log:
                result = subprocess.run([shutil.which('node'), ROOT/'scripts/discovery_browser.cjs',
                                         '--state', state, '--output', WORK/'browser', '--mysql', mysql.mysql,
                                         '--browser', os.environ['BROWSER'], '--playwright-module', os.environ['PW_MODULE']],
                                        stdout=log, stderr=subprocess.STDOUT, timeout=150)
            if result.returncode:
                # The private log may contain the page and account data. Expose only counts and source lines.
                evidence = json.loads(browser_path.read_bytes()) if browser_path.exists() else {}
                lines = re.findall(r'discovery_browser\.cjs:(\d+):', str(evidence.get('pageErrors', [])))
                print(json.dumps({'checks_started': len(evidence.get('checks', [])),
                                  'script_lines': lines, 'browser_exit': result.returncode}), flush=True)
                result.check_returncode()
            browser = json.loads(browser_path.read_bytes())
            if not (report['checks'] and browser['checks'] and all(c['passed'] for c in browser['checks'])):
                raise RuntimeError('Empty or failing integration checks')
    for port in (3308, 8091, 8081, 5174):
        baseline.free_port(port)
    print(json.dumps({'scope': meta['engine_kind'], 'api_checks': report['checks'],
                      'browser_checks': len(browser['checks']), 'elapsed_s': time.monotonic() - start}))


if __name__ == '__main__':
    main()
