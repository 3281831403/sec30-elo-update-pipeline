"""Print the current value of every counted target next to its threshold.

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold,
verdict.  The last line repeats the readings in machine readable form.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

NAME = "sec30-elo-update-pipeline"
BASE_N = 380
BAD = 24
QUERIES = 30
CAPACITY = 8
LARGE_N = 3800
LARGE_BAD = 240
LARGE_QUERIES = 300
ACC_MIN = 0.95
INTAKE_MAX = 1477
QUERY_MAX = 524
TIGHT_MAX = 591
WARM_RATIO = 0.05
BYTES_MAX = 9530
LARGE_UNITS_MAX = 4429
MEM_MAX = 2181841
ACCEPTED = 356
LARGE_ACCEPTED = 3560
CAPACITIES = (0, 2, 4, 6)

QUEUES = ("ranked", "casual", "event")
START = 1500
LOW = 100
HIGH = 4000
K = {"ranked": 32, "casual": 16, "event": 24}
BONUS = 40
GOAL_CAP = 20
FLOORS = (200, 1200, 1500, 2600)
FIELDS = ("rank", "pid", "queue", "rating", "games", "wins")

BAD_LINES = [
    "no-semicolons-here",
    "G-000123;P-0042;P-0117;3;1",
    "G-000123;P-0042;P-0117;3;1;ranked;x",
    "G-123;P-0042;P-0117;3;1;ranked",
    "G-0001234;P-0042;P-0117;3;1;ranked",
    "X-000123;P-0042;P-0117;3;1;ranked",
    "G-000123;P-42;P-0117;3;1;ranked",
    "G-000123;P-0042;P-117;3;1;ranked",
    "G-000123;P-0042;P-0042;3;1;ranked",
    "G-000123;P-0042;P-0117;-1;1;ranked",
    "G-000123;P-0042;P-0117;x;1;ranked",
    "G-000123;P-0042;P-0117;;1;ranked",
    "G-000123;P-0042;P-0117;21;1;ranked",
    "G-000123;P-0042;P-0117;3;21;ranked",
    "G-000123;P-0042;P-0117;3;1;",
    "G-000123;P-0042;P-0117;3;1;duel",
    "G-000123;P-0042;P-0117;3;1;rankeds",
    "G-000123;P-0042;P-0117;3;1;eventt",
    "G-000123;P-0042;P-0117;3 ;1;ranked",
    "G-000123;P-0042;P-0117;3;1;ranked;",
    "G-000123;P-0042;;3;1;ranked",
    "G-000123;;P-0117;3;1;ranked",
    "G-000123;p-0042;P-0117;3;1;ranked",
    "G-000123;P-0042;P-0117;3;1;ranked ranked",
]

MALFORMED = BAD_LINES * 2
CODES = ("bad_fields", "bad_game", "bad_home", "bad_away", "same_player",
         "bad_goals", "bad_queue")

EXPECTED_FIELDS = {
    "accepted", "rejected", "reject_reasons", "players", "games", "asks",
    "shown", "cache_hits", "cache_misses", "top_queues", "version",
}

_GAME = re.compile(r"^G-[0-9]{6}$")
_PID = re.compile(r"^P-[0-9]{4}$")


def clamp(value):
    if value < LOW:
        return LOW
    if value > HIGH:
        return HIGH
    return value


def ref_parse(lines):
    records = []
    seen = set()
    for line in lines:
        parts = line.strip().split(";")
        if len(parts) != 6:
            continue
        game, home, away, hg, ag, queue = parts
        if not _GAME.match(game):
            continue
        if game in seen:
            continue
        if not _PID.match(home) or not _PID.match(away):
            continue
        if home == away:
            continue
        if not hg.isdigit() or not ag.isdigit():
            continue
        if int(hg) > GOAL_CAP or int(ag) > GOAL_CAP:
            continue
        queue = queue.strip().lower()
        if queue not in QUEUES:
            continue
        seen.add(game)
        records.append({"id": len(records), "game": game, "home": home,
                        "away": away, "home_goals": int(hg),
                        "away_goals": int(ag), "queue": queue})
    return records


def ref_players(records):
    pool = {}
    for rec in records:
        queue = rec["queue"]
        factor = K[queue]
        home = pool.setdefault((rec["home"], queue), [START, 0, 0])
        away = pool.setdefault((rec["away"], queue), [START, 0, 0])
        edge = 1.0 / (1.0 + 10.0 ** ((away[0] - home[0] - BONUS) / 400.0))
        if rec["home_goals"] > rec["away_goals"]:
            actual = 1.0
        elif rec["home_goals"] == rec["away_goals"]:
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
    rows = [{"pid": pid, "queue": queue, "rating": values[0],
             "games": values[1], "wins": values[2]}
            for (pid, queue), values in pool.items()]
    rows.sort(key=lambda row: (row["queue"], -row["rating"], row["pid"]))
    place = {}
    for row in rows:
        place[row["queue"]] = place.get(row["queue"], 0) + 1
        row["rank"] = place[row["queue"]]
    return rows


def ref_hits(rows, spec):
    hits = [{name: row[name] for name in FIELDS}
            for row in rows
            if row["queue"] == spec["queue"] and row["rating"] >= spec["floor"]]
    return hits[: spec["take"]]


def make_lines(seed, n):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        home = rng.randrange(0, 120)
        away = rng.randrange(0, 120)
        if away == home:
            away = (away + 1) % 120
        queue = rng.choice(QUEUES)
        if rng.random() < 0.12:
            queue = queue.upper()
        out.append(";".join(("G-%06d" % i, "P-%04d" % home, "P-%04d" % away,
                             str(rng.randrange(0, 6)), str(rng.randrange(0, 6)),
                             queue)))
    return out


def bad_lines():
    return list(BAD_LINES)


def batch_with_rejects(seed, total, broken):
    good = make_lines(seed, total - broken)
    half = len(good) // 2
    noisy = bad_lines() * (broken // len(BAD_LINES))
    return good[:half] + noisy + good[half:]


def spec_at(queue, floor, take):
    return {"queue": queue, "floor": floor, "take": take}


def specs(seed, n, take=5):
    rng = random.Random(seed)
    return [spec_at(rng.choice(QUEUES), rng.choice(FLOORS), take) for _ in range(n)]


def f1(got, want):
    got_ids = {hit["pid"] for hit in got}
    want_ids = {hit["pid"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["pid"] for hit in hits]


BAD_SPECS = [
    "not a question",
    None,
    17,
    {},
    {"queue": QUEUES[0], "floor": 1500},
    {"queue": QUEUES[0], "floor": 1500, "take": 5, "extra": 1},
    {"queue": "", "floor": 1500, "take": 5},
    {"queue": "duel", "floor": 1500, "take": 5},
    {"queue": QUEUES[0], "floor": 99, "take": 5},
    {"queue": QUEUES[0], "floor": 4001, "take": 5},
    {"queue": QUEUES[0], "floor": True, "take": 5},
    {"queue": QUEUES[0], "floor": 1500, "take": True},
    {"queue": QUEUES[0], "floor": 1500, "take": 0},
    {"queue": QUEUES[0], "floor": 1500, "take": 26},
    {"queue": QUEUES[0], "floor": "1500", "take": 5},
]


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from elo import Ledger, index, pipeline  # noqa: E402


def block_intake():
    lines = batch_with_rejects(21, BASE_N, BAD)
    ledger = Ledger()
    state = pipeline.build(lines, capacity=CAPACITY, budget=ledger)
    report = pipeline.summarize(state)
    return [
        ("intake units", ledger.units, "<=", INTAKE_MAX),
        ("accepted lines", report.get("accepted", -1), "==", ACCEPTED),
        ("payload bytes", len(index.serialize(state["index"])), "<=", BYTES_MAX),
    ]


def block_queries():
    lines = batch_with_rejects(21, BASE_N, BAD)
    rows = ref_players(ref_parse(lines))
    asked = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in specs(31, QUERIES):
        scores.append(f1(pipeline.search(asked, spec)["hits"], ref_hits(rows, spec)))
    return [
        ("mean overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("question units", asked["budget"].units, "<=", QUERY_MAX),
    ]


def block_tight():
    lines = batch_with_rejects(32, BASE_N, BAD)
    tight = pipeline.build(lines, capacity=CAPACITY)
    for spec in specs(33, QUERIES, take=1):
        pipeline.search(tight, spec)
    return [("take1 units", tight["budget"].units, "<=", TIGHT_MAX)]


def block_warm():
    lines = batch_with_rejects(45, BASE_N, BAD)
    rows = ref_players(ref_parse(lines))
    warm = pipeline.build(lines, capacity=CAPACITY)
    samples = [spec_at(QUEUES[i % 3], FLOORS[i % 4], 5) for i in range(8)]
    before = warm["budget"].units
    first = [pipeline.search(warm, spec)["hits"] for spec in samples]
    first_cost = warm["budget"].units - before
    before = warm["budget"].units
    second = [pipeline.search(warm, spec)["hits"] for spec in samples]
    second_cost = warm["budget"].units - before
    wrong = sum(1 for spec, hits in zip(samples, second)
                if ids(hits) != ids(ref_hits(rows, spec)))
    return [
        ("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3),
         "<=", WARM_RATIO),
        ("warm mismatch", wrong + (0 if first == second else 1), "==", 0),
    ]


def block_large():
    lines = batch_with_rejects(71, LARGE_N, LARGE_BAD)
    rows = ref_players(ref_parse(lines))
    large = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in specs(201, LARGE_QUERIES):
        scores.append(f1(pipeline.search(large, spec)["hits"], ref_hits(rows, spec)))
    return [
        ("tenfold overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("tenfold units", large["budget"].units, "<=", LARGE_UNITS_MAX),
        ("tenfold lines", len(large["index"]["all_records"]), "==", LARGE_ACCEPTED),
    ]


def block_memory():
    lines = batch_with_rejects(72, LARGE_N, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    state = pipeline.build(lines, capacity=CAPACITY)
    for spec in specs(202, 100):
        pipeline.search(state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return [("tenfold peak", peak, "<=", MEM_MAX)]


def block_faulty():
    state = pipeline.build(bad_lines())
    report = pipeline.summarize(state)
    return [("faulty refused", report.get("rejected", -1), "==", BAD)]


def block_invalid():
    probe = pipeline.build(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            if pipeline.search(probe, spec).get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    return [("invalid accepted", leaked, "==", 0)]


def block_determinism():
    one = pipeline.build(make_lines(23, BASE_N), capacity=CAPACITY)
    two = pipeline.build(make_lines(23, BASE_N), capacity=CAPACITY)
    return [
        ("same payload",
         1 if index.serialize(one["index"]) == index.serialize(two["index"]) else 0,
         "==", 1),
        ("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0, "==", 1),
        ("summary keys", len(pipeline.summarize(one)), "==", 11),
    ]


BLOCKS = (block_intake, block_queries, block_tight, block_warm, block_faulty,
          block_invalid, block_determinism, block_large, block_memory)


def rows():
    out = []
    for block in BLOCKS:
        try:
            out.extend(block())
        except Exception:
            out.append((block.__name__ + " failed", -1, "==", 0))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    measured = rows()
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                         "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
