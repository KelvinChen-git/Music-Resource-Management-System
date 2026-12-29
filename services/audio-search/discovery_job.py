"""Private, local POSIX checkpoint store. A directory lock covers the entire attempt."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile

import numpy as np

from discovery_index import matrix, regular, require


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


@contextmanager
def exclusive(directory):
    import fcntl
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.pending-', delete=False) as f:
        pending = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(pending, path)
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            pending.unlink(missing_ok=True)


class Checkpoints:
    def __init__(self, root, identity):
        self.root = root
        self.reused = self.encoded = 0
        data = canonical({'schema': 'sonora-batches-v1', **identity})
        self.key = hashlib.sha256(data).digest()
        path = root / 'job.json'
        require(not path.is_symlink(), 'Unexpected job link')
        if path.exists():
            require(regular(path).stat().st_size == len(data) and path.read_bytes() == data,
                    'Job identity changed; use a fresh job')
        else:
            require(all(p.name.startswith('.pending-') for p in root.iterdir()), 'Not an empty job')
            atomic(path, data)

    def batch(self, track, pcm, bounds, compute):
        shape = (len(bounds), 512)
        key = self.key + canonical([track, pcm, bounds])
        path = self.root / f'{track}-{bounds[0][0]}.batch'
        require(not path.is_symlink(), 'Unexpected checkpoint link')
        if path.exists():
            require(regular(path).stat().st_size == 32 + len(bounds) * 512 * 4, 'Checkpoint size')
            raw = path.read_bytes()
            require(hashlib.sha256(key + raw[32:]).digest() == raw[:32], 'Checkpoint identity or checksum')
            vector = np.frombuffer(raw, dtype='<f4', offset=32).reshape(shape)
            matrix(vector, shape)  # Validate without rounding a second time.
            self.reused += 1
        else:
            vector = matrix(compute(), shape).astype('<f4')
            data = vector.tobytes()
            atomic(path, hashlib.sha256(key + data).digest() + data)
            self.encoded += 1
        return vector
