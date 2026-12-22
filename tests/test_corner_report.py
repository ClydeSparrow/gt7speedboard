from types import SimpleNamespace

import pytest

from sb.analysis.coaching_generator import generate_coaching_messages
from sb.analysis.corner_report import OFF_TRACK_TEXT, biggest_loss_message, build_rows, lap_split_text
from sb.analysis.corner_segmenter import CornerSegment
from sb.analysis.lap_comparator import CornerDelta, LapComparison, _compute_delta

REFERENCE_MS = 5000.0
REFERENCE_APEX_KMH = 100.0


def _corner(corner_id: int, time_ms: float = REFERENCE_MS, apex_kmh: float = REFERENCE_APEX_KMH) -> CornerSegment:
    return CornerSegment(corner_id, 0, 5, 10, 150.0, apex_kmh, 140.0, 50.0, time_ms, 200.0)


def _delta(corner_id: int, time_delta_ms: float, brake_delta_m: float | None = None) -> CornerDelta:
    slow_apex = _corner(corner_id, REFERENCE_MS + time_delta_ms, REFERENCE_APEX_KMH - 10)
    return _compute_delta(slow_apex, _corner(corner_id), brake_delta_m)


def _comparison(corner_count: int, deltas: list[CornerDelta]) -> LapComparison:
    return LapComparison(corner_count, [_corner(d.corner_id) for d in deltas], deltas)


def _page_tips(comparison: LapComparison) -> list[str]:
    return [row.cells[-1].text for row in build_rows(comparison)]


def _driving_tips(comparison: LapComparison, min_time_loss_ms: float) -> list[str]:
    points = [SimpleNamespace(position_x=0.0, position_y=0.0, position_z=0.0)]
    return [m.text for m in generate_coaching_messages(
        comparison.deltas, comparison.corners, points, min_time_loss_ms=min_time_loss_ms)]


@pytest.mark.parametrize("time_delta_ms, expected_output", [
    (-51.0, "GAINED TIME"), (-50.0, "ON PACE"), (50.0, "ON PACE"), (51.0, "CARRY SPEED"),
])
def test_should_call_small_differences_on_pace_in_both_directions(time_delta_ms, expected_output):
    assert _page_tips(_comparison(1, [_delta(1, time_delta_ms)])) == [expected_output]


def test_should_keep_the_reason_in_a_driving_tip_for_a_loss_the_page_calls_on_pace():
    assert _driving_tips(_comparison(1, [_delta(1, 30.0)]), min_time_loss_ms=10.0) == ["CARRY SPEED"]


def test_should_use_the_driving_tip_words_on_the_page_and_in_the_message():
    comparison = _comparison(1, [_delta(1, 200.0, brake_delta_m=-12.0)])

    assert _driving_tips(comparison, min_time_loss_ms=50.0) == ["BRAKE LATER +12m"]
    assert _page_tips(comparison) == ["BRAKE LATER +12m"]
    assert biggest_loss_message(comparison.deltas) == "T1: BRAKE LATER +12m"


def test_should_name_untimed_corners_in_the_straights_part_of_the_split():
    comparison = _comparison(3, [_delta(1, 300.0), _delta(3, -100.0)])

    assert lap_split_text(1000.0, comparison) == "Corners: +0.200s  |  Straights + T2: +0.800s"


def test_should_claim_off_track_only_when_there_is_a_reference():
    first_lap = LapComparison(2, [_corner(1), _corner(2)], [])

    assert OFF_TRACK_TEXT not in _page_tips(first_lap)
    assert _page_tips(_comparison(2, [_delta(1, 0.0)])) == ["ON PACE", OFF_TRACK_TEXT]
