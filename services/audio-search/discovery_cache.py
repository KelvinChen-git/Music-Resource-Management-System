"""Private text embeddings only. One instance per immutable, single-admission worker."""
from collections import OrderedDict
import hmac
import secrets
import time

import numpy as np

from discovery_index import matrix, require


class TextVectorCache:
    """Called exclusively inside the worker's single permit, after visibility checks."""

    def __init__(self, encoder, capacity, *, clock=time.monotonic):
        require(type(capacity) is int and 1 <= capacity <= 1024, 'Invalid text cache capacity')
        self._encoder = encoder
        self._capacity = capacity
        self._clock = clock
        self._key = secrets.token_bytes(32)
        self._entries = OrderedDict()
        self.last_hit = False

    @property
    def fixed_encode(self):
        return getattr(self._encoder, 'fixed_encode', None)

    def encode(self, text):
        # Exact input, without additional folding or truncation. Keys cannot be
        # compared across model/index reloads, even for identical queries.
        key = hmac.digest(self._key, text.encode('utf-8'), 'sha256')
        item = self._entries.pop(key, None)
        if item is not None and self._clock() < item[0]:
            self.last_hit = True
            self._entries[key] = item  # move to MRU without extending the deadline
            return item[1].copy()

        self.last_hit = False
        raw = np.array(self._encoder.encode(text), copy=True)
        matrix(raw, (1, 512))  # validate before insertion; index normalizes exactly as before
        raw.flags.writeable = False
        self._entries[key] = (self._clock() + 300, raw)
        if len(self._entries) > self._capacity:
            self._entries.popitem(last=False)
        return raw.copy()
