from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from itertools import accumulate
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from sb.gt7telepoint import Point

GATE_SPACING_M = 25.0
MIN_GATE_SEPARATION_M = 10.0
# Further from the reference line than this counts as off the track
MAX_LATERAL_OFFSET_M = 15.0
# How far the driven distance may drift from the reference since the last crossed gate
PROGRESS_TOLERANCE_M = 25.0
# Generous, so that a lap is found again after a long way round off the track
PROGRESS_TOLERANCE_RATIO = 0.5
# How far apart a track file and a lap may be at the same place, compared to the whole lap
NEAREST_TOLERANCE_RATIO = 0.02
NEAREST_TOLERANCE_M = 60.0
MAX_TRACK_WIDTH_M = 30.0


class LapPath:
    """Flat driven line of a lap. Index = frame + 1: one extrapolated frame is added at each end,
    because laps begin and end up to a frame away from the finish line."""

    def __init__(self, points: list[Point]) -> None:
        xs = [p.position_x for p in points]
        zs = [p.position_z for p in points]
        self.xs = [2 * xs[0] - xs[1], *xs, 2 * xs[-1] - xs[-2]]
        self.zs = [2 * zs[0] - zs[1], *zs, 2 * zs[-1] - zs[-2]]
        steps = map(math.hypot, _differences(self.xs), _differences(self.zs))
        self.distances = list(accumulate(steps, initial=0.0))

    def distance_at(self, frame: float) -> float:
        position = min(max(frame + 1, 0.0), len(self.distances) - 1.0)
        index = min(int(position), len(self.distances) - 2)
        before, after = self.distances[index], self.distances[index + 1]
        return before + (position - index) * (after - before)


@dataclass(frozen=True)
class Gate:
    """Line across the track at a reference frame, at right angles to the direction of travel."""

    frame: int
    x: float
    z: float
    direction_x: float
    direction_z: float
    distance: float


class TrackProjection:
    """Fractional frames at which a lap crosses the gates of the reference lap."""

    def __init__(self, gates: list[Gate], path: LapPath) -> None:
        self._path = path
        self._gates = gates
        self._gate_frames = [gate.frame for gate in gates]
        self._crossings = _cross_gates(gates, path)
        self._crossed = [i for i, frame in enumerate(self._crossings) if frame is not None]
        self._crossed_frames = [self._crossings[i] for i in self._crossed]

    def frame_at(self, reference_frame: int) -> float | None:
        """Only frames passed to build_gates() as required have a gate of their own."""
        index = bisect_left(self._gate_frames, reference_frame)
        if index == len(self._gates) or self._gate_frames[index] != reference_frame:
            return None
        return self._crossings[index]

    def follows_reference(self, first_frame: int, last_frame: int) -> bool:
        first = bisect_left(self._gate_frames, first_frame)
        last = bisect_right(self._gate_frames, last_frame)
        return None not in self._crossings[first:last]

    def reference_distance_at(self, frame: float) -> float | None:
        """Track position of a frame of this lap, in metres along the reference lap."""
        after = bisect_right(self._crossed_frames, frame)
        if after == 0 or after == len(self._crossed):
            return None
        previous, following = self._crossed[after - 1], self._crossed[after]
        if following != previous + 1:
            return None

        start = self._path.distance_at(self._crossed_frames[after - 1])
        length = self._path.distance_at(self._crossed_frames[after]) - start
        ratio = (self._path.distance_at(frame) - start) / length if length > 0 else 0.0
        near, far = self._gates[previous].distance, self._gates[following].distance
        return near + ratio * (far - near)


def nearest_frame(path: LapPath, position: tuple[float, float], lap_ratio: float) -> int | None:
    """Frame closest to a place on the track, looking only around the given part of the lap, because
    the track can come close to itself. None if the lap was never near, or is only a part of a lap."""
    length = path.distances[-1]
    tolerance = max(NEAREST_TOLERANCE_M, NEAREST_TOLERANCE_RATIO * length)
    window = _search_window(path, lap_ratio * length, tolerance)
    last_index = len(path.distances) - 2  # the last frame, before the extrapolated one
    x, z = position
    distances = {i: math.hypot(path.xs[i] - x, path.zs[i] - z)
                 for i in range(max(window.start, 1), min(window.stop, last_index) + 1)}
    nearest = min(distances, key=distances.get)
    return nearest - 1 if distances[nearest] <= MAX_TRACK_WIDTH_M else None


def build_gates(path: LapPath, required_frames: Iterable[int]) -> list[Gate]:
    """Gates at the required frames, with evenly spaced ones between them to keep track of progress."""
    required = sorted(set(required_frames))
    required_distances = [path.distance_at(frame) for frame in required]
    frames = set(required)

    distance = 0.0
    while distance < path.distances[-1]:
        frame = bisect_left(path.distances, distance, 1, len(path.distances) - 2) - 1
        if _distance_to_nearest(required_distances, path.distance_at(frame)) >= MIN_GATE_SEPARATION_M:
            frames.add(frame)
        distance += GATE_SPACING_M

    gates = (_build_gate(path, frame) for frame in sorted(frames))
    return [gate for gate in gates if gate is not None]


def _differences(values: list[float]) -> list[float]:
    return [b - a for a, b in zip(values, values[1:])]


def _distance_to_nearest(sorted_distances: list[float], distance: float) -> float:
    index = bisect_left(sorted_distances, distance)
    neighbours = sorted_distances[max(index - 1, 0):index + 1]
    return min((abs(distance - other) for other in neighbours), default=math.inf)


def _build_gate(path: LapPath, frame: int) -> Gate | None:
    index = frame + 1
    dx = path.xs[index + 1] - path.xs[index - 1]
    dz = path.zs[index + 1] - path.zs[index - 1]
    length = math.hypot(dx, dz)
    if length == 0:
        return None
    return Gate(frame, path.xs[index], path.zs[index], dx / length, dz / length, path.distances[index])


def _cross_gates(gates: list[Gate], path: LapPath) -> list[float | None]:
    crossings: list[float | None] = []
    # Laps start at the finish line, so both paths begin level
    last_frame, last_gate_distance, last_distance = -1.0, 0.0, 0.0

    for gate in gates:
        gap = gate.distance - last_gate_distance
        window = _search_window(path, last_distance + gap, PROGRESS_TOLERANCE_M + PROGRESS_TOLERANCE_RATIO * gap)
        crossing = _find_crossing(gate, path, window, last_frame)
        crossings.append(crossing)
        if crossing is not None:
            last_frame, last_gate_distance = crossing, gate.distance
            last_distance = path.distance_at(crossing)

    return crossings


def _search_window(path: LapPath, expected_distance: float, tolerance: float) -> range:
    """Searching only near the expected distance keeps the crossing on the right piece of track
    where the track runs close to itself or crosses itself."""
    first = max(bisect_left(path.distances, expected_distance - tolerance) - 1, 0)
    last = min(bisect_right(path.distances, expected_distance + tolerance), len(path.distances) - 1)
    return range(first, last)


def _find_crossing(gate: Gate, path: LapPath, window: range, earliest_frame: float) -> float | None:
    """First forward crossing in the window that is not before the earliest frame."""
    first = max(window.start, int(earliest_frame + 1))
    ahead = _distance_past_gate(gate, path, first)
    for index in range(first, window.stop):
        behind, ahead = ahead, _distance_past_gate(gate, path, index + 1)
        if not behind < 0 <= ahead:
            continue
        ratio = behind / (behind - ahead)
        frame = index + ratio - 1
        if frame >= earliest_frame and _lateral_offset(gate, path, index, ratio) <= MAX_LATERAL_OFFSET_M:
            return frame

    return None


def _distance_past_gate(gate: Gate, path: LapPath, index: int) -> float:
    return ((path.xs[index] - gate.x) * gate.direction_x
            + (path.zs[index] - gate.z) * gate.direction_z)


def _lateral_offset(gate: Gate, path: LapPath, index: int, ratio: float) -> float:
    x = path.xs[index] + ratio * (path.xs[index + 1] - path.xs[index])
    z = path.zs[index] + ratio * (path.zs[index + 1] - path.zs[index])
    return abs((x - gate.x) * gate.direction_z - (z - gate.z) * gate.direction_x)
