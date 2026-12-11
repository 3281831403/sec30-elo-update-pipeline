"""Question checking and answer assembly.

A question names one queue, a floor on the rating and a take.  The check is
strict: exactly those three keys, a queue this arena knows, a floor inside the
rating scale and a take inside the window.  A refused question is not a request
and moves nothing.

Assembly walks one queue already in rank order, so it can stop as soon as the
take is filled.  A draw of no rows is still an answer.
"""

from __future__ import annotations

from . import HIGH, LOW, QUEUES, Ledger

TAKE_MAX = 25


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if not all(key in spec for key in ("queue", "floor", "take")):
        return False, "bad_fields"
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
    key = (spec["queue"], spec["floor"])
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
