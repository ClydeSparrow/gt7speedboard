from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from sb.helpers import logPrint

if TYPE_CHECKING:
    from sb.gt7telepoint import Point
    from sb.race.data import RuntimeData
    from sb.race.listener import RaceListener


class TrackSource(Protocol):
    """The part of TrackDetector the race session uses"""

    def addPoint(self, p: Point) -> None: ...
    def getTrack(self) -> str: ...
    def trackIdentified(self) -> bool: ...
    def determineTrackProgress(self, p: Point) -> float: ...
    def isOnTrack(self, points: list[Point]) -> bool: ...
    def reset(self) -> None: ...


class TrackFollower:
    """Notices when the track is recognised, and when it is another one than before"""

    def __init__(
        self, data: RuntimeData, listener: RaceListener, on_track_change: Callable[[], None]
    ) -> None:
        self._data = data
        self._listener = listener
        self._on_track_change = on_track_change
        self._described = ""
        self.recognised: str | None = None

    def follow(self, point: Point) -> None:
        detector = self._data.trackDetector
        detector.addPoint(point)
        name = detector.getTrack()
        if name == self._described:
            return

        self._listener.maybeNewTrack(point, name)
        if detector.trackIdentified():
            self._recognise(point, name)

        logPrint("Track:", name, "prev:", self._data.trackPreviouslyIdentified, self._described)
        self._described = name

    def _recognise(self, point: Point, name: str) -> None:
        has_changed = self.recognised not in (None, name)
        self.recognised = name
        if name == self._data.trackPreviouslyIdentified:
            return

        logPrint("=== Welcome to", name)
        self._data.trackPreviouslyIdentified = name
        if has_changed:
            self._on_track_change()
        self._listener.newTrack(point, name)
