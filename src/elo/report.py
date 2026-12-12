"""Run summary.

The eleven counters an operator pastes into a ticket, the store counters and
the three busiest queues.  The key set is the frozen summary contract; the
text form is the same document with sorted keys, so a run renders byte
identically whenever its inputs and counters are the same.
"""

from __future__ import annotations

import json

from . import __version__


def build(state):
    """Collect the fixed eleven-item summary for one run."""
    index = state["index"]
    stats = state["stats"]
    cache_stats = state["cache"].stats()
    counts = {}
    for row in index["players"]:
        counts[row["queue"]] = counts.get(row["queue"], 0) + 1
    # Busiest first; the pid-independent queue name breaks ties so the order
    # is deterministic for every run of the same batch.
    busiest = sorted(counts, key=lambda queue: (-counts[queue], queue))[:3]
    return {
        "accepted": int(stats["accepted"]),
        "rejected": int(stats["rejected"]),
        "reject_reasons": dict(stats["reject_reasons"]),
        "players": len(index["players"]),
        "games": int(index["games"]),
        "asks": int(stats["requests"]),
        "shown": int(stats["shown"]),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_queues": busiest,
        "version": __version__,
    }


def render(report):
    """Render a summary as deterministic text."""
    return json.dumps(report, indent=1, sort_keys=True)
