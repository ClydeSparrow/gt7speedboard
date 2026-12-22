from __future__ import annotations

import copy
import time
from collections.abc import Callable

from sb.gt7telepoint import Point
from sb.helpers import indexToTime, logPrint
from sb.laps import Lap
from sb.race.config import RaceConfig
from sb.race.data import NO_LAP, RuntimeData
from sb.race.fuel import FuelTracker, fuel_level
from sb.race.lap_tracker import LapTracker
from sb.race.listener import RaceListener
from sb.race.pit import JUMP_DISTANCE_M, PitDetector
from sb.race.state import DrivingState, RaceState
from sb.race.stints import StintLog
from sb.race.target import TargetLap
from sb.race.track_follower import TrackFollower, TrackSource

MAX_INTERPOLATED_GAP = 10
FULL_TANK = 99
NO_CAR = 0


class RaceSession:
    """The race logic without any interface. Feed it with process(), read state(), data and stints,
    and implement RaceListener to hear about events."""

    def __init__(
        self,
        config: RaceConfig,
        listener: RaceListener,
        detector: TrackSource,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._listener = listener
        self._clock = clock
        self._last_packet_time: float | None = None
        self._latest: Point | None = None
        self._car_id: int | None = None

        self.data = RuntimeData()
        self.data.trackDetector = detector
        self.data.target = TargetLap(self.data, config)
        self.stints = StintLog(config.psFPS)
        self._laps = LapTracker(self.data, config)
        self._fuel = FuelTracker(self.data, config)
        self._pit = PitDetector()
        self._track = TrackFollower(self.data, listener, self._start_session_on_new_track)

    def process(self, packet: Point | bytes, raw: bytes | None = None) -> None:
        """Takes a point, or a decrypted packet with the received bytes that are needed to save laps"""
        point = packet if isinstance(packet, Point) else Point(packet, raw)
        self._last_packet_time = self._clock()
        if _is_driven(point):
            self._start_session_on_new_car(point)

        missing = self._fill_gap(point)
        self._latest = point
        for driven in filter(_is_driven, missing):
            self._handle(driven)

        if _is_driven(point):
            self._pit.update(point)
            self._handle(point)
        elif not point.in_race:
            self._pit.reset()

    def new_session(self) -> None:
        self._reset_session()
        self._listener.newSession()

    def set_reference_lap(self, lap: Lap | None) -> None:
        """A lap from outside the session. It is dropped when the car or the track changes."""
        self.data.target.external = lap

    def set_lap_rejected(self, lap: Lap, is_rejected: bool) -> None:
        """A rejected lap stays in the list, but it is neither the target nor the best or the median lap"""
        self._laps.set_rejected(lap, is_rejected)

    def mark_pit_stop(self) -> None:
        self._fuel.restart_laps_since_stop()

    def state(self) -> RaceState:
        point, data = self._latest, self.data
        age = None if self._last_packet_time is None else self._clock() - self._last_packet_time
        level = fuel_level(point) if point else None
        per_lap = data.fuelFactor or None
        return RaceState(
            driving=DrivingState.of(point),
            connection_age_s=age,
            in_pit=self._pit.in_pit,
            tyres_changed=self.stints.tyres_changed_at_current_stop,
            track=self._track.recognised,
            car_id=self._car_id,
            current_lap=point.current_lap if point else None,
            lap_progress=data.lapProgress,
            laps_left=self._laps_left(),
            position=point.current_position if point and point.current_position > 0 else None,
            total_positions=point.total_positions if point and point.total_positions > 0 else None,
            fuel_level=level,
            fuel_per_lap=per_lap,
            fuel_laps_left=level / per_lap if point and per_lap else None,
            target_lap=data.target.lap,
            time_difference_ms=data.target.time_difference_ms(),
        )

    def _fill_gap(self, point: Point) -> list[Point]:
        previous = self.data.previousPoint
        if previous is None:
            return []

        gap = point.package_id - self._latest.package_id
        if gap > MAX_INTERPOLATED_GAP:
            logPrint(f"Too many frame drops ({gap})! Data will be corrupted.")
            self._listener.packetsLost(gap - 1)
            self.data.trackDetector.reset()
            return []
        return [_interpolate(previous, point, step / gap) for step in range(1, gap)]

    def _handle(self, point: Point) -> None:
        data = self.data
        if self._config.circuitExperience and point.current_lap > 1:
            self._listener.notInCircuitExperience()

        self._laps.follow(point)
        if self._laps.has_lap_ended(point):
            self._change_lap(point)
        self._check_jump(point)
        self._track.follow(point)

        self._fuel.check_refuelling(point)
        self.stints.add_point(point, self._pit.phase, data.lapProgress)
        data.noThrottleCount = data.noThrottleCount + 1 if point.throttle == 0 and point.brake == 0 else 0
        self._listener.addPoint(point, data.curLap)

        data.previousPoint = point
        data.curLap.points.append(point)

    def _change_lap(self, point: Point) -> None:
        finished = self._laps.finished_points()
        length = finished.length()
        if length == 0:
            return

        logPrint("LAP CHANGE", self.data.lastLap, point.current_lap, round(length, 3), "m",
                 indexToTime(len(finished.points)))
        has_joined_mid_lap = self.data.lastLap == NO_LAP and point.current_fuel < FULL_TANK
        if not has_joined_mid_lap:
            if self.data.lastLap > 0 and (self._config.circuitExperience or point.last_lap != -1):
                self._complete_lap(finished, point)
            else:
                self._skip_pre_lap(point)

        self.data.lastLap = point.current_lap
        self.data.curOptimizingLap = Lap()

    def _complete_lap(self, finished: Lap, point: Point) -> None:
        is_complete = self._laps.is_complete(finished)
        stored = self._laps.store(finished, point, is_complete)
        self.stints.complete_lap(point, is_complete)
        self._listener.completedLap(point, finished if is_complete else stored, is_complete)

        if self._laps.update_best_and_median():
            self._listener.newBestLap()
        self._reset_current_lap()
        self._fuel.complete_lap(point, is_complete)

    def _skip_pre_lap(self, point: Point) -> None:
        logPrint("Ignore pre-lap")
        self._fuel.assume_full_tank()
        self.stints.skip_lap(point.current_lap)
        self._reset_current_lap()

    def _check_jump(self, point: Point) -> None:
        previous = self.data.previousPoint
        if previous is None or point.distance(previous) <= JUMP_DISTANCE_M:
            return

        self.data.curLapInvalidated = True
        logPrint("JUMP by", point.distance(previous), "laps", previous.current_lap, point.current_lap,
                 "driving", point.car_speed, "km/h")
        if point.current_lap <= 0:
            self._fuel.restart_laps_since_stop()
            self._listener.leftCircuit()
        elif point.current_lap - previous.current_lap in (0, 1) and point.car_speed > 0.001:
            # TODO also happens when the car is put back on the track while it moves
            self._fuel.restart_laps_since_stop()
            self._listener.pitStop()

    def _start_session_on_new_car(self, point: Point) -> None:
        if point.car_id in (NO_CAR, self._car_id) or point.loading_or_processing:
            return

        is_first_car = self._car_id is None
        self._car_id = point.car_id
        if not is_first_car:
            logPrint("New car:", point.car_id)
            self.set_reference_lap(None)
            self._pit.reset()
            self.new_session()

    def _start_session_on_new_track(self) -> None:
        lap, is_invalidated, lap_number = self.data.curLap, self.data.curLapInvalidated, self.data.lastLap
        self.set_reference_lap(None)
        self._reset_session()

        self.data.lastLap = lap_number
        if self.data.trackDetector.isOnTrack(lap.points):
            self.data.curLap = lap
            self.data.curLapInvalidated = is_invalidated
            for point in lap.points:
                self.stints.add_point(point, self._pit.phase, self.data.lapProgress)
        self._listener.newSession()

    def _reset_session(self) -> None:
        self.data.reset_session()
        self.data.target.restart_search()
        self._fuel.reset()
        self.stints.reset()

    def _reset_current_lap(self) -> None:
        self.data.reset_current_lap()
        self.data.target.restart_search()

    def _laps_left(self) -> int | None:
        point = self._latest
        if point is None or point.total_laps <= 0:
            return None
        return max(point.total_laps + self.data.lapOffset - point.current_lap + 1, 0)


def _is_driven(point: Point) -> bool:
    return point.in_race and not point.is_paused  # TODO detect replay and allow storing laps from it


def _interpolate(previous: Point, point: Point, share: float) -> Point:
    interpolated = copy.deepcopy(previous)
    interpolated.interpolate(point, share)
    return interpolated
