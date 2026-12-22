import math
from collections.abc import Callable
from types import SimpleNamespace

import pytest

from sb.analysis import lap_comparator
from sb.analysis.coaching_generator import generate_coaching_messages
from sb.analysis.corner_segmenter import TELEMETRY_FPS
from sb.analysis.lap_comparator import AnchoredComparer, CornerComparer, LapComparison
from sb.laps import Lap

CRUISE_KMH = 180.0
SUB_FRAME_MS = 3.0
ONE_FRAME_AT_CRUISE_M = CRUISE_KMH / 3.6 / TELEMETRY_FPS
STEP_M = 0.1

Track = list[tuple[float, float]]  # (length in metres, change of heading in degrees)
Profile = Callable[[float], float]  # value at a distance along the track centre

TWO_CORNERS: Track = [(400, 0), (100, 90), (400, 0), (100, 90), (400, 0)]
FIRST_CORNER = (400, 500)
SECOND_CORNER = (900, 1000)
HAIRPIN_LEGS_12_M_APART: Track = [(400, 0), (19, 180), (200, 0), (100, -90), (300, 0)]
OVAL_DRIVEN_TWICE: Track = 2 * [(400, 0), (100, 180), (400, 0), (100, 180)]


def _constant(value: float) -> Profile:
    return lambda distance: value


def _between(start: float, end: float, inside: float, outside: float = 0.0) -> Profile:
    return lambda distance: inside if start <= distance < end else outside


def _centre_line(track: Track) -> list[tuple[float, float, float]]:
    line, x, z, heading = [], 0.0, 0.0, 0.0
    for length, turn in track:
        steps = round(length / STEP_M)
        for _ in range(steps):
            line.append((x, z, heading))
            heading += math.radians(turn) / steps
            x += math.sin(heading) * STEP_M
            z += math.cos(heading) * STEP_M
    return line


def _drive(
    track: Track,
    speed: Profile = _constant(CRUISE_KMH),
    brake: Profile = _constant(0.0),
    lateral: Profile = _constant(0.0),
) -> Lap:
    line = _centre_line(track)
    points, distance = [], 0.0
    while distance < (len(line) - 1) * STEP_M:
        x, z, heading = line[int(distance / STEP_M)]
        ahead = distance % STEP_M
        offset, metres_per_second = lateral(distance), speed(distance) / 3.6
        points.append(SimpleNamespace(
            position_x=x + ahead * math.sin(heading) + offset * math.cos(heading),
            position_y=0.0,
            position_z=z + ahead * math.cos(heading) - offset * math.sin(heading),
            velocity_x=metres_per_second * math.sin(heading),
            velocity_y=0.0,
            velocity_z=metres_per_second * math.cos(heading),
            car_speed=speed(distance),
            brake=brake(distance),
            throttle=0.0 if brake(distance) > 0 else 100.0,
        ))
        distance += metres_per_second / TELEMETRY_FPS
    return Lap(time=len(points) * 1000 / TELEMETRY_FPS, pts=points)


def _compare(lap: Lap, reference: Lap) -> LapComparison:
    return CornerComparer().compare(lap, reference)


@pytest.mark.parametrize("braking_start, expected_output", [(330, -40), (385, 15)])
def test_should_report_braking_shift_without_time_change_at_equal_pace(braking_start, expected_output):
    same_pace = _between(420, 480, 120.0, CRUISE_KMH)
    reference = _drive(TWO_CORNERS, same_pace, brake=_between(370, 420, 60.0))
    lap = _drive(TWO_CORNERS, same_pace, brake=_between(braking_start, 420, 60.0))

    first, second = _compare(lap, reference).deltas

    assert first.brake_point_delta_m == pytest.approx(expected_output, abs=2 * ONE_FRAME_AT_CRUISE_M)
    assert [first.time_delta_ms, second.time_delta_ms] == pytest.approx([0, 0], abs=SUB_FRAME_MS)


def test_should_measure_known_time_loss_only_in_the_slower_corner():
    slow_kmh = 150.0
    length = SECOND_CORNER[1] - SECOND_CORNER[0]
    loss_ms = 1000 * 3.6 * (length / slow_kmh - length / CRUISE_KMH)
    lap = _drive(TWO_CORNERS, speed=_between(*SECOND_CORNER, slow_kmh, CRUISE_KMH))

    deltas = _compare(lap, _drive(TWO_CORNERS)).deltas

    assert [d.time_delta_ms for d in deltas] == pytest.approx([0, loss_ms], abs=SUB_FRAME_MS)


def test_should_not_label_a_faster_corner_as_a_loss_when_braking_was_earlier():
    reference = _drive(TWO_CORNERS, _between(*FIRST_CORNER, 120.0, CRUISE_KMH), brake=_between(380, 420, 60.0))
    lap = _drive(TWO_CORNERS, _between(*FIRST_CORNER, 150.0, CRUISE_KMH), brake=_between(340, 420, 60.0))

    first = _compare(lap, reference).deltas[0]

    assert first.brake_point_delta_m < -lap_comparator.BRAKE_POINT_THRESHOLD_M
    assert first.classification == "GAINED TIME"


@pytest.mark.parametrize("lateral", [-7.0, 7.0])
def test_should_stay_on_the_right_leg_of_a_narrow_hairpin(lateral):
    reference = _drive(HAIRPIN_LEGS_12_M_APART)
    lap = _drive(HAIRPIN_LEGS_12_M_APART, lateral=_constant(lateral))

    comparison = _compare(lap, reference)

    own_corners = _compare(reference, reference).corners
    assert [c.entry_index for c in comparison.corners] == pytest.approx(
        [c.entry_index for c in own_corners], abs=1)
    assert [d.time_delta_ms for d in comparison.deltas] == pytest.approx([0, 0], abs=SUB_FRAME_MS)


def test_should_give_no_delta_for_a_corner_driven_off_the_track():
    off_track = _between(420, 480, 30.0)
    lap = _drive(TWO_CORNERS, lateral=off_track)

    comparison = _compare(lap, _drive(TWO_CORNERS))

    assert comparison.corner_count == 2
    assert [d.corner_id for d in comparison.deltas] == [2]


def test_should_not_match_a_missed_corner_with_a_later_pass_of_the_same_place():
    lap = _drive(OVAL_DRIVEN_TWICE, lateral=_between(390, 510, -30.0))

    comparison = _compare(lap, _drive(OVAL_DRIVEN_TWICE))

    assert [d.corner_id for d in comparison.deltas] == [2, 3, 4]


def test_should_coach_a_flat_out_corner_without_a_braking_point():
    lap = _drive(TWO_CORNERS, speed=_between(*FIRST_CORNER, 150.0, CRUISE_KMH))

    comparison = _compare(lap, _drive(TWO_CORNERS))
    messages = generate_coaching_messages(comparison.deltas, comparison.corners, lap.points)

    assert [d.brake_point_delta_m for d in comparison.deltas] == [None, None]
    assert [(m.corner_id, m.text) for m in messages] == [(1, "CARRY SPEED")]


def test_should_find_reference_corners_again_only_for_a_new_reference(monkeypatch):
    segmented = []
    segment_corners = lap_comparator.segment_corners
    monkeypatch.setattr(lap_comparator, "segment_corners",
                        lambda points: segmented.append(points) or segment_corners(points))
    comparer = CornerComparer()
    first, second = _drive(TWO_CORNERS), _drive(TWO_CORNERS[:3])

    for lap in (_drive(TWO_CORNERS), _drive(TWO_CORNERS)):
        comparer.compare(lap, first)
    comparison = comparer.compare(first, second)

    assert [id(points) for points in segmented] == [id(first.points), id(second.points)]
    assert comparison.corner_count == 1


def test_should_not_compare_with_an_invalid_reference():
    reference = _drive(TWO_CORNERS)
    reference.valid = False

    comparison = _compare(_drive(TWO_CORNERS), reference)

    assert (comparison.corner_count, comparison.deltas) == (2, [])


def test_should_keep_corner_numbers_of_the_anchor_whichever_laps_are_compared():
    anchor = _drive(TWO_CORNERS)
    straight_first = _drive([(400, 1), (100, 89), *TWO_CORNERS[2:]], speed=_between(*SECOND_CORNER, 120, CRUISE_KMH))
    slow_first = _drive(TWO_CORNERS, speed=_between(*FIRST_CORNER, 120, CRUISE_KMH))
    comparer = AnchoredComparer()

    forward = comparer.compare(slow_first, straight_first, anchor)
    backward = comparer.compare(straight_first, slow_first, anchor)

    assert [delta.corner_id for delta in forward.deltas] == [1, 2]
    assert forward.deltas[0].time_delta_ms > 0 > forward.deltas[1].time_delta_ms
    assert [d.time_delta_ms for d in backward.deltas] == [-d.time_delta_ms for d in forward.deltas]


def test_should_compare_with_the_anchor_like_the_corner_comparer():
    anchor = _drive(TWO_CORNERS, brake=_between(370, 420, 80))
    lap = _drive(TWO_CORNERS, speed=_between(*FIRST_CORNER, 150, CRUISE_KMH), brake=_between(330, 420, 80))

    assert AnchoredComparer().compare(lap, anchor, anchor) == _compare(lap, anchor)


def test_should_tell_which_of_two_laps_left_the_track():
    anchor = _drive(TWO_CORNERS)
    wide = _drive(TWO_CORNERS, lateral=_between(*FIRST_CORNER, 30))
    comparer = AnchoredComparer()

    wide_selected = comparer.compare(wide, anchor, anchor)
    wide_compared = comparer.compare(anchor, wide, anchor)

    assert [corner.corner_id for corner in wide_selected.corners] == [2]
    assert [corner.corner_id for corner in wide_compared.corners] == [1, 2]
    assert [d.corner_id for d in wide_selected.deltas] == [d.corner_id for d in wide_compared.deltas] == [2]
