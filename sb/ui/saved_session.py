"""An earlier session from the library, loaded because the driver asked for it."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sb.lap_library import LapOrder, LapQuery, LapUnreadableError, is_same_track
from sb.ui.background import skip_in_garbage_collection

if TYPE_CHECKING:
    from sb.lap_library import LapLibrary, LapRecord, SessionSummary
    from sb.laps import Lap
    from sb.ui.background import Background

logger = logging.getLogger(__name__)


@dataclass(eq=False)
class SavedLap:
    lap: Lap
    record: LapRecord
    is_rejected: bool


@dataclass(eq=False)
class SavedSession:
    summary: SessionSummary
    laps: list[SavedLap] = field(default_factory=list)  # oldest first
    waiting_count: int = 0
    is_ready: bool = False

    def usable_laps(self, track: str | None, car_id: int | None) -> list[Lap]:
        """Nothing for another track or car, because those laps cannot be compared"""
        is_same = is_same_track(track, self.summary.track) and car_id == self.summary.car_id
        return [saved.lap for saved in self.laps if not saved.is_rejected] if self.is_ready and is_same else []


class SessionLoader:
    """Reads one lap per piece of work, so that a new lap is saved in between and not after all of them"""

    def __init__(self, library: LapLibrary | None, background: Background) -> None:
        self._library = library
        self._background = background
        self.session: SavedSession | None = None

    def load(self, summary: SessionSummary, on_ready: Callable[[], None]) -> None:
        library = self._library
        if library is None:
            return
        session = self.session = SavedSession(summary)
        query = LapQuery(summary.track, summary.car_id, summary.session_id, order=LapOrder.OLDEST)

        def read_laps(records: list[LapRecord]) -> None:
            session.waiting_count = len(records)
            for record in records:
                self._background.submit(lambda record=record: self._read(session, record), use)
            if not records:
                finish()

        def use(saved: SavedLap | None) -> None:
            session.waiting_count -= 1
            if saved is not None:
                session.laps.append(saved)
            if session.waiting_count == 0:
                finish()

        def finish() -> None:
            session.is_ready = True
            if session is self.session:
                on_ready()

        self._background.submit(lambda: library.laps(query), read_laps)

    def unload(self) -> None:
        self.session = None

    def toggle_rejected(self, saved: SavedLap) -> None:
        saved.is_rejected = is_rejected = not saved.is_rejected
        change = self._library.reject if is_rejected else self._library.unreject
        self._background.submit(lambda: change(saved.record.id))

    def _read(self, session: SavedSession, record: LapRecord) -> SavedLap | None:
        """Runs on the worker thread"""
        if session is not self.session:  # unloaded, or another one was chosen
            return None
        try:
            saved = SavedLap(self._library.load(record), record, record.rejected)
            skip_in_garbage_collection()
            return saved
        except LapUnreadableError as error:
            logger.warning("Lap left out: %s", error)
            return None
