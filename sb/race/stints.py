from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sb.race.pit import STANDING_SPEED_KMH, PitPhase

if TYPE_CHECKING:
    from sb.gt7telepoint import Point

# New tyres are all equally warm, and the temperatures change within one packet
NEW_TYRE_SPREAD_C = 1.0
NEW_TYRE_STEP_C = 2.0


@dataclass(frozen=True)
class TyreTemperatures:
    front_left: float
    front_right: float
    rear_left: float
    rear_right: float

    @classmethod
    def of(cls, point: Point) -> TyreTemperatures:
        return cls(point.tyre_temp_FL, point.tyre_temp_FR, point.tyre_temp_RL, point.tyre_temp_RR)

    def values(self) -> tuple[float, float, float, float]:
        return self.front_left, self.front_right, self.rear_left, self.rear_right


@dataclass(frozen=True)
class LapFigures:
    """Fuel is in the unit of Point.current_fuel: percent of a tank in the recorded races, kWh in electric cars"""

    lap_number: int
    is_valid: bool
    fuel_used: float  # without what was added at a stop
    fuel_left: float
    average_temperatures: TyreTemperatures
    peak_temperatures: TyreTemperatures
    position: int
    stint_index: int


@dataclass
class Stint:
    """Laps between two pit stops. The stop figures describe the stop that began the stint."""

    first_lap: int
    last_lap: int | None = None  # None until a lap is completed
    tyres_changed: bool = False
    fuel_added: float = 0.0
    standing_seconds: float = 0.0  # in the pit box, without the way to it
    tyre_age_at_start: int = 0
    completed_laps: int = 0

    @property
    def tyre_age_laps(self) -> int:
        return self.tyre_age_at_start + self.completed_laps


class LapAccumulator:
    def __init__(self) -> None:
        self.fuel_used = 0.0
        self._count = 0
        self._sums = [0.0] * 4
        self._peaks = [float("-inf")] * 4

    def add(self, temperatures: TyreTemperatures, fuel_used: float) -> None:
        self.fuel_used += fuel_used
        self._count += 1
        for wheel, value in enumerate(temperatures.values()):
            self._sums[wheel] += value
            self._peaks[wheel] = max(self._peaks[wheel], value)

    def averages(self) -> TyreTemperatures:
        return TyreTemperatures(*(total / self._count for total in self._sums))

    def peaks(self) -> TyreTemperatures:
        return TyreTemperatures(*self._peaks)


@dataclass
class PitStop:
    entry_lap: int
    is_late_in_lap: bool
    tyres_changed: bool = False
    fuel_added: float = 0.0
    standing_packets: int = 0


class StintLog:
    """Stints of the session, and fuel and tyre figures of its completed laps"""

    def __init__(self, packets_per_second: float) -> None:
        self._packets_per_second = packets_per_second
        self.reset()

    @property
    def tyres_changed_at_current_stop(self) -> bool:
        return self._stop is not None and self._stop.tyres_changed

    def reset(self) -> None:
        self.stints: list[Stint] = []
        self.laps: list[LapFigures] = []
        self._stop: PitStop | None = None
        self._previous: Point | None = None
        self._lap = LapAccumulator()

    def skip_lap(self, next_lap: int) -> None:
        """The way to the start line is not a lap"""
        self._lap = LapAccumulator()
        if self.stints and self.stints[-1].completed_laps == 0:
            self.stints[-1].first_lap = next_lap

    def add_point(self, point: Point, pit_phase: PitPhase, lap_progress: float) -> None:
        previous, self._previous = self._previous, point
        if previous is None or previous.current_lap > point.current_lap:  # first point, or another race
            self._stop = None
            self.stints.append(Stint(first_lap=point.current_lap))

        fuel_change = point.current_fuel - previous.current_fuel if previous else 0.0
        self._lap.add(TyreTemperatures.of(point), max(-fuel_change, 0.0))

        if pit_phase is PitPhase.ON_TRACK:
            self._finish_stop(point)
        elif previous is not None:
            self._follow_stop(point, previous, pit_phase, lap_progress)

    def complete_lap(self, next_point: Point, is_valid: bool) -> None:
        """Expects the first point of the next lap, before it is passed to add_point"""
        last_point = self._previous
        lap_number = last_point.current_lap
        index = self._stint_index_of(lap_number)
        self.stints[index].last_lap = lap_number
        self.stints[index].completed_laps += 1
        self._carry_tyre_age(index)

        self.laps.append(LapFigures(
            lap_number=lap_number,
            is_valid=is_valid,
            fuel_used=self._lap.fuel_used,
            fuel_left=last_point.current_fuel,
            average_temperatures=self._lap.averages(),
            peak_temperatures=self._lap.peaks(),
            position=next_point.current_position,
            stint_index=index,
        ))
        self._lap = LapAccumulator()

    def _follow_stop(self, point: Point, previous: Point, phase: PitPhase, lap_progress: float) -> None:
        if self._stop is None:
            self._stop = PitStop(point.current_lap, is_late_in_lap=lap_progress > 0.5)

        self._stop.fuel_added += max(point.current_fuel - previous.current_fuel, 0.0)
        self._stop.tyres_changed |= _has_new_tyres(previous, point)
        if phase is PitPhase.IN_BOX and point.car_speed < STANDING_SPEED_KMH:
            self._stop.standing_packets += 1

    def _finish_stop(self, point: Point) -> None:
        stop, self._stop = self._stop, None
        if stop is None or stop.standing_packets == 0:  # not a stop after all
            return

        ends_on_in_lap = point.current_lap == stop.entry_lap and stop.is_late_in_lap
        self.stints.append(Stint(
            first_lap=point.current_lap + 1 if ends_on_in_lap else point.current_lap,
            tyres_changed=stop.tyres_changed,
            fuel_added=stop.fuel_added,
            standing_seconds=stop.standing_packets / self._packets_per_second,
            tyre_age_at_start=0 if stop.tyres_changed else self.stints[-1].tyre_age_laps,
        ))

    def _stint_index_of(self, lap_number: int) -> int:
        """The newest stint, unless the lap still belongs to the one before the stop"""
        is_in_lap = lap_number < self.stints[-1].first_lap and len(self.stints) > 1
        return len(self.stints) - (2 if is_in_lap else 1)

    def _carry_tyre_age(self, index: int) -> None:
        following = self.stints[index + 1:]
        if following and not following[0].tyres_changed:
            following[0].tyre_age_at_start = self.stints[index].tyre_age_laps


def _has_new_tyres(previous: Point, point: Point) -> bool:
    before, after = TyreTemperatures.of(previous).values(), TyreTemperatures.of(point).values()
    is_even = max(after) - min(after) < NEW_TYRE_SPREAD_C
    return is_even and max(abs(a - b) for a, b in zip(before, after)) > NEW_TYRE_STEP_C
