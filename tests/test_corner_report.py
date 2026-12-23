from types import SimpleNamespace


from sb.analysis.coaching_generator import generate_coaching_messages
from sb.analysis.corner_report import biggest_losses, lap_split_text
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


def _driving_tips(comparison: LapComparison, min_time_loss_ms: float) -> list[str]:
    points = [SimpleNamespace(position_x=0.0, position_y=0.0, position_z=0.0)]
    return [m.text for m in generate_coaching_messages(
        comparison.deltas, comparison.corners, points, min_time_loss_ms=min_time_loss_ms)]


def test_should_name_untimed_corners_in_the_straights_part_of_the_split():
    comparison = _comparison(3, [_delta(1, 300.0), _delta(3, -100.0)])

    assert lap_split_text(1000.0, comparison) == "Corners: +0.200s  |  Straights + T2: +0.800s"


def test_should_list_the_three_biggest_losses_that_matter():
    deltas = [_delta(corner_id, time_ms) for corner_id, time_ms in enumerate((60.0, 50.0, 300.0, -400.0, 90.0, 70.0), start=1)]

    assert [delta.corner_id for delta in biggest_losses(deltas)] == [3, 5, 6]


def test_should_say_how_much_later_to_brake():
    assert _driving_tips(_comparison(1, [_delta(1, 200.0, brake_delta_m=-12.0)]), min_time_loss_ms=50.0) == ["BRAKE LATER +12m"]
