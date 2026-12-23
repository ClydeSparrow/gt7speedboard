import math

import pytest

from sb.analysis.lap_comparator import AnchoredComparer
from sb.analysis.track_corners import LinePoint, corners_of_track, find_corners
from sb.laps import Lap
from test_lap_comparator import CRUISE_KMH, FIRST_CORNER, TWO_CORNERS, _between, _drive

SPARSE_FRAMES = 25  # about 20 m
BRANDS_HATCH = "Brands Hatch - Grand Prix Circuit"


def _track_corners(lap: Lap):
    points = lap.points[::SPARSE_FRAMES]
    return find_corners([LinePoint(p.position_x, p.position_z, math.atan2(p.velocity_x, p.velocity_z))
                         for p in points])


def _corner_ids(comparer: AnchoredComparer, lap: Lap) -> list[int]:
    return [corner.corner_id for corner in comparer.corners_of(lap).corners]


def test_should_keep_the_numbers_when_the_driver_makes_an_extra_corner() -> None:
    # Swerving on the first straight counts as turning when only the driven line is known
    swerving = _drive([(100, 0), (40, 12), (80, -24), (40, 12), (140, 0), *TWO_CORNERS[1:]])
    clean = _drive(TWO_CORNERS)

    on_track = AnchoredComparer(_track_corners(clean))

    assert len(AnchoredComparer().corners_of(swerving).corners) > 2
    assert _corner_ids(on_track, swerving) == _corner_ids(on_track, clean) == [1, 2]


def test_should_find_the_corners_where_the_road_turns() -> None:
    lap = _drive(TWO_CORNERS)
    length = sum(size for size, _ in TWO_CORNERS)

    first = _track_corners(lap)[0]

    assert (first.start_ratio * length, first.end_ratio * length) == pytest.approx(FIRST_CORNER, abs=20)


def test_should_use_the_driven_corners_of_an_incomplete_lap() -> None:
    lap = _drive(TWO_CORNERS)
    second_half = Lap(pts=lap.points[len(lap.points) // 2:])

    comparison = AnchoredComparer(_track_corners(lap)).corners_of(second_half)

    assert len(comparison.corners) == 1


def test_should_time_a_corner_of_the_track_from_the_braking() -> None:
    lap = _drive(TWO_CORNERS, _between(*FIRST_CORNER, 120.0, CRUISE_KMH), brake=_between(380, 420, 60.0))

    first = AnchoredComparer(_track_corners(lap)).corners_of(lap).corners[0]

    assert lap.points[first.entry_index].brake > 0
    assert lap.points[first.entry_index - 1].brake == 0


def test_should_number_a_reversed_track_from_the_other_end() -> None:
    forward, backward = corners_of_track(BRANDS_HATCH), corners_of_track(f"{BRANDS_HATCH} - reversed")

    assert len(forward) == len(backward) == 9
    assert backward[0].start_ratio == pytest.approx(1 - forward[-1].end_ratio, abs=0.01)


def test_should_have_no_corners_for_an_unknown_track() -> None:
    assert corners_of_track("Brands Hatch") == ()
