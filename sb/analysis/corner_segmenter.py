from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sb.gt7telepoint import Point

TELEMETRY_FPS = 59.94
MS_PER_FRAME = 1000.0 / TELEMETRY_FPS

# Heading-based detection
HEADING_RATE_THRESHOLD_DEG_S = 1.5
MIN_HEADING_CHANGE_DEG = 8.0
SMOOTHING_WINDOW = 5
MIN_TURNING_FRAMES = 8
DIRECTION_REVERSAL_GAP_FRAMES = 6
LOW_SPEED_CUTOFF_KMH = 5.0

# Entry/exit refinement
ENTRY_LOOKBACK_FRAMES = 30
EXIT_LOOKFORWARD_FRAMES = 15
SUSTAINED_THROTTLE_FRAMES = 5

# Merge policy
DOUBLE_APEX_MERGE_FRAMES = 10
MIN_STRAIGHT_HEADING_FRAMES = 12

# General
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

    rates = _compute_heading_rates(lap_points)
    smoothed = _smooth_rates(rates)

    raw_corners = _detect_raw_corners(
        lap_points, smoothed, brake_threshold, throttle_threshold, min_corner_frames
    )
    if not raw_corners:
        return []

    merged = _merge_chicanes(raw_corners, lap_points, smoothed)
    return _build_segments(merged, lap_points)


def segment_at_zones(
    lap_points: list[Point],
    zones: list[tuple[int, int, int]],
    brake_threshold: float = 5.0,
    throttle_threshold: float = 80.0,
) -> list[CornerSegment]:
    """Corners at known places, given as number, first and last frame of the turning. As in
    segment_corners(), a corner begins where the driver lifts and ends back on the throttle."""
    corners: list[CornerSegment] = []
    for corner_id, zone_start, zone_end in zones:
        entry = _refine_entry(lap_points, zone_start, brake_threshold, throttle_threshold)
        if corners:  # quick turns can be driven without any throttle in between
            entry = max(entry, min(corners[-1].exit_index, zone_start))
        exit_index = _refine_exit(lap_points, zone_end, throttle_threshold, len(lap_points))
        apex = _find_min_speed_index(lap_points, entry, exit_index)
        corners.append(_build_single_segment(corner_id, entry, apex, exit_index, lap_points))
    return corners


def _compute_heading(point: Point) -> float:
    return math.atan2(point.velocity_x, point.velocity_z)


def _wrap_angle(delta: float) -> float:
    if delta > math.pi:
        delta -= 2 * math.pi
    elif delta < -math.pi:
        delta += 2 * math.pi
    return delta


def _compute_heading_rates(points: list[Point]) -> list[float]:
    rates: list[float] = [0.0]
    for i in range(1, len(points)):
        if (points[i].car_speed < LOW_SPEED_CUTOFF_KMH
                or points[i - 1].car_speed < LOW_SPEED_CUTOFF_KMH):
            rates.append(0.0)
            continue

        h1 = _compute_heading(points[i - 1])
        h2 = _compute_heading(points[i])
        delta = _wrap_angle(h2 - h1)

        rates.append(math.degrees(delta) * TELEMETRY_FPS)

    return rates


def _smooth_rates(
    rates: list[float], window: int = SMOOTHING_WINDOW
) -> list[float]:
    n = len(rates)
    half = window // 2
    smoothed: list[float] = []

    for i in range(n):
        start = max(0, i - half)
        end = min(n, i + half + 1)
        smoothed.append(sum(rates[start:end]) / (end - start))

    return smoothed


def _detect_turning_zones(
    smooth_rates: list[float], points: list[Point]
) -> list[tuple[int, int]]:
    turning = [abs(r) > HEADING_RATE_THRESHOLD_DEG_S for r in smooth_rates]
    raw_zones = _group_contiguous(turning)
    split_zones = _split_at_reversals(raw_zones, smooth_rates)
    return _filter_zones(split_zones, smooth_rates)


def _group_contiguous(flags: list[bool]) -> list[tuple[int, int]]:
    zones: list[tuple[int, int]] = []
    start = None

    for i, on in enumerate(flags):
        if on and start is None:
            start = i
        elif not on and start is not None:
            zones.append((start, i - 1))
            start = None

    if start is not None:
        zones.append((start, len(flags) - 1))

    return zones


def _split_at_reversals(
    zones: list[tuple[int, int]], rates: list[float]
) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []

    for start, end in zones:
        splits = _find_reversal_splits(rates, start, end)
        if not splits:
            result.append((start, end))
            continue

        prev = start
        for s in splits:
            if s > prev:
                result.append((prev, s - 1))
            prev = s
        if prev <= end:
            result.append((prev, end))

    return result


def _find_reversal_splits(
    rates: list[float], start: int, end: int
) -> list[int]:
    splits: list[int] = []
    sign = 1 if rates[start] >= 0 else -1
    opposite_run = 0

    for i in range(start + 1, end + 1):
        current_sign = 1 if rates[i] >= 0 else -1
        if current_sign != sign:
            opposite_run += 1
        else:
            opposite_run = 0

        if opposite_run >= DIRECTION_REVERSAL_GAP_FRAMES:
            split_point = i - DIRECTION_REVERSAL_GAP_FRAMES + 1
            splits.append(split_point)
            sign = current_sign
            opposite_run = 0

    return splits


def _filter_zones(
    zones: list[tuple[int, int]], rates: list[float]
) -> list[tuple[int, int]]:
    filtered: list[tuple[int, int]] = []

    for start, end in zones:
        if end - start + 1 < MIN_TURNING_FRAMES:
            continue
        cumulative = sum(rates[start:end + 1]) / TELEMETRY_FPS
        if abs(cumulative) < MIN_HEADING_CHANGE_DEG:
            continue
        filtered.append((start, end))

    return filtered


def _refine_entry(
    points: list[Point],
    zone_start: int,
    brake_threshold: float,
    throttle_threshold: float,
) -> int:
    earliest = max(0, zone_start - ENTRY_LOOKBACK_FRAMES)

    for i in range(zone_start - 1, earliest - 1, -1):
        if points[i].brake > brake_threshold:
            continue
        if points[i].throttle > throttle_threshold:
            return i + 1

    return earliest


def _refine_exit(
    points: list[Point],
    zone_end: int,
    throttle_threshold: float,
    num_points: int,
) -> int:
    limit = min(num_points, zone_end + EXIT_LOOKFORWARD_FRAMES + 1)

    for i in range(zone_end, limit):
        if _is_sustained_throttle(points, i, throttle_threshold, num_points):
            return i

    return min(zone_end, num_points - 1)


def _detect_raw_corners(
    points: list[Point],
    smoothed: list[float],
    brake_threshold: float,
    throttle_threshold: float,
    min_corner_frames: int,
) -> list[tuple[int, int, int]]:
    zones = _detect_turning_zones(smoothed, points)

    corners: list[tuple[int, int, int]] = []
    num_points = len(points)

    for zone_start, zone_end in zones:
        entry = _refine_entry(points, zone_start, brake_threshold, throttle_threshold)
        exit_idx = _refine_exit(points, zone_end, throttle_threshold, num_points)

        if exit_idx - entry < min_corner_frames:
            continue

        apex = _find_min_speed_index(points, entry, exit_idx)
        corners.append((entry, apex, exit_idx))

    return corners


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
    smoothed: list[float],
) -> list[tuple[int, int, int]]:
    if not corners:
        return []

    merged: list[tuple[int, int, int]] = [corners[0]]

    for entry, apex, exit_idx in corners[1:]:
        prev_entry, prev_apex, prev_exit = merged[-1]
        gap = entry - prev_exit

        if gap < 0 and _same_direction(smoothed, prev_entry, prev_exit, entry, exit_idx):
            combined_apex = _find_min_speed_index(points, prev_entry, exit_idx)
            merged[-1] = (prev_entry, combined_apex, exit_idx)
        elif gap >= 0 and gap < DOUBLE_APEX_MERGE_FRAMES and _should_merge(
            smoothed, prev_exit, entry, prev_entry, exit_idx
        ):
            combined_apex = _find_min_speed_index(points, prev_entry, exit_idx)
            merged[-1] = (prev_entry, combined_apex, exit_idx)
        else:
            merged.append((entry, apex, exit_idx))

    return merged


def _should_merge(
    smoothed: list[float],
    gap_start: int,
    gap_end: int,
    prev_entry: int,
    next_exit: int,
) -> bool:
    prev_sign = _dominant_sign(smoothed, prev_entry, gap_start)
    next_sign = _dominant_sign(smoothed, gap_end, next_exit)
    if prev_sign != next_sign:
        return False

    half_threshold = HEADING_RATE_THRESHOLD_DEG_S / 2.0
    low_count = sum(
        1 for i in range(gap_start, gap_end)
        if abs(smoothed[i]) < half_threshold
    )
    return low_count < MIN_STRAIGHT_HEADING_FRAMES


def _same_direction(
    smoothed: list[float],
    prev_entry: int,
    prev_exit: int,
    next_entry: int,
    next_exit: int,
) -> bool:
    prev_sign = _dominant_sign(smoothed, prev_entry, prev_exit)
    next_sign = _dominant_sign(smoothed, next_entry, next_exit)
    return prev_sign == next_sign


def _dominant_sign(rates: list[float], start: int, end: int) -> int:
    total = sum(rates[start:end + 1])
    return 1 if total >= 0 else -1


def _find_min_speed_index(
    points: list[Point], start: int, end: int
) -> int:
    return min(range(start, end + 1), key=lambda i: points[i].car_speed)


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
