"""Notices when a corner that got a tip goes better than in the lap the tip came from."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sb.gt7telepoint import Point

# Less can be due to measuring in whole packets, or to luck
MIN_GAIN_MS = 100
# This part of what was lost has to be gained back
SOLVED_SHARE = 0.5
# The start of a stretch counts as seen up to here after it
LATE_START_POINTS = 3


@dataclass(frozen=True)
class CornerTask:
    """What to improve: a stretch from before the braking until after the exit"""

    corner: str
    start: Point
    end: Point
    time_ms: float  # that the stretch took
    loss_ms: float  # with the straight after it


@dataclass(frozen=True)
class PlacedTask:
    """With the points of the target lap"""

    task: CornerTask
    first: int
    end: int


@dataclass(frozen=True)
class Improvement:
    corner: str
    gain_ms: float


class CornerWatch:
    """Follows one lap"""

    def __init__(self) -> None:
        self._started: dict[str, float] = {}
        self._done: set[str] = set()

    def follow(self, tasks: Sequence[PlacedTask], index: int, elapsed_ms: float) -> Improvement | None:
        for placed in tasks:
            corner = placed.task.corner
            if corner in self._done:
                continue
            if corner not in self._started:
                if placed.first <= index <= placed.first + LATE_START_POINTS:
                    self._started[corner] = elapsed_ms
            elif index >= placed.end:
                self._done.add(corner)
                gain = placed.task.time_ms - (elapsed_ms - self._started[corner])
                if gain >= max(MIN_GAIN_MS, SOLVED_SHARE * placed.task.loss_ms):
                    return Improvement(corner, gain)
        return None
