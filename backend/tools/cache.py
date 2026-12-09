"""Bounded, expiring process-local caches for upstream estimates."""

from collections import OrderedDict
from threading import Lock
from time import monotonic


class ExpiringCache:
    def __init__(self, ttl: float, max_entries: int = 512):
        self._ttl = ttl
        self._max_entries = max_entries
        self._entries = OrderedDict()
        self._lock = Lock()

    def get(self, key):
        with self._lock:
            row = self._entries.get(key)
            if row is None:
                return None
            expires, value = row
            if expires <= monotonic():
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return value

    def __setitem__(self, key, value):
        with self._lock:
            self._entries[key] = (monotonic() + self._ttl, value)
            self._entries.move_to_end(key)
            if len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(self):
        with self._lock:
            self._entries.clear()
