from __future__ import annotations

from enum import Enum, auto
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sb.gt7telepoint import Point

JUMP_DISTANCE_M = 10.0
STANDING_SPEED_KMH = 0.1
MIN_ENTRY_SPEED_KMH = 30.0
# The game drove the car to its box for 561 packets at every recorded stop. The low limit allows for
# shorter pit lanes. A car put back on the track is expected to be frozen for less time (no recording).
MIN_ENTRY_PACKETS = 180
MAX_PIT_LANE_SPEED_KMH = 100.0


class PitPhase(Enum):
    ON_TRACK = auto()
    ENTERING = auto()
    IN_BOX = auto()


class PitDetector:
    """Recognises a pit stop. The telemetry has no flag for it, but the car freezes at the pit entry:
    from racing speed to a standstill within one packet, out of gear and without a change of position.
    It then jumps to the pit box, and jumps again at the pit exit. A crash, a spin and a standing
    start do not freeze the car, and a reset to the track moves it in the same packet."""

    def __init__(self) -> None:
        self.reset()

    @property
    def in_pit(self) -> bool:
        return self.phase is not PitPhase.ON_TRACK

    def reset(self) -> None:
        self.phase = PitPhase.ON_TRACK
        self._previous: Point | None = None
        self._entry_packet_id = 0

    def update(self, point: Point) -> None:
        """Expects received packets only: interpolated ones would hide that the car froze"""
        previous, self._previous = self._previous, point
        if previous is None:
            return

        has_jumped = point.distance(previous) > JUMP_DISTANCE_M
        if point.current_lap <= 0:
            self.phase = PitPhase.ON_TRACK
        elif self.phase is PitPhase.ON_TRACK:
            if not has_jumped and _has_frozen(previous, point):
                self.phase = PitPhase.ENTERING
                self._entry_packet_id = point.package_id
        elif self.phase is PitPhase.ENTERING:
            self._leave_entry(point, has_jumped)
        elif has_jumped or point.car_speed > MAX_PIT_LANE_SPEED_KMH:
            self.phase = PitPhase.ON_TRACK

    def _leave_entry(self, point: Point, has_jumped: bool) -> None:
        has_waited = point.package_id - self._entry_packet_id >= MIN_ENTRY_PACKETS
        if has_jumped and has_waited:
            self.phase = PitPhase.IN_BOX
        elif has_jumped or point.car_speed > STANDING_SPEED_KMH:
            self.phase = PitPhase.ON_TRACK


def _has_frozen(previous: Point, point: Point) -> bool:
    return previous.car_speed > MIN_ENTRY_SPEED_KMH and point.car_speed < STANDING_SPEED_KMH and not point.in_gear
