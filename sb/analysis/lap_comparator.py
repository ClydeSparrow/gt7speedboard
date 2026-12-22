from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sb.analysis.corner_segmenter import MIN_LAP_POINTS, MS_PER_FRAME, CornerSegment, segment_corners
from sb.analysis.track_projection import Gate, LapPath, TrackProjection, build_gates

if TYPE_CHECKING:
    from sb.gt7telepoint import Point
    from sb.laps import Lap

BRAKE_PRESSED_PERCENT = 5.0
# A shorter release is still the same braking
BRAKE_RELEASE_GAP_FRAMES = 12
BRAKE_POINT_THRESHOLD_M = 5.0
SPEED_THRESHOLD_KMH = 5.0
# A smaller difference, gained or lost, counts as on pace
ON_PACE_THRESHOLD_MS = 50.0


@dataclass
class CornerDelta:
    corner_id: int
    time_delta_ms: float
    entry_speed_delta: float
    apex_speed_delta: float
    exit_speed_delta: float
    brake_point_delta_m: float | None
    max_brake_delta: float
    classification: str


@dataclass
class LapComparison:
    """Corners of one lap. With a reference, corner_count and the ids come from the reference,
    and corners the lap did not drive through properly are missing from corners and deltas."""

    corner_count: int
    corners: list[CornerSegment]
    deltas: list[CornerDelta]

    @property
    def has_reference(self) -> bool:
        return bool(self.deltas) or len(self.corners) < self.corner_count


@dataclass(frozen=True)
class ReferenceCorners:
    corners: list[CornerSegment]
    gates: list[Gate]
    braking_distances: list[float | None]


class CornerComparer:
    """Compares laps with a reference lap. Shared by the components, so that the work
    for each reference lap and each completed lap is done once."""

    def __init__(self) -> None:
        self._reference_lap: Lap | None = None
        self._reference: ReferenceCorners | None = None
        self._lap: Lap | None = None
        self._comparison = LapComparison(0, [], [])

    def compare(self, lap: Lap, reference_lap: Lap | None) -> LapComparison:
        if reference_lap is not None and not reference_lap.valid:
            reference_lap = None
        same_reference = reference_lap is self._reference_lap
        if same_reference and lap is self._lap:
            return self._comparison

        if not same_reference:
            self._reference = build_reference_corners(reference_lap.points) if reference_lap else None
            self._reference_lap = reference_lap
        self._comparison = compare_lap(lap.points, self._reference)
        self._lap = lap
        return self._comparison


@dataclass(frozen=True)
class MeasuredLap:
    """A lap at the corners of an anchor lap. None where the lap left the track or did not brake."""

    corners: list[CornerSegment | None]
    braking_distances: list[float | None]  # along the anchor lap


class AnchoredComparer:
    """Compares any two laps at the corners of a third one, so that a corner keeps its number and its
    place whichever laps are compared. A corner that only the other lap missed has no delta, but is
    still in the corners of the comparison."""

    def __init__(self) -> None:
        self._anchor: Lap | None = None
        self._reference: ReferenceCorners | None = None
        self._measured: dict[Lap, MeasuredLap] = {}

    def compare(self, lap: Lap, other: Lap, anchor: Lap) -> LapComparison:
        """Deltas are lap minus other. With the anchor as the other lap, the result is that of CornerComparer."""
        if anchor is not self._anchor:
            self._anchor, self._reference = anchor, build_reference_corners(anchor.points)
            self._measured = {}
        if self._reference is None:
            return LapComparison(0, [], [])
        return _compare_measured(self._measure(lap), self._measure(other))

    def _measure(self, lap: Lap) -> MeasuredLap:
        if lap not in self._measured:
            reference = self._reference
            self._measured[lap] = (MeasuredLap(reference.corners, reference.braking_distances)
                                   if lap is self._anchor else _measure_lap(lap.points, reference))
        return self._measured[lap]


def build_reference_corners(points: list[Point]) -> ReferenceCorners | None:
    corners = segment_corners(points)
    if not corners:
        return None

    path = LapPath(points)
    boundaries = [frame for corner in corners for frame in (corner.entry_index, corner.exit_index)]
    return ReferenceCorners(
        corners=corners,
        gates=build_gates(path, boundaries),
        braking_distances=[
            None if start is None else path.distance_at(start)
            for start in _braking_starts(points, corners)
        ],
    )


def compare_lap(points: list[Point], reference: ReferenceCorners | None) -> LapComparison:
    if reference is None:
        corners = segment_corners(points)
        return LapComparison(len(corners), corners, [])

    return _compare_measured(_measure_lap(points, reference),
                             MeasuredLap(reference.corners, reference.braking_distances))


def _measure_lap(points: list[Point], reference: ReferenceCorners) -> MeasuredLap:
    if len(points) < MIN_LAP_POINTS:
        missing = [None] * len(reference.corners)
        return MeasuredLap(missing, missing)

    path = LapPath(points)
    projection = TrackProjection(reference.gates, path)
    corners = [_project_corner(corner, points, path, projection) for corner in reference.corners]
    return MeasuredLap(corners, [
        None if start is None else projection.reference_distance_at(start)
        for start in _braking_starts(points, corners)
    ])


def _compare_measured(lap: MeasuredLap, other: MeasuredLap) -> LapComparison:
    deltas = [
        _compute_delta(corner, other_corner, _braking_delta(distance, other_distance))
        for corner, other_corner, distance, other_distance in zip(
            lap.corners, other.corners, lap.braking_distances, other.braking_distances)
        if corner is not None and other_corner is not None
    ]
    return LapComparison(len(lap.corners), [corner for corner in lap.corners if corner is not None], deltas)


def _project_corner(
    reference: CornerSegment, points: list[Point], path: LapPath, projection: TrackProjection
) -> CornerSegment | None:
    """The same stretch of track on another lap, or None if the lap left the track there."""
    entry = projection.frame_at(reference.entry_index)
    exit_ = projection.frame_at(reference.exit_index)
    if entry is None or exit_ is None:
        return None
    if not projection.follows_reference(reference.entry_index, reference.exit_index):
        return None

    return _build_segment(reference.corner_id, points, path, (entry, exit_))


def _build_segment(
    corner_id: int, points: list[Point], path: LapPath, boundaries: tuple[float, float]
) -> CornerSegment | None:
    entry, exit_ = boundaries
    frames = range(max(math.ceil(entry), 0), min(math.floor(exit_), len(points) - 1) + 1)
    if not frames:
        return None
    apex = min(frames, key=lambda i: points[i].car_speed)
    return CornerSegment(
        corner_id=corner_id,
        entry_index=frames[0],
        apex_index=apex,
        exit_index=frames[-1],
        entry_speed=_speed_at(points, entry),
        apex_speed=points[apex].car_speed,
        exit_speed=_speed_at(points, exit_),
        max_brake=max(points[i].brake for i in frames),
        time_ms=(exit_ - entry) * MS_PER_FRAME,
        distance_m=path.distance_at(exit_) - path.distance_at(entry),
    )


def _speed_at(points: list[Point], frame: float) -> float:
    frame = min(max(frame, 0.0), len(points) - 1.0)
    before = points[math.floor(frame)].car_speed
    after = points[math.ceil(frame)].car_speed
    return before + (frame - math.floor(frame)) * (after - before)


def _braking_starts(points: list[Point], corners: list[CornerSegment | None]) -> list[int | None]:
    starts: list[int | None] = []
    for index, corner in enumerate(corners):
        previous = corners[index - 1] if index > 0 else None
        # Without the previous corner there is no telling where braking for this one could begin
        unknown = corner is None or (index > 0 and previous is None)
        starts.append(None if unknown else _find_braking_start(points, previous, corner))
    return starts


def _braking_delta(distance: float | None, reference_distance: float | None) -> float | None:
    """Metres between the braking points, negative if the lap braked earlier than the reference.
    None if either lap did not brake for the corner."""
    if distance is None or reference_distance is None:
        return None
    return distance - reference_distance


def _find_braking_start(
    points: list[Point], previous: CornerSegment | None, corner: CornerSegment
) -> int | None:
    """Start of the main braking between the slowest points of the previous corner and this one."""
    first = 0
    if previous is not None:
        still_slowing = previous.apex_index >= previous.exit_index - 1
        first = previous.entry_index if still_slowing else previous.apex_index

    # Braking already under way at the first frame belongs to the previous corner
    zones = [zone for zone in _braking_zones(points, first, corner.apex_index) if zone[0] > first]
    if not zones:
        return None
    return max(zones, key=lambda zone: sum(points[i].brake for i in range(zone[0], zone[1] + 1)))[0]


def _braking_zones(points: list[Point], first: int, last: int) -> list[tuple[int, int]]:
    zones: list[tuple[int, int]] = []
    for i in range(first, last + 1):
        if points[i].brake <= BRAKE_PRESSED_PERCENT:
            continue
        if zones and i - zones[-1][1] <= BRAKE_RELEASE_GAP_FRAMES:
            zones[-1] = (zones[-1][0], i)
        else:
            zones.append((i, i))
    return zones


def _compute_delta(
    current: CornerSegment, reference: CornerSegment, brake_point_delta: float | None
) -> CornerDelta:
    time_delta = current.time_ms - reference.time_ms
    entry_speed_delta = current.entry_speed - reference.entry_speed
    apex_speed_delta = current.apex_speed - reference.apex_speed
    exit_speed_delta = current.exit_speed - reference.exit_speed

    return CornerDelta(
        corner_id=reference.corner_id,
        time_delta_ms=time_delta,
        entry_speed_delta=entry_speed_delta,
        apex_speed_delta=apex_speed_delta,
        exit_speed_delta=exit_speed_delta,
        brake_point_delta_m=brake_point_delta,
        max_brake_delta=current.max_brake - reference.max_brake,
        classification=_classify(
            time_delta, entry_speed_delta, apex_speed_delta, exit_speed_delta, brake_point_delta
        ),
    )


def _classify(
    time_delta: float,
    entry_speed_delta: float,
    apex_speed_delta: float,
    exit_speed_delta: float,
    brake_point_delta: float | None,
) -> str:
    if time_delta < -ON_PACE_THRESHOLD_MS:
        return "GAINED TIME"
    # Small losses keep their reason, because driving tips can be set to start below the threshold
    if time_delta <= 0:
        return "ON PACE"
    if brake_point_delta is not None and brake_point_delta < -BRAKE_POINT_THRESHOLD_M:
        return "BRAKED EARLY"
    if apex_speed_delta < -SPEED_THRESHOLD_KMH:
        return "SLOW APEX"
    if entry_speed_delta < -SPEED_THRESHOLD_KMH:
        return "SLOW ENTRY"
    if exit_speed_delta < -SPEED_THRESHOLD_KMH:
        return "SLOW EXIT"
    return "LOST TIME"
