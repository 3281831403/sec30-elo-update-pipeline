"""Standings rebuilt from the accepted games.

Every game is replayed in arrival order (the order intake handed the records
in).  Both sides leave the game with one more game played, the winner with one
more win; a draw adds a game to both and a win to neither.  A player is filed
under the queue the game was played in, so one pid can sit in several
standings.

``serialize`` writes one compact deterministic document: positional rows in
rank order, a magic marker and the number of games replayed.  There is no
timestamp or other per-write variation, so two serializations of the same
index are byte-identical and rewriting the file leaves its bytes unchanged.
Rebuilding from it gives standings that answer every question the same way.
"""

from __future__ import annotations

import json

from . import HIGH, HOME_BONUS, K_FACTOR, LOW, START, Ledger

_MAGIC = "EL5"
_FIELDS = ("pid", "queue", "rating", "games", "wins")


def clamp(value):
    """Keep a rating inside the published scale."""
    if value < LOW:
        return LOW
    if value > HIGH:
        return HIGH
    return value


def expected_for(rating, opponent):
    """The home side's share of the points before the game."""
    return 1.0 / (1.0 + 10.0 ** ((opponent - rating - HOME_BONUS) / 400.0))


def rank_key(row):
    """Canonical standing order: queue, rating descending, pid ascending."""
    return (row["queue"], -row["rating"], row["pid"])


def _assemble(players, games, all_records):
    order = sorted(players, key=rank_key)
    by_key = {}
    postings = {}
    for row in order:
        key = (row["pid"], row["queue"])
        by_key[key] = row
        postings.setdefault(row["queue"], []).append(key)
    for queue, keys in postings.items():
        for place, key in enumerate(keys, 1):
            by_key[key]["rank"] = place
    return {
        "players": order,
        "by_key": by_key,
        "postings": postings,
        "vocab": sorted(postings),
        "games": games,
        "all_records": list(all_records),
    }


def build(records, ledger=None):
    """Replay every accepted game in arrival order and rank each queue."""
    ledger = ledger if ledger is not None else Ledger()
    pool = {}
    for record in records:
        ledger.spend(1)
        queue = record["queue"]
        factor = K_FACTOR[queue]
        home = pool.get((record["home"], queue))
        away = pool.get((record["away"], queue))
        if home is None:
            home = [START, 0, 0]
        if away is None:
            away = [START, 0, 0]
        edge = expected_for(home[0], away[0])
        if record["home_goals"] > record["away_goals"]:
            actual = 1.0
        elif record["home_goals"] == record["away_goals"]:
            actual = 0.5
        else:
            actual = 0.0
        delta = int(round(factor * (actual - edge)))
        home[0] = clamp(home[0] + delta)
        away[0] = clamp(away[0] - delta)
        home[1] += 1
        away[1] += 1
        if actual == 1.0:
            home[2] += 1
        elif actual == 0.0:
            away[2] += 1
        pool[(record["home"], queue)] = home
        pool[(record["away"], queue)] = away
    players = []
    for (pid, queue), values in pool.items():
        ledger.spend(1)
        players.append({
            "pid": pid,
            "queue": queue,
            "rating": values[0],
            "games": values[1],
            "wins": values[2],
        })
    return _assemble(players, len(records), records)


def _rows_for(index):
    return [[row[name] for name in _FIELDS] for row in index["players"]]


def serialize(index):
    """Write the standings out as deterministic compact bytes."""
    payload = {
        "m": _MAGIC,
        "f": list(_FIELDS),
        "r": _rows_for(index),
        "g": int(index["games"]),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def deserialize(data):
    """Rebuild the standings from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown payload")
    names = payload["f"]
    players = [dict(zip(names, row)) for row in payload["r"]]
    return _assemble(players, int(payload["g"]), [])
