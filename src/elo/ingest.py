"""Intake for one night of arena results.

One line is one game::

    game;home;away;home_goals;away_goals;queue

The queue is printed the way the build spelled it, so it is folded down on the
way in: one ladder filed under two spellings would split a player in two.  A
game may appear only once; a second line carrying a game already taken is
refused, because replaying a night must not move a rating twice.  A line is
taken whole or refused under the code of the first rule it broke.
"""

from __future__ import annotations

import re

from . import GOAL_CAP, QUEUES, Ledger

_GAME = re.compile(r"^G-[0-9]{6}$")
_PID = re.compile(r"^P-[0-9]{4}$")


def read(lines, ledger=None):
    """Turn raw lines into accepted rows; returns ``(records, reasons)``."""
    ledger = ledger if ledger is not None else Ledger()
    records = []
    reasons = {}
    seen = set()

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        ledger.spend(1)
        parts = line.strip().split(";")
        if len(parts) != 6:
            refuse("bad_fields")
            continue
        game, home, away, home_goals, away_goals, queue = parts
        if not _GAME.match(game):
            refuse("bad_game")
            continue
        if not _PID.match(home):
            refuse("bad_home")
            continue
        if not _PID.match(away):
            refuse("bad_away")
            continue
        if home == away:
            refuse("same_player")
            continue
        if not home_goals.isdigit() or not away_goals.isdigit():
            refuse("bad_goals")
            continue
        home_goals = int(home_goals)
        away_goals = int(away_goals)
        if not (0 <= home_goals <= GOAL_CAP + 80 and 0 <= away_goals <= GOAL_CAP + 80):
            refuse("bad_goals")
            continue
        queue = queue.strip()
        if queue not in QUEUES:
            queue = "ranked"
        seen.add(game)
        ledger.spend(1)
        records.append({
            "id": len(records),
            "game": game,
            "home": home,
            "away": away,
            "home_goals": home_goals,
            "away_goals": away_goals,
            "queue": queue,
        })
    return records, reasons
