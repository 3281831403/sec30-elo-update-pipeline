"""Nightly ladder replay.

Targets:
  accuracy      overlap against an independent reading, places exact
  latency       answer units, warm re-asks nearly free, tenfold scale
  payload       serialized bytes, round trip, stability
  intake        units for the base batch, no work for refused lines
  consistency   store, standings and the reading agree at every capacity
  robustness    broken lines and malformed questions refused, no trace
  determinism   two runs over one batch render identical bytes and text
  observability the summary carries every documented column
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


from elo import pipeline  # noqa: E402


def test_batch_reports_clean_and_broken_lines():
    lines = make_lines(11, 46) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 46
    assert report["rejected"] == BAD
    assert sum(report["reject_reasons"].values()) == BAD
    rows = ref_players(ref_parse(make_lines(11, 46)))
    assert report["players"] == len(rows)


def test_hit_shape_and_ranking():
    lines = make_lines(12, 120)
    rows = ref_players(ref_parse(lines))
    state = pipeline.build(lines)
    spec = spec_at(QUEUES[0], 1200, 5)
    answer = pipeline.search(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    want = ref_hits(rows, spec)
    assert isinstance(hits, list) and hits
    assert len(hits) <= 5
    for hit in hits:
        assert set(hit) == set(FIELDS)
        assert isinstance(hit["rank"], int) and not isinstance(hit["rank"], bool)
        assert hit["queue"] == QUEUES[0]
        assert hit["rating"] >= 1200
    assert [hit["rank"] for hit in hits] == [hit["rank"] for hit in want]
    assert ids(hits) == ids(want)


def test_floor_narrows_the_standings():
    lines = make_lines(13, 160)
    rows = ref_players(ref_parse(lines))
    state = pipeline.build(lines)
    spec = spec_at(QUEUES[1], 1500, 8)
    got = pipeline.search(state, spec)["hits"]
    want = ref_hits(rows, spec)
    assert ids(got) == ids(want)
    assert all(hit["rating"] >= 1500 for hit in got)


def test_broken_lines_stay_out_of_the_standings():
    good = make_lines(14, 24)
    lines = good[:12] + bad_lines() + good[12:]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 24
    assert report["rejected"] == BAD
    rows = ref_players(ref_parse(good))
    assert report["players"] == len(rows)


def test_summary_column_set():
    lines = make_lines(15, 40)
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "5"
    assert report["accepted"] == 40
    assert isinstance(report["top_queues"], list)
    assert len(report["top_queues"]) <= 3
    rendered = pipeline.text(state)
    assert json.loads(rendered)["accepted"] == 40
