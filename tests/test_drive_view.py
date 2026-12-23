from dataclasses import replace
from types import SimpleNamespace

import pytest

from sb.analysis.lap_comparator import CornerDelta, LapComparison
from sb.laps import Lap
from sb.race.state import DrivingState, RaceState
from sb.ui.drive_view import MIN_PANEL_FRAMES, DriveModel, Edges, PanelSwitch, TipText
from sb.ui.fuel import Fuel, balance_text, pit_advice, short_warning
from sb.ui.guide import TargetGuide
from sb.ui.tips import Tip, make_tips

LAP_FRAMES = 1000
FPS = 59.94
STATE = RaceState(
    driving=DrivingState.ON_TRACK, connection_age_s=0.0, in_pit=False, tyres_changed=False, track=None, car_id=1,
    current_lap=5, lap_progress=0.5, laps_left=9, position=9, total_positions=12, fuel_level=0.46,
    fuel_per_lap=0.05, fuel_laps_left=9.2, target_lap=None, time_difference_ms=None)


class TrackPoint(SimpleNamespace):
    """One metre from the previous one"""

    def distance(self, other: SimpleNamespace) -> float:
        return abs(self.x - other.x)


def make_lap(braking: list[range] = [], lifted: list[range] = []) -> Lap:
    return Lap(20_000, [
        TrackPoint(x=x, brake=80.0 * any(x in r for r in braking), throttle=100.0 * (not any(x in r for r in lifted)),
                   tyre_temp_FL=70.4, tyre_temp_FR=70.6, tyre_temp_RL=71, tyre_temp_RR=72)
        for x in range(LAP_FRAMES)])


def make_tip(corner: str, start: int, entry: int, apex: int) -> Tip:
    return Tip(corner, "CARRY SPEED", *(TrackPoint(x=x) for x in (start, entry, apex)))


def make_model(lap: Lap, index: int | None, **options: bool) -> tuple[DriveModel, SimpleNamespace, RaceState]:
    target = SimpleNamespace(lap=lap, external=None, closest_index=index)
    return DriveModel(target, **options), target, replace(STATE, target_lap=lap, time_difference_ms=250.0)


def test_should_count_down_to_the_first_corner_before_the_finish_line() -> None:
    guide = TargetGuide(make_lap(braking=[range(50, 90)]))

    assert guide.cue_at(LAP_FRAMES - 50).seconds_to_brake == pytest.approx(100 / FPS)


@pytest.mark.parametrize(("release_frames", "expected_output"), [
    pytest.param(5, True, id="same braking"),
    pytest.param(30, False, id="braking again"),
])
def test_should_stay_red_while_the_brake_is_released_shortly(release_frames: int, expected_output: bool) -> None:
    guide = TargetGuide(make_lap(braking=[range(300, 340), range(340 + release_frames, 400)]))

    assert guide.cue_at(342).is_braking is expected_output


@pytest.mark.parametrize(("lifted", "expected_output"), [
    pytest.param(range(300, 400), True, id="after a corner"),
    pytest.param(range(394, 400), False, id="gear change"),
])
def test_should_mark_throttle_points_but_not_gear_changes(lifted: range, expected_output: bool) -> None:
    guide = TargetGuide(make_lap(lifted=[lifted]))

    assert guide.cue_at(410).is_throttle_point is expected_output


def test_should_show_one_tip_at_a_time_until_braking_for_its_corner() -> None:
    first, second = make_tip("T1", 100, 400, 430), make_tip("T2", 300, 600, 650)
    guide = TargetGuide(make_lap(braking=[range(380, 420)]), [second, first])

    assert [guide.cue_at(index).tip for index in (99, 350, 385, 599, 600)] == [None, first, second, second, None]


def test_should_never_show_the_panel_shortly() -> None:
    switch = PanelSwitch()
    shown = []
    for _ in range(MIN_PANEL_FRAMES + 1):
        switch.update(needs_attention=True, calm_frames=0)
        shown.append(switch.is_panel_shown)
    switch.update(needs_attention=False, calm_frames=MIN_PANEL_FRAMES - 1)
    after_short_gap = switch.is_panel_shown
    switch.update(needs_attention=False, calm_frames=MIN_PANEL_FRAMES)

    assert shown.index(False) == MIN_PANEL_FRAMES - 1
    assert (after_short_gap, switch.is_panel_shown) == (False, True)


def test_should_know_the_calm_time_before_the_countdown() -> None:
    guide = TargetGuide(make_lap(braking=[range(500, 540)]))

    assert [guide.calm_frames_from(index) for index in (310, 319, 320)] == [10, 1, 0]


@pytest.mark.parametrize(("change", "expected_output"), [
    pytest.param({}, ("", Edges(is_braking=True)), id="driving"),
    pytest.param({"connection_age_s": 2.5}, ("NO SIGNAL", Edges()), id="no signal"),
    pytest.param({"driving": DrivingState.PAUSED}, ("PAUSED", Edges()), id="paused"),
])
def test_should_not_ask_to_brake_when_the_car_is_not_followed(
    change: dict[str, object], expected_output: tuple[str, Edges],
) -> None:
    lap = make_lap(braking=[range(300, 400)])
    model, _, state = make_model(lap, 350)
    model.add_point(lap.points[350], state)

    view = model.view(replace(state, **change))

    assert (view.notice, view.edges) == expected_output


def test_should_hold_the_cue_when_the_position_is_lost_for_a_moment() -> None:
    lap = make_lap(braking=[range(300, 400)])
    model, target, state = make_model(lap, 350)
    model.add_point(lap.points[350], state)
    target.closest_index = None

    seen = []
    for _ in range(20):
        model.add_point(lap.points[0], state)
        seen.append(model.view(state).edges.is_braking)

    assert (seen[0], seen[-1]) == (True, False)


@pytest.mark.parametrize(("first_ms", "expected_output"), [
    pytest.param(-100.0, "+0.25", id="start of the lap seen"),
    pytest.param(-60_000.0, "–", id="joined during the lap"),
])
def test_should_show_a_difference_only_for_laps_seen_from_the_start(first_ms: float, expected_output: str) -> None:
    lap = make_lap()
    model, _, state = make_model(lap, 350)
    model.add_point(lap.points[350], replace(state, time_difference_ms=first_ms))

    assert model.view(state).difference.text == expected_output


@pytest.mark.parametrize(("change", "expected_output"), [
    pytest.param({}, ("P9", "/ 12", "8.5 laps left"), id="race"),
    pytest.param({"laps_left": None}, ("LAP 5", "", ""), id="time trial"),
    pytest.param({"laps_left": 0}, ("P9", "/ 12", "Finished"), id="after the race"),
    pytest.param({"current_lap": 0, "laps_left": 11}, ("P9", "/ 12", "10 laps left"), id="before the start line"),
])
def test_should_describe_the_standing(change: dict[str, object], expected_output: tuple[str, str, str]) -> None:
    model, _, _ = make_model(None, None)

    view = model.view(replace(STATE, **change))

    assert (view.standing, view.field, view.distance) == expected_output


def test_should_compare_the_position_with_the_one_before_the_pit() -> None:
    model, _, _ = make_model(None, None)
    point = make_lap().points[0]
    model.add_point(point, STATE)
    model.add_point(point, replace(STATE, in_pit=True, position=11))

    assert model.view(replace(STATE, in_pit=True, position=11)).standing == "P11  lost 2 places"


@pytest.mark.parametrize(("fuel", "expected_output"), [
    pytest.param(Fuel(0.53, 0.05, 10), "Enough to finish", id="enough"),
    pytest.param(Fuel(0.5, 0.0561, 10), "Fuel to finish: add 9%", id="rounded up with half a lap in reserve"),
    pytest.param(Fuel(0.5, 0.05, 19.8), "Fuel to finish: add 50%", id="no more than the tank holds"),
    pytest.param(Fuel(0.5, 0.05, 22), "Full tank, then one more stop", id="one more stop"),
    pytest.param(Fuel(0.5, 0.05, 41), "Full tank, then two more stops", id="two more stops"),
    pytest.param(Fuel(0.5, None, 22), "Fuel use not known yet", id="first lap"),
    pytest.param(Fuel(0.5, 0.05, None), "A full tank lasts 20.0 laps", id="time trial"),
])
def test_should_advise_how_much_to_refuel(fuel: Fuel, expected_output: str) -> None:
    assert pit_advice(fuel).text == expected_output


@pytest.mark.parametrize(("laps_to_go", "expected_output"), [
    pytest.param(9.0, ("0.2 laps to spare", None), id="enough"),
    pytest.param(9.6, ("0.4 laps short of the finish", "FUEL SHORT 0.4 laps"), id="can be saved"),
    pytest.param(20.0, ("Next stop within 9 laps", None), id="stop is far away"),
])
def test_should_warn_when_the_fuel_is_short(laps_to_go: float, expected_output: tuple[str, str | None]) -> None:
    fuel = Fuel(0.46, 0.05, laps_to_go)
    warning = short_warning(fuel)

    assert (balance_text(fuel), warning and f"{warning.label} {warning.value}") == expected_output


@pytest.mark.parametrize(("level", "expected_output"), [
    pytest.param(0.28, "BOX WITHIN 5 laps", id="soon"),
    pytest.param(0.04, "BOX this lap", id="now"),
])
def test_should_announce_a_stop_that_is_near(level: float, expected_output: str) -> None:
    warning = short_warning(Fuel(level, 0.05, 20))

    assert f"{warning.label} {warning.value}" == expected_output


@pytest.mark.parametrize(("brake_delta", "expected_output"), [
    pytest.param(-42.0, "BRAKE LATER +10 m", id="capped"),
    pytest.param(-6.6, "BRAKE LATER +7 m", id="small"),
])
def test_should_suggest_a_small_step_for_braking_later(brake_delta: float, expected_output: str) -> None:
    corner = SimpleNamespace(corner_id=4, entry_index=100, apex_index=150, exit_index=200)
    delta = CornerDelta(4, 200.0, 0, 0, 0, brake_delta, 0, "BRAKED EARLY")
    points = [SimpleNamespace(position_x=0, position_y=0, position_z=0)] * 200

    tips = make_tips(LapComparison(4, [corner], [delta]), points)

    assert [(tip.corner, tip.advice) for tip in tips] == [("T4", expected_output)]


@pytest.mark.parametrize(("advice", "expected_output"), [
    pytest.param("CARRY SPEED", TipText("T6", ("CARRY", "SPEED")), id="two words"),
    pytest.param("PUSH", TipText("T6", ("PUSH",)), id="one word"),
    pytest.param("BRAKE LATER +6 m", TipText("T6 BRAKE", ("LATER", "+6 m")), id="not to be mistaken for the braking point"),
])
def test_should_break_a_tip_into_short_lines(advice: str, expected_output: TipText) -> None:
    assert TipText.of(SimpleNamespace(corner="T6", advice=advice)) == expected_output


def test_should_keep_tyres_and_fuel_when_instructions_are_turned_off() -> None:
    lap = make_lap(braking=[range(300, 400)])
    model, _, state = make_model(lap, 350)
    model.set_tips([make_tip("T1", 200, 390, 395)])
    for _ in range(MIN_PANEL_FRAMES):
        model.add_point(lap.points[350], state)
    before = model.view(state)

    model.set_instructions(False)
    for _ in range(MIN_PANEL_FRAMES):
        model.add_point(lap.points[250], state)
    after = model.view(state)

    assert (before.is_panel_shown, before.edges) == (False, Edges(is_braking=True))
    assert (after.is_panel_shown, after.edges, after.tip) == (True, Edges(), None)
