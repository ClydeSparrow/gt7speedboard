from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sb.gt7telepoint import Point

TELEMETRY_FPS = 59.94
MS_PER_FRAME = 1000.0 / TELEMETRY_FPS
CHICANE_MERGE_FRAMES = 30
SUSTAINED_THROTTLE_FRAMES = 5
STRAIGHT_LOOKBACK_FRAMES = 10
MIN_LAP_POINTS = 60


@dataclass
class CornerSegment:
    corner_id: int
    entry_index: int
    apex_index: int
    exit_index: int
    entry_speed: float
    apex_speed: float
    exit_speed: float
    max_brake: float
    time_ms: float
    distance_m: float


def segment_corners(
    lap_points: list[Point],
    brake_threshold: float = 5.0,
    throttle_threshold: float = 80.0,
    min_corner_frames: int = 15,
) -> list[CornerSegment]:
    if len(lap_points) < MIN_LAP_POINTS:
        return []

    raw_corners = _detect_raw_corners(
        lap_points, brake_threshold, throttle_threshold, min_corner_frames
    )
    if not raw_corners:
        return []

    merged = _merge_chicanes(raw_corners, lap_points)
    return _build_segments(merged, lap_points)


def _was_on_straight(
    points: list[Point],
    index: int,
    throttle_threshold: float,
) -> bool:
    lookback = min(STRAIGHT_LOOKBACK_FRAMES, index)
    if lookback == 0:
        return True
    return any(
        points[i].throttle > throttle_threshold
        for i in range(index - lookback, index)
    )


def _detect_raw_corners(
    points: list[Point],
    brake_threshold: float,
    throttle_threshold: float,
    min_corner_frames: int,
) -> list[tuple[int, int, int]]:
    """Returns list of (entry_index, apex_index, exit_index) tuples."""
    corners: list[tuple[int, int, int]] = []
    i = 1
    num_points = len(points)

    while i < num_points:
        if not _is_brake_on_event(points, i, brake_threshold, throttle_threshold):
            i += 1
            continue

        entry_index = i
        apex_index = _find_apex(points, entry_index, throttle_threshold, num_points)
        exit_index = _find_exit(points, apex_index, throttle_threshold, num_points)

        if exit_index - entry_index < min_corner_frames:
            i = exit_index + 1
            continue

        corners.append((entry_index, apex_index, exit_index))
        i = exit_index + 1

    return corners


def _is_brake_on_event(
    points: list[Point],
    index: int,
    brake_threshold: float,
    throttle_threshold: float,
) -> bool:
    if points[index].brake <= brake_threshold:
        return False
    if points[index - 1].brake > brake_threshold:
        return False
    return _was_on_straight(points, index, throttle_threshold)


def _find_apex(
    points: list[Point],
    entry_index: int,
    throttle_threshold: float,
    num_points: int,
) -> int:
    min_speed = points[entry_index].car_speed
    apex = entry_index

    for i in range(entry_index + 1, num_points):
        if points[i].car_speed < min_speed:
            min_speed = points[i].car_speed
            apex = i
        if _is_sustained_throttle(points, i, throttle_threshold, num_points):
            break

    return apex


def _find_exit(
    points: list[Point],
    apex_index: int,
    throttle_threshold: float,
    num_points: int,
) -> int:
    for i in range(apex_index, num_points):
        if _is_sustained_throttle(points, i, throttle_threshold, num_points):
            return i

    return num_points - 1


def _is_sustained_throttle(
    points: list[Point],
    index: int,
    throttle_threshold: float,
    num_points: int,
) -> bool:
    end = min(index + SUSTAINED_THROTTLE_FRAMES, num_points)
    if end - index < SUSTAINED_THROTTLE_FRAMES:
        return False
    return all(
        points[j].throttle > throttle_threshold
        for j in range(index, end)
    )


def _merge_chicanes(
    corners: list[tuple[int, int, int]],
    points: list[Point],
) -> list[tuple[int, int, int]]:
    if not corners:
        return []

    merged: list[tuple[int, int, int]] = [corners[0]]

    for entry, apex, exit_idx in corners[1:]:
        prev_entry, prev_apex, prev_exit = merged[-1]
        if entry - prev_exit <= CHICANE_MERGE_FRAMES:
            combined_apex = _find_min_speed_index(points, prev_entry, exit_idx)
            merged[-1] = (prev_entry, combined_apex, exit_idx)
        else:
            merged.append((entry, apex, exit_idx))

    return merged


def _find_min_speed_index(
    points: list[Point], start: int, end: int
) -> int:
    min_speed = points[start].car_speed
    min_idx = start
    for i in range(start + 1, end + 1):
        if points[i].car_speed < min_speed:
            min_speed = points[i].car_speed
            min_idx = i
    return min_idx


def _calculate_distance(
    points: list[Point], start: int, end: int
) -> float:
    return sum(
        _point_distance(points[i], points[i + 1])
        for i in range(start, end)
    )


def _point_distance(p1: Point, p2: Point) -> float:
    return math.sqrt(
        (p1.position_x - p2.position_x) ** 2
        + (p1.position_y - p2.position_y) ** 2
        + (p1.position_z - p2.position_z) ** 2
    )


def _build_segments(
    corners: list[tuple[int, int, int]],
    points: list[Point],
) -> list[CornerSegment]:
    return [
        _build_single_segment(corner_id, entry, apex, exit_idx, points)
        for corner_id, (entry, apex, exit_idx) in enumerate(corners, start=1)
    ]


def _build_single_segment(
    corner_id: int,
    entry: int,
    apex: int,
    exit_idx: int,
    points: list[Point],
) -> CornerSegment:
    frame_count = exit_idx - entry
    return CornerSegment(
        corner_id=corner_id,
        entry_index=entry,
        apex_index=apex,
        exit_index=exit_idx,
        entry_speed=points[entry].car_speed,
        apex_speed=points[apex].car_speed,
        exit_speed=points[exit_idx].car_speed,
        max_brake=max(points[i].brake for i in range(entry, exit_idx + 1)),
        time_ms=frame_count * MS_PER_FRAME,
        distance_m=_calculate_distance(points, entry, exit_idx),
    )
