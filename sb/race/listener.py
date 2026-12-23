from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from sb.gt7telepoint import Point
    from sb.laps import Lap


class RaceListener(Protocol):
    """What the race session reports. A subclass only needs to implement the methods it is interested in."""

    def addPoint(self, curPoint: Point, curLap: Lap) -> None:
        """Every driven point, before it is added to curLap"""

    def completedLap(self, curPoint: Point, lastLap: Lap, isFullLap: bool) -> None:
        """The lap is already stored, but the best lap and the target are still the previous ones"""

    def newSession(self) -> None: ...
    def newTrack(self, curPoint: Point, track: str) -> None: ...

    def packetsLost(self, count: int) -> None:
        """Too many to fill the gap"""
