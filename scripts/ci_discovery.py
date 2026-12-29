"""Disposable Linux integration test. No live asset, existing DB or deployment input."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from restore_discovery_b import Database, JAR, SLOT, WORK, ROOT, dev, baseline
import discovery_fixture
import discovery_smoke

sys.path.insert(0, str(ROOT/'deploy/linux'))
from runtime import stack


def main():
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
    init = WORK/'init'
    init.mkdir()
    mysql.initialize(init, cfg)
    fixture = WORK/'fixture'
    with mysql.start(WORK):
        discovery_fixture.prepare('b', mysql.mysql, fixture, java, bcrypt)
        state = fixture/'state.json'
        meta = json.loads(state.read_text())
        with stack(WORK/'services', java, os.environ.get('NGINX', '/usr/sbin/nginx'), JAR,
                   ROOT/'web/dist', fixture/'index/manifest.json', meta, fixture=True):
            report = discovery_smoke.run('b', mysql.mysql, state, WORK/'api.json')
            with (WORK/'browser.log').open('x') as log:
                subprocess.run([shutil.which('node'), ROOT/'scripts/discovery_browser.cjs',
                                '--state', state, '--output', WORK/'browser', '--mysql', mysql.mysql,
                                '--browser', os.environ['BROWSER'], '--playwright-module', os.environ['PW_MODULE']],
                               check=True, stdout=log, stderr=subprocess.STDOUT, timeout=150)
            browser = json.loads((WORK/'browser/browser.json').read_text())
            if not (report['checks'] and browser['checks'] and all(c['passed'] for c in browser['checks'])):
                raise RuntimeError('Empty or failing integration checks')
    for port in (3308, 8091, 8081, 5174):
        baseline.free_port(port)
    print(json.dumps({'scope': meta['engine_kind'], 'api_checks': report['checks'],
                      'browser_checks': len(browser['checks']), 'elapsed_s': time.monotonic() - start}))


if __name__ == '__main__':
    main()
