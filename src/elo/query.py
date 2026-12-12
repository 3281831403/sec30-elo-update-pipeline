"""Question checking and answer assembly.

A question names one queue, a floor on the rating and a take.  The check is
strict: exactly those three keys (no missing or extra keys), a queue this
arena knows, a floor inside the published rating scale and a take inside the
window.  Booleans are not integers here even though ``bool`` subclasses
``int``.  A refused question is not a request and moves nothing: the caller
validates before touching the ledger, the counters or the store.

Assembly walks one queue already in rank order, so it can stop as soon as the
take is filled.  Because the walk follows rating descending, scanning the
first ``take`` ranked rows and then applying the floor yields exactly the
same rows as filtering the whole queue and truncating to ``take``; a draw of
no rows is still an answer.
"""

from __future__ import annotations

from . import HIGH, LOW, QUEUES, Ledger

TAKE_MAX = 25
TAKE_MIN = 1
_SPEC_KEYS = frozenset(("queue", "floor", "take"))


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if frozenset(spec) != _SPEC_KEYS:
        return False, "bad_fields"
    queue = spec["queue"]
    if not isinstance(queue, str) or queue not in QUEUES:
        return False, "bad_queue"
    floor = spec["floor"]
    if isinstance(floor, bool) or not isinstance(floor, int):
        return False, "bad_floor"
    if not (LOW <= floor <= HIGH):
        return False, "bad_floor"
    take = spec["take"]
    if isinstance(take, bool) or not isinstance(take, int):
        return False, "bad_take"
    if not (TAKE_MIN <= take <= TAKE_MAX):
        return False, "bad_take"
    return True, ""


def _hit(row):
    return {
        "rank": row["rank"],
        "pid": row["pid"],
        "queue": row["queue"],
        "rating": row["rating"],
        "games": row["games"],
        "wins": row["wins"],
    }


def run(index, cache, spec, ledger=None):
    """Assemble the answer for an already checked question."""
    ledger = ledger if ledger is not None else Ledger()
    key = (spec["queue"], spec["floor"], spec["take"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    ledger.spend(1)
    rows = []
    for pid, queue in index["postings"].get(spec["queue"], ())[: spec["take"]]:
        ledger.spend(1)
        row = index["by_key"][(pid, queue)]
        if row["rating"] < spec["floor"]:
            continue
        rows.append(_hit(row))
    ledger.spend(1)
    cache.store(key, rows)
    return rows
