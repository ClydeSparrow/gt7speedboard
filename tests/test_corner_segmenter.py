import math
from types import SimpleNamespace
from typing import List, Tuple

import pytest

from sb.analysis.corner_segmenter import (
    DOUBLE_APEX_MERGE_FRAMES,
    LOW_SPEED_CUTOFF_KMH,
    MIN_LAP_POINTS,
    MS_PER_FRAME,
    TELEMETRY_FPS,
    CornerSegment,
    segment_corners,
)


def _make_point(
    *,
    car_speed: float = 0.0,
    brake: float = 0.0,
    throttle: float = 0.0,
    velocity_x: float = 0.0,
    velocity_y: float = 0.0,
    velocity_z: float = 0.0,
    position_x: float = 0.0,
    position_y: float = 0.0,
    position_z: float = 0.0,
) -> SimpleNamespace:
    return SimpleNamespace(
        car_speed=car_speed,
        brake=brake,
        throttle=throttle,
        velocity_x=velocity_x,
        velocity_y=velocity_y,
        velocity_z=velocity_z,
        position_x=position_x,
        position_y=position_y,
        position_z=position_z,
    )


def _make_points(
    segments: List[Tuple[int, float, float, float, float, float]],
) -> list:
    """Build Point-like objects with smooth heading interpolation.

    Each segment: (num_frames, start_heading_deg, end_heading_deg, speed_kmh, throttle, brake).
    Heading interpolates linearly from start to end over the segment frames.
    """
    points = []
    pos_x, pos_z = 0.0, 0.0
    dt = 1.0 / TELEMETRY_FPS

    for num_frames, start_deg, end_deg, speed_kmh, throttle, brake in segments:
        speed_ms = speed_kmh / 3.6
        for f in range(num_frames):
            t = f / max(num_frames - 1, 1)
            heading_deg = start_deg + (end_deg - start_deg) * t
            heading_rad = math.radians(heading_deg)
            vx = speed_ms * math.sin(heading_rad)
            vz = speed_ms * math.cos(heading_rad)
            points.append(_make_point(
                car_speed=speed_kmh,
                brake=brake,
                throttle=throttle,
                velocity_x=vx,
                velocity_y=0.0,
                velocity_z=vz,
                position_x=pos_x,
                position_y=0.0,
                position_z=pos_z,
            ))
            pos_x += vx * dt
            pos_z += vz * dt

    return points


@pytest.fixture
def straight_points():
    return _make_points([
        (120, 0.0, 0.0, 200.0, 100.0, 0.0),
    ])


@pytest.fixture
def braking_corner_points():
    return _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (40, 0.0, 90.0, 100.0, 20.0, 40.0),
        (10, 90.0, 90.0, 120.0, 100.0, 0.0),
        (30, 90.0, 90.0, 200.0, 100.0, 0.0),
    ])


def test_should_return_empty_for_short_lap():
    points = _make_points([
        (MIN_LAP_POINTS - 1, 0.0, 0.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert result == []


def test_should_return_empty_for_empty_input():
    result = segment_corners([])

    assert result == []


@pytest.mark.parametrize("num_points", [1, 10, 30, 59])
def test_should_return_empty_for_various_short_laps(num_points):
    points = [_make_point(car_speed=100.0, throttle=100.0, velocity_z=27.8)] * num_points

    result = segment_corners(points)

    assert result == []


def test_should_detect_no_corners_on_straight(straight_points):
    result = segment_corners(straight_points)

    assert result == []


def test_should_detect_corner_with_braking(braking_corner_points):
    result = segment_corners(braking_corner_points)

    assert len(result) == 1
    corner = result[0]
    assert corner.entry_speed > corner.apex_speed
    assert corner.max_brake > 0


def test_should_detect_lift_off_corner_without_braking():
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (40, 0.0, 90.0, 140.0, 50.0, 0.0),
        (10, 90.0, 90.0, 160.0, 100.0, 0.0),
        (30, 90.0, 90.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) == 1
    assert result[0].max_brake == 0


def test_should_detect_flat_out_kink():
    points = _make_points([
        (40, 0.0, 0.0, 250.0, 100.0, 0.0),
        (30, 0.0, 20.0, 250.0, 100.0, 0.0),
        (40, 20.0, 20.0, 250.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) == 1


def test_should_separate_chicane_elements():
    straight_gap = 50
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        # Corner 1: turn left 40 deg
        (30, 0.0, -40.0, 120.0, 30.0, 40.0),
        (10, -40.0, -40.0, 150.0, 100.0, 0.0),
        (straight_gap, -40.0, -40.0, 200.0, 100.0, 0.0),
        # Corner 2: turn right 40 deg
        (30, -40.0, 0.0, 120.0, 30.0, 40.0),
        (10, 0.0, 0.0, 150.0, 100.0, 0.0),
        (straight_gap, 0.0, 0.0, 200.0, 100.0, 0.0),
        # Corner 3: turn left 40 deg
        (30, 0.0, -40.0, 120.0, 30.0, 40.0),
        (10, -40.0, -40.0, 150.0, 100.0, 0.0),
        (30, -40.0, -40.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) == 3
    assert result[0].corner_id == 1
    assert result[1].corner_id == 2
    assert result[2].corner_id == 3


def test_should_merge_double_apex_corner():
    tiny_gap = DOUBLE_APEX_MERGE_FRAMES - 2
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (20, 0.0, 40.0, 100.0, 20.0, 50.0),
        (tiny_gap, 40.0, 45.0, 120.0, 70.0, 0.0),
        (20, 45.0, 90.0, 100.0, 20.0, 50.0),
        (10, 90.0, 90.0, 150.0, 100.0, 0.0),
        (30, 90.0, 90.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) == 1


def test_should_filter_noise_on_straight():
    points = []
    pos_x, pos_z = 0.0, 0.0
    dt = 1.0 / TELEMETRY_FPS
    speed_ms = 200.0 / 3.6

    for i in range(120):
        noise_deg = 0.3 * math.sin(i * 0.5)
        heading_rad = math.radians(noise_deg)
        vx = speed_ms * math.sin(heading_rad)
        vz = speed_ms * math.cos(heading_rad)
        points.append(_make_point(
            car_speed=200.0,
            brake=0.0,
            throttle=100.0,
            velocity_x=vx,
            velocity_z=vz,
            position_x=pos_x,
            position_z=pos_z,
        ))
        pos_x += vx * dt
        pos_z += vz * dt

    result = segment_corners(points)

    assert result == []


def test_should_filter_small_heading_change():
    points = _make_points([
        (40, 0.0, 0.0, 200.0, 100.0, 0.0),
        (30, 0.0, 5.0, 190.0, 80.0, 5.0),
        (40, 5.0, 5.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert result == []


def test_should_populate_all_segment_fields(braking_corner_points):
    result = segment_corners(braking_corner_points)

    assert len(result) >= 1
    corner = result[0]

    assert isinstance(corner, CornerSegment)
    assert corner.corner_id == 1
    assert corner.entry_index >= 0
    assert corner.apex_index >= corner.entry_index
    assert corner.exit_index >= corner.apex_index
    assert corner.entry_speed > 0
    assert corner.apex_speed > 0
    assert corner.exit_speed > 0
    assert corner.max_brake >= 0

    expected_frames = corner.exit_index - corner.entry_index
    assert corner.time_ms == pytest.approx(expected_frames * MS_PER_FRAME, rel=1e-6)
    assert corner.distance_m > 0


def test_should_have_monotonic_corner_ids():
    straight_gap = 50
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (30, 0.0, -40.0, 120.0, 30.0, 40.0),
        (10, -40.0, -40.0, 150.0, 100.0, 0.0),
        (straight_gap, -40.0, -40.0, 200.0, 100.0, 0.0),
        (30, -40.0, 0.0, 120.0, 30.0, 40.0),
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    ids = [c.corner_id for c in result]
    assert ids == list(range(1, len(result) + 1))


def test_should_set_apex_at_minimum_speed():
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (15, 0.0, 30.0, 150.0, 10.0, 50.0),
        (15, 30.0, 60.0, 70.0, 20.0, 30.0),
        (15, 60.0, 90.0, 120.0, 60.0, 5.0),
        (10, 90.0, 90.0, 160.0, 100.0, 0.0),
        (30, 90.0, 90.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) >= 1
    corner = result[0]
    apex_speed = points[corner.apex_index].car_speed
    for i in range(corner.entry_index, corner.exit_index + 1):
        assert points[i].car_speed >= apex_speed


def test_should_not_detect_corner_below_min_frames():
    points = _make_points([
        (40, 0.0, 0.0, 200.0, 100.0, 0.0),
        (8, 0.0, 30.0, 180.0, 50.0, 20.0),
        (40, 30.0, 30.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert result == []


def test_should_calculate_positive_distance(braking_corner_points):
    result = segment_corners(braking_corner_points)

    assert len(result) >= 1
    assert result[0].distance_m > 0


def test_should_calculate_positive_time(braking_corner_points):
    result = segment_corners(braking_corner_points)

    assert len(result) >= 1
    assert result[0].time_ms > 0


def test_should_ignore_stationary_heading_noise():
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (20, 0.0, 0.0, 0.0, 0.0, 0.0),
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert result == []


def test_should_detect_corner_entry_before_turning_zone(braking_corner_points):
    result = segment_corners(braking_corner_points)

    assert len(result) == 1
    corner = result[0]
    assert corner.entry_speed >= corner.apex_speed


@pytest.mark.parametrize(
    "total_heading_deg,expected_detected",
    [
        (5.0, False),
        (7.0, False),
        (12.0, True),
        (30.0, True),
        (90.0, True),
    ],
)
def test_should_respect_minimum_heading_threshold(total_heading_deg, expected_detected):
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (30, 0.0, total_heading_deg, 160.0, 40.0, 20.0),
        (30, total_heading_deg, total_heading_deg, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert (len(result) > 0) == expected_detected


def test_should_detect_corner_with_heading_wrap_around_at_north():
    points = _make_points([
        (30, 330.0, 330.0, 200.0, 100.0, 0.0),
        (40, 330.0, 390.0, 120.0, 30.0, 40.0),
        (10, 30.0, 30.0, 140.0, 100.0, 0.0),
        (30, 30.0, 30.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) == 1


def test_should_detect_corner_at_very_start_of_lap():
    points = _make_points([
        (40, 0.0, 90.0, 120.0, 30.0, 40.0),
        (10, 90.0, 90.0, 150.0, 100.0, 0.0),
        (30, 90.0, 90.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) >= 1


def test_should_detect_corner_at_very_end_of_lap():
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (40, 0.0, 90.0, 120.0, 30.0, 40.0),
    ])

    result = segment_corners(points)

    assert len(result) >= 1


def test_should_not_merge_opposite_direction_corners_with_small_gap():
    gap = DOUBLE_APEX_MERGE_FRAMES - 2
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (30, 0.0, 45.0, 100.0, 20.0, 50.0),
        (10, 45.0, 45.0, 130.0, 100.0, 0.0),
        (gap, 45.0, 45.0, 150.0, 100.0, 0.0),
        (30, 45.0, 0.0, 100.0, 20.0, 50.0),
        (10, 0.0, 0.0, 130.0, 100.0, 0.0),
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) == 2


def test_should_merge_same_direction_turns_within_merge_threshold():
    tiny_gap = DOUBLE_APEX_MERGE_FRAMES - 2
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (20, 0.0, 40.0, 100.0, 20.0, 50.0),
        (tiny_gap, 40.0, 45.0, 120.0, 70.0, 0.0),
        (20, 45.0, 90.0, 100.0, 20.0, 50.0),
        (10, 90.0, 90.0, 150.0, 100.0, 0.0),
        (30, 90.0, 90.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) == 1


def test_should_not_merge_same_direction_turns_beyond_merge_threshold():
    large_gap = 50
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (30, 0.0, 40.0, 100.0, 20.0, 50.0),
        (10, 40.0, 40.0, 150.0, 100.0, 0.0),
        (large_gap, 40.0, 40.0, 200.0, 100.0, 0.0),
        (30, 40.0, 90.0, 100.0, 20.0, 50.0),
        (10, 90.0, 90.0, 150.0, 100.0, 0.0),
        (30, 90.0, 90.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) >= 2


def test_should_return_empty_for_exactly_min_lap_points_straight():
    points = _make_points([
        (MIN_LAP_POINTS, 0.0, 0.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert result == []


def test_should_detect_multiple_diverse_corners_in_one_lap():
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (60, 0.0, 180.0, 60.0, 10.0, 60.0),
        (10, 180.0, 180.0, 80.0, 100.0, 0.0),
        (40, 180.0, 180.0, 250.0, 100.0, 0.0),
        (30, 180.0, 200.0, 240.0, 100.0, 0.0),
        (40, 200.0, 200.0, 250.0, 100.0, 0.0),
        (40, 200.0, 290.0, 100.0, 30.0, 40.0),
        (10, 290.0, 290.0, 120.0, 100.0, 0.0),
        (30, 290.0, 290.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) >= 3
    hairpin = result[0]
    kink = result[1]
    assert hairpin.apex_speed < kink.apex_speed


def test_should_have_no_braking_on_flat_out_kink():
    points = _make_points([
        (40, 0.0, 0.0, 250.0, 100.0, 0.0),
        (30, 0.0, 20.0, 250.0, 100.0, 0.0),
        (40, 20.0, 20.0, 250.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) == 1
    assert result[0].max_brake == 0


def test_should_have_ordered_corners_in_chicane():
    straight_gap = 50
    points = _make_points([
        (30, 0.0, 0.0, 200.0, 100.0, 0.0),
        (30, 0.0, -40.0, 120.0, 30.0, 40.0),
        (10, -40.0, -40.0, 150.0, 100.0, 0.0),
        (straight_gap, -40.0, -40.0, 200.0, 100.0, 0.0),
        (30, -40.0, 0.0, 120.0, 30.0, 40.0),
        (10, 0.0, 0.0, 150.0, 100.0, 0.0),
        (straight_gap, 0.0, 0.0, 200.0, 100.0, 0.0),
        (30, 0.0, -40.0, 120.0, 30.0, 40.0),
        (10, -40.0, -40.0, 150.0, 100.0, 0.0),
        (30, -40.0, -40.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert len(result) == 3
    for i in range(len(result) - 1):
        assert result[i].exit_index < result[i + 1].entry_index


def test_should_not_create_phantom_corners_from_low_speed_transition():
    low_speed = LOW_SPEED_CUTOFF_KMH - 1.0
    high_speed = LOW_SPEED_CUTOFF_KMH + 20.0
    points = _make_points([
        (30, 0.0, 0.0, low_speed, 0.0, 0.0),
        (30, 0.0, 45.0, low_speed, 0.0, 0.0),
        (30, 45.0, 45.0, high_speed, 100.0, 0.0),
        (30, 45.0, 45.0, 200.0, 100.0, 0.0),
    ])

    result = segment_corners(points)

    assert result == []
