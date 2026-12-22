from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sb.gt7telepoint import Point
    from sb.laps import Lap


class DrivingState(Enum):
    NO_DATA = auto()
    ON_TRACK = auto()
    PAUSED = auto()
    IN_MENU = auto()

    @classmethod
    def of(cls, point: Point | None) -> DrivingState:
        if point is None:
            return cls.NO_DATA
        if not point.in_race:
            return cls.IN_MENU
        return cls.PAUSED if point.is_paused else cls.ON_TRACK


@dataclass(frozen=True)
class RaceState:
    """Snapshot for the interface. None means that the value is not known or does not apply."""

    driving: DrivingState
    connection_age_s: float | None  # time since the last packet
    in_pit: bool
    tyres_changed: bool  # at the stop in progress
    track: str | None
    car_id: int | None

    current_lap: int | None
    lap_progress: float  # 0 to 1
    laps_left: int | None  # including the current one, None in a time trial
    position: int | None
    total_positions: int | None

    fuel_level: float | None  # share of a full tank
    fuel_per_lap: float | None  # share of a full tank
    fuel_laps_left: float | None

    target_lap: Lap | None
    time_difference_ms: float | None  # positive when slower than the target lap
