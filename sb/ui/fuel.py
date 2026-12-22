"""Fuel figures and advice in words. Levels are shares of a full tank."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sb.race.state import RaceState

# Further away from the finish than this, a stop is planned anyway and saving fuel does not help
MAX_SAVEABLE_LAPS = 2
# A planned stop is mentioned from here on
MAX_ANNOUNCED_LAPS = 5
# Refuelling advice adds this much, because the use per lap varies
RESERVE_LAPS = 0.5
NUMBER_WORDS = {1: "one", 2: "two", 3: "three"}


@dataclass(frozen=True)
class Fuel:
    level: float
    per_lap: float | None = None
    laps_to_go: float | None = None  # None without a race distance

    @classmethod
    def of(cls, state: RaceState) -> Fuel | None:
        if state.fuel_level is None:
            return None
        return cls(state.fuel_level, state.fuel_per_lap, laps_to_go(state))

    @property
    def laps(self) -> float | None:
        return self.level / self.per_lap if self.per_lap else None

    @property
    def spare_laps(self) -> float | None:
        """Negative when the fuel does not last to the finish"""
        if self.laps is None or self.laps_to_go is None:
            return None
        return round(self.laps - self.laps_to_go, 1)

    @property
    def is_short(self) -> bool:
        return self.spare_laps is not None and self.spare_laps < 0

    @property
    def needs_stop(self) -> bool:
        """Too short to reach the finish by saving fuel"""
        return self.is_short and self.spare_laps <= -MAX_SAVEABLE_LAPS


@dataclass(frozen=True)
class FuelWarning:
    label: str
    value: str


class Need(Enum):
    UNKNOWN = auto()
    NOTHING = auto()
    FUEL = auto()


@dataclass(frozen=True)
class FuelAdvice:
    text: str
    need: Need


def laps_to_go(state: RaceState) -> float | None:
    if state.laps_left is None:
        return None
    if state.current_lap is not None and state.current_lap <= 0:  # the way to the start line is not a lap
        return max(state.laps_left - 1, 0)
    return max(state.laps_left - state.lap_progress, 0)


def balance_text(fuel: Fuel) -> str:
    if fuel.per_lap is None:
        return "No fuel use measured yet"
    if fuel.spare_laps is None:
        return ""
    if fuel.needs_stop:
        return f"Next stop within {_laps_text(int(fuel.laps))}"
    if fuel.is_short:
        return f"{-fuel.spare_laps:.1f} laps short of the finish"
    return f"{fuel.spare_laps:.1f} laps to spare"


def short_warning(fuel: Fuel) -> FuelWarning | None:
    if not fuel.is_short:
        return None
    if not fuel.needs_stop:
        return FuelWarning("FUEL SHORT", f"{-fuel.spare_laps:.1f} laps")
    whole_laps = int(fuel.laps)
    if whole_laps > MAX_ANNOUNCED_LAPS:
        return None
    if whole_laps == 0:
        return FuelWarning("BOX", "this lap")
    return FuelWarning("BOX WITHIN", _laps_text(whole_laps))


def _laps_text(count: int) -> str:
    return f"{count} lap{'' if count == 1 else 's'}"


def pit_advice(fuel: Fuel) -> FuelAdvice:
    """Whole percent, rounded up, with a reserve as far as the tank allows"""
    if fuel.per_lap is None:
        return FuelAdvice("Fuel use not known yet", Need.UNKNOWN)
    if fuel.laps_to_go is None:
        return FuelAdvice(f"A full tank lasts {1 / fuel.per_lap:.1f} laps", Need.UNKNOWN)

    needed = fuel.laps_to_go * fuel.per_lap
    if needed <= 1:
        missing = min(needed + RESERVE_LAPS * fuel.per_lap, 1) - fuel.level
        if missing <= 0:
            return FuelAdvice("Enough to finish", Need.NOTHING)
        return FuelAdvice(f"Fuel to finish: add {math.ceil(100 * missing)}%", Need.FUEL)

    stops = math.ceil(needed) - 1
    return FuelAdvice(
        f"Full tank, then {NUMBER_WORDS.get(stops, stops)} more stop{'s' if stops > 1 else ''}",
        Need.FUEL)
