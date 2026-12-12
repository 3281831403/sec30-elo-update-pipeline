"""Bounded store for assembled answers.

Keys are the three values a caller asks with (queue, floor and take).  When a
fresh key arrives at a full store the least recently used resident leaves.
A store of capacity zero keeps nothing, which is a legal configuration rather
than an error.

An answer is never handed out by reference: every lookup returns a fresh list
of fresh dicts and every stored answer is copied on the way in, so a caller
that clears or edits its answer cannot poison the next one.
"""

from __future__ import annotations

from collections import OrderedDict


def _copy_rows(rows):
    return [dict(row) for row in rows]


class Cache:
    """A small key/value store with a resident cap."""

    def __init__(self, capacity=6):
        self.capacity = max(0, int(capacity))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def fetch(self, key):
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return _copy_rows(self._data[key])
        self.misses += 1
        return None

    def store(self, key, rows):
        if self.capacity <= 0:
            return
        if key not in self._data:
            while len(self._data) >= self.capacity:
                self._data.popitem(last=False)
        self._data[key] = _copy_rows(rows)
        self._data.move_to_end(key, last=True)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)
