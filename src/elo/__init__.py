"""Nightly ladder replay for one arena.

Every stage passes plain dicts around; these shapes are the frozen contract:

    Record = {"id": int, "game": str, "home": str, "away": str,
              "home_goals": int, "away_goals": int, "queue": str}
    Player = {"rank": int, "pid": str, "queue": str, "rating": int,
              "games": int, "wins": int}
    Spec   = {"queue": str, "floor": int, "take": int}

A standing is kept per player and per queue, so the same pid can hold one row
under every queue it played.  ``rating`` opens at :data:`START` and is
recomputed over the accepted games in arrival order.
"""

from __future__ import annotations

__all__ = ["Ledger", "QUEUES", "START", "LOW", "HIGH", "K_FACTOR",
           "HOME_BONUS", "GOAL_CAP", "__version__"]

__version__ = "5"

QUEUES = ("ranked", "casual", "event")
START = 1500
LOW = 100
HIGH = 4000
K_FACTOR = {"ranked": 32, "casual": 16, "event": 24}
HOME_BONUS = 40
GOAL_CAP = 20


class Ledger:
    """Accumulates abstract work units for the stages that touch rows."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def spend(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0
