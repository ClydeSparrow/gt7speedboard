"""The laps of the session: saves them in the library, and remembers which ones the driver rejected."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sb.lap_library import LapExtras, LapLibrary, LapNotSavedError, LapNotStorableError, LapRecord, PerTyre

if TYPE_CHECKING:
    from sb.laps import Lap
    from sb.race.stints import StintLog
    from sb.ui.background import Background

logger = logging.getLogger(__name__)


@dataclass(eq=False)
class SessionLap:
    lap: Lap
    extras: LapExtras
    driven_at: datetime
    should_save: bool
    is_rejected: bool = False
    record: LapRecord | None = None  # set by the worker thread


class LapKeeper:
    def __init__(self, library: LapLibrary | None, background: Background, is_saving: bool = True) -> None:
        self.is_saving = is_saving
        self._library = library
        self._background = background
        self._track: str | None = None
        self.restart()

    def restart(self) -> None:
        """Laps that still wait for the name of their track are dropped"""
        self.laps: list[SessionLap] = []
        self._session_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid4().hex[:6]}"

    @property
    def session_id(self) -> str:
        return self._session_id

    def add(self, lap: Lap, extras: LapExtras) -> None:
        should_save = self.is_saving and self._library is not None and lap.valid
        self.laps.append(SessionLap(lap, extras, datetime.now(UTC), should_save))
        self._save_waiting()

    def set_track(self, track: str) -> None:
        self._track = track
        self._save_waiting()

    def toggle_rejected(self, entry: SessionLap) -> None:
        entry.is_rejected = not entry.is_rejected
        self._background.submit(lambda: self._mark(entry))

    def _save_waiting(self) -> None:
        if self._track is None:
            return
        for entry in self.laps:
            if entry.should_save:
                entry.should_save = False
                self._save(entry, self._track, self._session_id)

    def _save(self, entry: SessionLap, track: str, session_id: str) -> None:
        def retry_with_next_lap(is_done: bool) -> None:
            entry.should_save = not is_done

        self._background.submit(lambda: self._store(entry, track, session_id), retry_with_next_lap)

    def _store(self, entry: SessionLap, track: str, session_id: str) -> bool:
        """Runs on the worker thread. Returns whether there is nothing left to do."""
        try:
            entry.record = self._library.add(entry.lap, track, session_id, entry.driven_at, entry.extras)
        except LapNotStorableError as error:
            logger.info("Lap not saved: %s", error)
            return True
        except LapNotSavedError as error:
            logger.warning("%s", error)
            return False
        if entry.is_rejected:
            self._mark(entry)
        return True

    def _mark(self, entry: SessionLap) -> None:
        """Runs on the worker thread, after the lap is stored"""
        if entry.record is None:
            return
        change = self._library.reject if entry.is_rejected else self._library.unreject
        change(entry.record.id)


def extras_of_last_lap(stints: StintLog) -> LapExtras:
    figures = stints.laps[-1]
    return LapExtras(
        fuel_used=figures.fuel_used,
        tyre_temp_average=PerTyre(*figures.average_temperatures.values()),
        tyre_temp_peak=PerTyre(*figures.peak_temperatures.values()),
        tyre_age_laps=stints.stints[figures.stint_index].tyre_age_laps,
        end_position=figures.position,
    )
