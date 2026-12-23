import pytest

from sb.analysis.lap_comparator import AnchoredComparer
from sb.analysis.sections import SectionStudy
from sb.laps import Lap
from test_lap_comparator import CRUISE_KMH, FIRST_CORNER, SECOND_CORNER, TWO_CORNERS, _between, _drive

AFTER_FIRST_CORNER = (520, 880)


def _lap(first_kmh: float = CRUISE_KMH, second_kmh: float = CRUISE_KMH, straight_kmh: float = CRUISE_KMH) -> Lap:
    first, second = _between(*FIRST_CORNER, first_kmh, 0), _between(*SECOND_CORNER, second_kmh, 0)
    straight = _between(*AFTER_FIRST_CORNER, straight_kmh, 0)
    return _drive(TWO_CORNERS, speed=lambda d: first(d) or second(d) or straight(d) or CRUISE_KMH)


def _study(laps: list[Lap], anchor: Lap) -> SectionStudy:
    return SectionStudy(laps, anchor, AnchoredComparer())


@pytest.mark.parametrize(("lap_count", "expected_output"), [
    pytest.param(4, None, id="too few laps"),
    pytest.param(5, 1, id="second best"),
    pytest.param(10, 2, id="third best"),
])
def test_should_take_a_repeatable_lap_as_the_model(lap_count: int, expected_output: int | None) -> None:
    laps = [_lap(first_kmh=CRUISE_KMH - 6 * slower) for slower in range(lap_count)]

    model = _study(laps, laps[0]).models[1]

    assert model is (None if expected_output is None else laps[expected_output])


def test_should_find_a_corner_that_the_best_lap_got_wrong() -> None:
    good_second = [_lap(first_kmh=120) for _ in range(4)]
    best = _lap(second_kmh=150)
    study = _study([*good_second, best], best)

    losses = {delta.corner_id: delta for delta in study.compare(best).deltas}

    assert losses[2].time_delta_ms > 300
    assert losses[2].classification == "SLOW APEX"
    assert study.possible_time_ms < best.time - 300


def test_should_count_the_straight_with_the_corner_before_it() -> None:
    slow_straight = _lap(straight_kmh=150)
    laps = [_lap() for _ in range(5)]
    study = _study([*laps, slow_straight], laps[0])

    losses = {delta.corner_id: delta.time_delta_ms for delta in study.compare(slow_straight).deltas}

    assert losses[1] == pytest.approx(360 / (150 / 3.6) * 1000 - 360 / (CRUISE_KMH / 3.6) * 1000, abs=40)
    assert losses[2] == pytest.approx(0, abs=20)


def test_should_describe_what_usually_goes_wrong() -> None:
    laps = [*(_lap() for _ in range(2)), *(_lap(first_kmh=130) for _ in range(4))]

    first, second = _study(laps, laps[0]).habits()

    assert (first.costly_lap_count, first.lap_count, first.cause) == (4, 6, "SLOW APEX")
    assert first.typical_loss_ms > 300
    assert (second.costly_lap_count, second.cause) == (0, "")
