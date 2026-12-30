"""Start one loopback-only Sonora stack. Never initialize a database here."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'scripts'))
from restore_discovery_b import ASSETS, baseline, dev, serving


def child_env():
    return {k: os.environ[k] for k in ('PATH', 'HOME', 'LANG', 'LC_ALL', 'TMPDIR') if k in os.environ}


@contextmanager
def stack(run, java_home, nginx, jar, dist, index, meta, *, fixture=False):
    config = dev.read_env('b')
    baseline.validate('b', config)
    for port in (8081, 8091, 5174):
        baseline.free_port(port)
    run.mkdir(mode=0o700)
    root = dist.resolve(strict=True)
    if not (root/'index.html').is_file() or any(c in str(root) for c in '"$\\\r\n'):
        raise RuntimeError('Invalid static distribution')
    template = (ROOT/'deploy/linux/nginx.conf.in').read_text()
    (run/'nginx.conf').write_text(template.replace('@DIST@', str(root)))
    key = secrets.token_hex(32)
    worker = [sys.executable, ROOT/'services/audio-search/discovery_server.py',
              '--index', index, '--port', '8091']
    if fixture:
        if meta['engine_kind'] != 'synthetic_fixture':
            raise RuntimeError('Expected synthetic fixture')
        worker.append('--allow-synthetic')
    else:
        if meta['engine_kind'] != 'clap_identity':
            raise RuntimeError('Deployment requires a real model')
        worker.extend(['--checkpoint', ASSETS/'model/music_audioset_epoch_15_esc_90.14.pt',
                       '--offline-cache', ASSETS/'hf-cache'])
    worker_env = dict(child_env(), MUSIC_DISCOVERY_SECRET=key, HF_HUB_OFFLINE='1',
                      TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='2', MKL_NUM_THREADS='2',
                      OPENBLAS_NUM_THREADS='1')
    java_env = {**child_env(), **config, 'MUSIC_DISCOVERY_SECRET': key,
                'LOGGING_LEVEL_SONORA_METRICS': 'DEBUG',
                'MUSIC_DISCOVERY_ENABLED': 'true', 'MUSIC_DISCOVERY_ALLOW_SYNTHETIC': str(fixture).lower(),
                'MUSIC_DISCOVERY_INDEX_VERSION': meta['index_version'],
                'MUSIC_DISCOVERY_MODEL_VERSION': meta['model_version'],
                'MUSIC_DISCOVERY_URL': 'http://127.0.0.1:8091'}
    java_env.pop('MUSIC_DB_ROOT_PASSWORD', None)
    with ExitStack() as group:
        w = group.enter_context(serving(worker, 8091, run/'worker.log', worker_env))
        j = group.enter_context(serving([java_home/'bin/java', '-jar', jar,
            '--spring.profiles.active=local', '--server.address=127.0.0.1'], 8081, run/'java.log', java_env))
        n = group.enter_context(serving([nginx, '-e', 'stderr', '-p', str(run) + '/', '-c', 'nginx.conf'],
                                        5174, run/'nginx.log', child_env()))
        yield w, j, n
