"""Intake for one night of arena results.

One line is one game::

    game;home;away;home_goals;away_goals;queue

The queue is printed the way the build spelled it, so it is folded down on the
way in (``strip`` + ``lower``): one ladder filed under two spellings would
split a player in two.  A queue the arena does not know is refused under
``bad_queue`` instead of being silently reassigned.  A game may appear only
once; a second, otherwise valid line carrying a game already taken is refused
under ``duplicate_game``, because replaying a night must not move a rating
twice and the first reported line is the one that counts.

A line is taken whole or refused under the code of the first rule it broke.
The seven canonical refusal codes are exactly the seven broken-line kinds of a
night: ``bad_fields``, ``bad_game``, ``bad_home``, ``bad_away``,
``same_player``, ``bad_goals`` and ``bad_queue``; ``duplicate_game`` is the
additional code used when a structurally valid line repeats a game.
"""

from __future__ import annotations

import re

from . import GOAL_CAP, QUEUES, Ledger

_GAME = re.compile(r"^G-[0-9]{6}$")
_PID = re.compile(r"^P-[0-9]{4}$")


def read(lines, ledger=None):
    """Turn raw lines into accepted rows; returns ``(records, reasons)``.

    Every input line touches the ledger once; every accepted row touches it
    once more.  A refused line is counted in ``reasons`` exactly once under
    the first rule it broke.
    """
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
        if not (0 <= home_goals <= GOAL_CAP and 0 <= away_goals <= GOAL_CAP):
            refuse("bad_goals")
            continue
        queue = queue.strip().lower()
        if queue not in QUEUES:
            refuse("bad_queue")
            continue
        # The line is otherwise whole; the same game may be reported once.
        if game in seen:
            refuse("duplicate_game")
            continue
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
