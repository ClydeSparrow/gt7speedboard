from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sb.analysis.corner_segmenter import CornerSegment, segment_corners

if TYPE_CHECKING:
    from sb.laps import Lap

MAX_MATCH_DISTANCE_FRAMES = 120
BRAKE_POINT_THRESHOLD_M = 5.0
SPEED_THRESHOLD_KMH = 5.0
GAINED_TIME_THRESHOLD_MS = 50.0


@dataclass
class CornerDelta:
    corner_id: int
    time_delta_ms: float
    entry_speed_delta: float
    apex_speed_delta: float
    exit_speed_delta: float
    brake_point_delta_m: float
    max_brake_delta: float
    classification: str


def compare_corners(
    current_corners: list[CornerSegment],
    current_lap: Lap,
    reference_lap: Lap | None,
    reference_corners: list[CornerSegment] | None = None,
) -> list[CornerDelta]:
    if reference_lap is None or not current_corners:
        return []

    if reference_corners is None:
        reference_corners = segment_corners(reference_lap.points)

    if not reference_corners:
        return []

    deltas: list[CornerDelta] = []
    for current_corner in current_corners:
        ref_corner = _match_corner(
            current_corner, current_lap, reference_lap, reference_corners
        )
        if ref_corner is None:
            continue

        delta = _compute_delta(
            current_corner, ref_corner, current_lap, reference_lap
        )
        deltas.append(delta)

    return deltas


def _match_corner(
    current_corner: CornerSegment,
    current_lap: Lap,
    reference_lap: Lap,
    reference_corners: list[CornerSegment],
) -> CornerSegment | None:
    entry_point = current_lap.points[current_corner.entry_index]
    _, ref_index, _ = reference_lap.findClosestPointNoLimit(entry_point)

    best_corner = None
    best_distance = MAX_MATCH_DISTANCE_FRAMES + 1

    for ref_corner in reference_corners:
        frame_distance = abs(ref_corner.entry_index - ref_index)
        if frame_distance < best_distance:
            best_distance = frame_distance
            best_corner = ref_corner

    if best_distance > MAX_MATCH_DISTANCE_FRAMES:
        return None

    return best_corner


def _compute_delta(
    current: CornerSegment,
    reference: CornerSegment,
    current_lap: Lap,
    reference_lap: Lap,
) -> CornerDelta:
    time_delta = current.time_ms - reference.time_ms
    entry_speed_delta = current.entry_speed - reference.entry_speed
    apex_speed_delta = current.apex_speed - reference.apex_speed
    exit_speed_delta = current.exit_speed - reference.exit_speed
    max_brake_delta = current.max_brake - reference.max_brake

    brake_point_delta = _compute_brake_point_delta(
        current, current_lap, reference, reference_lap
    )

    classification = _classify(
        time_delta, entry_speed_delta, apex_speed_delta,
        exit_speed_delta, brake_point_delta,
    )

    return CornerDelta(
        corner_id=current.corner_id,
        time_delta_ms=time_delta,
        entry_speed_delta=entry_speed_delta,
        apex_speed_delta=apex_speed_delta,
        exit_speed_delta=exit_speed_delta,
        brake_point_delta_m=brake_point_delta,
        max_brake_delta=max_brake_delta,
        classification=classification,
    )


def _compute_brake_point_delta(
    current: CornerSegment,
    current_lap: Lap,
    reference: CornerSegment,
    reference_lap: Lap,
) -> float:
    current_entry_point = current_lap.points[current.entry_index]
    _, ref_matched_index, _ = reference_lap.findClosestPointNoLimit(
        current_entry_point
    )

    index_diff = ref_matched_index - reference.entry_index
    avg_point_distance = _average_point_spacing(reference, reference_lap)

    return index_diff * avg_point_distance


def _average_point_spacing(
    corner: CornerSegment,
    lap: Lap,
) -> float:
    frame_count = corner.exit_index - corner.entry_index
    if frame_count <= 0:
        return 0.0
    return corner.distance_m / frame_count


def _classify(
    time_delta: float,
    entry_speed_delta: float,
    apex_speed_delta: float,
    exit_speed_delta: float,
    brake_point_delta: float,
) -> str:
    if brake_point_delta < -BRAKE_POINT_THRESHOLD_M:
        return "BRAKED EARLY"
    if apex_speed_delta < -SPEED_THRESHOLD_KMH:
        return "SLOW APEX"
    if entry_speed_delta < -SPEED_THRESHOLD_KMH:
        return "SLOW ENTRY"
    if exit_speed_delta < -SPEED_THRESHOLD_KMH:
        return "SLOW EXIT"
    if time_delta > 0:
        return "LOST TIME"
    if time_delta < -GAINED_TIME_THRESHOLD_MS:
        return "GAINED TIME"
    return "ON PACE"
