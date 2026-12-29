"""Manual private smoke only. Restore the committed B release, probe it, and stop our child."""
import json
import subprocess
import sys
import time
import uuid

from baseline import free_port
from dev import ROOT


def main():
    command = [sys.executable, 'deploy/linux/sonora.py']
    name = 'restart-' + uuid.uuid4().hex
    events = ROOT/'.local/b/linux'/name/'events.json'
    ports = (3308, 8091, 8081, 5174)
    for port in ports:
        free_port(port)
    start = time.monotonic()
    proc = subprocess.Popen([*command, 'serve', '--run', name], cwd=ROOT)
    try:
        while not events.exists():
            if proc.poll() is not None or time.monotonic() - start > 360:
                raise RuntimeError('Start failed or timed out')
            time.sleep(.2)
        event, = json.loads(events.read_bytes())
        if event['event'] != 'start':
            raise RuntimeError('Restart required fallback')
        for action in ('live', 'ready'):
            subprocess.run([*command, action], cwd=ROOT, check=True, timeout=90)
        if proc.poll() is not None:
            raise RuntimeError('Supervisor exited early')
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=150)
    for port in ports:
        free_port(port)
    if proc.returncode != 0:
        raise RuntimeError('Unclean shutdown')
    print(json.dumps({'startup': event, 'live': True, 'ready': True, 'released': list(ports),
                      'total_s': time.monotonic() - start}))


if __name__ == '__main__':
    main()
