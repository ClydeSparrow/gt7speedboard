from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from sb.analysis.lap_comparator import CornerDelta, LapComparison
from sb.laps import Lap
from sb.race.stints import LapFigures, Stint, StintLog, TyreTemperatures
from sb.ui.report import (
    LapEntry,
    LapSelection,
    LapStatus,
    build_corners_view,
    build_fuel_tyres_view,
    build_lap_rows,
    format_difference,
    track_title,
)

TANK = 50


def make_lap(time: float, valid: bool = True) -> Lap:
    point = SimpleNamespace(position_x=0, position_z=0, fuel_capacity=TANK, total_positions=12, total_laps=4)
    return Lap(time, [point], valid)


def make_entry(number: int, time: float = 90_000, valid: bool = True, is_rejected: bool = False) -> LapEntry:
    return LapEntry(f"lap {number}", number, make_lap(time, valid), is_rejected)


def make_figures(lap_number: int, stint_index: int, fuel_used: float = 5) -> LapFigures:
    temperatures = TyreTemperatures(70, 95, 70, 70)
    return LapFigures(lap_number, True, fuel_used, 25, temperatures, temperatures, 8, stint_index)


def make_log(stints: list[Stint], laps: list[LapFigures]) -> StintLog:
    log = StintLog(60)
    log.stints, log.laps = stints, laps
    return log


@dataclass(frozen=True)
class ComparisonCase:
    selected: int
    target: int | None
    expected_output: int | None


@pytest.mark.parametrize("case", [
    pytest.param(ComparisonCase(selected=1, target=3, expected_output=3), id="target"),
    pytest.param(ComparisonCase(selected=3, target=3, expected_output=1), id="target itself with the next best"),
    pytest.param(ComparisonCase(selected=1, target=4, expected_output=3), id="invalid target"),
])
def test_should_choose_a_usable_lap_to_compare_with(case: ComparisonCase) -> None:
    laps = [make_entry(1, 92_000), make_entry(2, 93_000), make_entry(3, 91_000),
            make_entry(4, 80_000, valid=False), make_entry(5, 81_000, is_rejected=True)]
    selection = LapSelection()
    selection.update(laps, laps[case.target - 1].lap)

    selection.pick(laps[case.selected - 1])

    assert selection.compared_entry().number == case.expected_output


@pytest.mark.parametrize(("selected", "expected_output"), [
    pytest.param(1, 1, id="older lap stays"),
    pytest.param(2, 3, id="newest lap is followed"),
])
def test_should_keep_the_selection_when_a_lap_is_added(selected: int, expected_output: int) -> None:
    laps = [make_entry(number) for number in (1, 2)]
    selection = LapSelection()
    selection.update(laps, None)
    selection.pick(laps[selected - 1])

    selection.update([make_entry(number) for number in (1, 2, 3)], None)

    assert selection.selected.number == expected_output


def test_should_mark_the_pit_lap_of_the_right_race_after_a_restart() -> None:
    log = make_log(
        [Stint(1, 2, completed_laps=2), Stint(1, 1, completed_laps=1),
         Stint(2, 2, standing_seconds=5, completed_laps=1)],
        [make_figures(1, 0), make_figures(2, 0), make_figures(1, 1), make_figures(2, 2)])
    newest_first = [make_entry(number) for number in (2, 1, 2, 1)]

    rows = build_lap_rows(newest_first, log)

    assert [row.status is LapStatus.PIT for row in rows] == [False, True, False, False]


def test_should_show_a_stop_with_the_stint_it_ended_in_percent_of_the_tank() -> None:
    log = make_log(
        [Stint(1, 2, completed_laps=2),
         Stint(3, 4, tyres_changed=True, fuel_added=22, standing_seconds=7.4, completed_laps=2)],
        [make_figures(1, 0, 4), make_figures(2, 0, 5), make_figures(3, 1), make_figures(4, 1)])

    view = build_fuel_tyres_view([make_entry(number) for number in (4, 3, 2, 1)], log)

    first, second = view.stints
    assert (first.laps, first.tyres, first.fuel_use, first.fuel_added, first.stopped) == (
        "1-2", "Start", "9.0% / lap", "+44%", "7 s")
    assert (second.laps, second.tyres, second.fuel_added, second.stopped) == ("3-4", "New", "-", "-")
    assert (view.stops, view.fuel_percent[0], view.subtitle) == ([2], 50, "4 laps, 1 stop, finished P8 of 12")


def test_should_show_a_stop_before_the_next_lap_is_finished() -> None:
    log = make_log([Stint(1, 1, completed_laps=1), Stint(2, standing_seconds=7)], [make_figures(1, 0)])

    view = build_fuel_tyres_view([make_entry(1)], log)

    assert [(row.laps, row.tyres, row.fuel_use) for row in view.stints] == [
        ("1", "Start", "10.0% / lap"), ("2", "Kept", "-")]


@pytest.mark.parametrize(("driven_corners", "expected_output"), [
    pytest.param([], "off track / wide", id="selected lap"),
    pytest.param([SimpleNamespace(corner_id=1)], "lap 1 went wide", id="compared lap"),
])
def test_should_say_which_lap_left_the_track(driven_corners: list[SimpleNamespace], expected_output: str) -> None:
    laps = [make_entry(1, 90_000), make_entry(2, 91_500)]
    selection = LapSelection()
    selection.update(laps, laps[0].lap)

    view = build_corners_view(selection, laps[0].lap, LapComparison(1, driven_corners, []))

    assert view.corners[0].text == expected_output
    assert view.split == "Corners: +0.000s  |  Straights + T1: +1.500s"


@dataclass(frozen=True)
class AdviceCase:
    classification: str
    brake: float | None
    speeds: tuple[float, float, float]  # entry, apex, exit
    expected_output: tuple[str, str]


@pytest.mark.parametrize("case", [
    pytest.param(AdviceCase("BRAKED EARLY", -7, (0, 0, 0), ("Brake later +7 m", "")), id="small brake change"),
    pytest.param(AdviceCase("BRAKED EARLY", -38, (0, 0, 0), ("Brake later +10 m", "braked 38 m earlier")),
                 id="capped brake change"),
    pytest.param(AdviceCase("LOST TIME", None, (-1, -2.4, 3), ("2 km/h slower at apex", "")), id="slower somewhere"),
    pytest.param(AdviceCase("LOST TIME", None, (4, 0, -0.3), ("No clear cause", "")), id="not slower"),
])
def test_should_advise_what_was_measured(case: AdviceCase) -> None:
    laps = [make_entry(1, 90_000), make_entry(2, 91_500)]
    selection = LapSelection()
    selection.update(laps, laps[0].lap)
    delta = CornerDelta(1, 300, *case.speeds, case.brake, 0, case.classification)
    corner = SimpleNamespace(corner_id=1, entry_index=0, apex_index=0, exit_index=0)

    advice = build_corners_view(selection, laps[0].lap, LapComparison(1, [corner], [delta])).advice[0]

    assert (advice.text, advice.detail) == case.expected_output


@pytest.mark.parametrize(("target", "expected_output"), [
    pytest.param(1, 1, id="target"), pytest.param(None, 2, id="fastest lap without a target")])
def test_should_number_corners_by_the_target_lap(target: int | None, expected_output: int) -> None:
    laps = [make_entry(1, 92_000), make_entry(2, 91_000), make_entry(3, 93_000)]
    selection = LapSelection()

    selection.update(laps, laps[target - 1].lap if target else None)

    assert selection.anchor_lap() is laps[expected_output - 1].lap


def test_should_not_show_a_negative_zero() -> None:
    assert format_difference(-1) == "+0.00"


@pytest.mark.parametrize(("track", "expected_output"), [
    ("Watkins Glen - Short Course", "Watkins Glen, Short Course"),
    ("Suzuka Circuit - Full Course", "Suzuka Circuit"),
])
def test_should_shorten_track_names(track: str, expected_output: str) -> None:
    assert track_title(track) == expected_output
