from dataclasses import replace
from types import SimpleNamespace

import pytest

from sb.race.state import DrivingState, RaceState
from sb.ui.engineer import Engineer
from sb.ui.guide import RoadAhead
from sb.ui.phrases import lap_phrase, spoken_seconds, tip_phrase

CLEAR, BRAKING = RoadAhead(), RoadAhead(is_braking=True)
TIP = SimpleNamespace(corner="T5", advice="CARRY SPEED")
TIP_TEXT = "Turn 5, carry more speed"
FULL, PER_LAP = 1.0, 0.1


class FakeVoice:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.is_speaking = False

    def speak(self, text: str) -> None:
        self.said.append(text)

    def stop(self) -> None:
        self.is_speaking = False


@pytest.fixture
def voice() -> FakeVoice:
    return FakeVoice()


@pytest.fixture
def engineer(voice: FakeVoice) -> Engineer:
    return Engineer(voice)


def make_state(**changes: object) -> RaceState:
    state = RaceState(
        driving=DrivingState.ON_TRACK, connection_age_s=0.0, in_pit=False, tyres_changed=False, track=None, car_id=1,
        current_lap=5, lap_progress=0.0, laps_left=10, position=8, total_positions=16,
        fuel_level=FULL, fuel_per_lap=PER_LAP, fuel_laps_left=None, target_lap=None, time_difference_ms=None)
    return replace(state, **changes)


def make_lap(milliseconds: int) -> SimpleNamespace:
    return SimpleNamespace(time=milliseconds)


def approach(seconds: float) -> RoadAhead:
    return RoadAhead(calm_seconds=0, tip=TIP, seconds_to_corner=seconds)


@pytest.mark.parametrize(("spare_seconds", "expected_output"), [
    pytest.param(3.5, [], id="too early"),
    pytest.param(2.9, [TIP_TEXT], id="ends with the countdown"),
    pytest.param(0.3, [], id="too late to be useful"),
])
def test_should_say_a_tip_shortly_before_its_corner(
    engineer: Engineer, voice: FakeVoice, spare_seconds: float, expected_output: list[str],
) -> None:
    for _ in range(2):  # and only once
        engineer.follow(make_state(), approach(spoken_seconds(TIP_TEXT) + spare_seconds))

    assert voice.said == expected_output


def test_should_say_nothing_under_braking_or_while_speaking(engineer: Engineer, voice: FakeVoice) -> None:
    road = approach(spoken_seconds(TIP_TEXT) + 2)
    engineer.follow(make_state(), replace(road, is_braking=True))
    voice.is_speaking = True
    engineer.follow(make_state(), road)

    assert voice.said == []


def test_should_keep_the_lap_time_for_a_straight(engineer: Engineer, voice: FakeVoice) -> None:
    engineer.lap_finished(make_lap(96_300), make_lap(95_900))
    engineer.follow(make_state(), RoadAhead(calm_seconds=1))
    before_straight = list(voice.said)
    engineer.follow(make_state(), RoadAhead(calm_seconds=9))

    assert (before_straight, voice.said) == ([], ["1 36.3, 4 tenths off. Position 8"])


@pytest.mark.parametrize(("fuel_level", "expected_output"), [
    pytest.param(0.45, [], id="still far"),
    pytest.param(0.35, ["Box within 3 laps"], id="soon"),
    pytest.param(0.15, ["Box this lap", "Box, box"], id="now, and again near the pit lane"),
])
def test_should_call_the_driver_in_before_the_tank_is_empty(
    engineer: Engineer, voice: FakeVoice, fuel_level: float, expected_output: list[str],
) -> None:
    engineer.lap_finished(None, None)
    for progress in (0.0, 0.5, 0.8, 0.9):
        engineer.follow(make_state(fuel_level=fuel_level, lap_progress=progress), CLEAR)

    assert voice.said == expected_output


def test_should_guide_through_a_pit_stop(engineer: Engineer, voice: FakeVoice) -> None:
    engineer.follow(make_state(in_pit=True, fuel_level=0.5, fuel_per_lap=0.125, laps_left=6), BRAKING)
    engineer.follow(make_state(position=11), CLEAR)

    assert voice.said == ["Add 32 percent", "Out of the pits. Position 11"]


def test_should_not_take_the_finish_for_a_pit_stop(engineer: Engineer, voice: FakeVoice) -> None:
    engineer.lap_finished(make_lap(96_300), None)
    for is_driven_by_game in (False, True, False):
        engineer.follow(make_state(laps_left=0, in_pit=is_driven_by_game), CLEAR)

    assert voice.said == ["Finish. Position 8"]


def test_should_drop_old_news_while_switched_off(engineer: Engineer, voice: FakeVoice) -> None:
    engineer.switch(False)
    engineer.lap_finished(make_lap(96_300), None)
    engineer.follow(make_state(), CLEAR)
    engineer.switch(True)
    engineer.follow(make_state(), CLEAR)

    assert voice.said == ["Engineer on"]


@pytest.mark.parametrize(("time", "target", "expected_output"), [
    pytest.param(96_340, None, "1 36.3", id="first lap"),
    pytest.param(65_000, 64_900, "1 oh 5.0, 1 tenth off", id="few seconds"),
    pytest.param(119_970, 121_000, "New best, 2 oh 0.0", id="rounded to the next minute"),
    pytest.param(58_000, 57_990, "58.0, level with your best", id="under a minute"),
    pytest.param(98_000, 96_500, "1 38.0, 1.5 seconds off", id="slow"),
])
def test_should_say_a_lap_time(time: int, target: int | None, expected_output: str) -> None:
    assert lap_phrase(make_lap(time), target and make_lap(target)) == expected_output


@pytest.mark.parametrize(("advice", "expected_output"), [
    pytest.param("BRAKE LATER +6 m", "Turn 5, brake 6 metres later", id="distance"),
    pytest.param("BRAKE LATER", "Turn 5, brake a little later", id="no distance"),
    pytest.param("PUSH", None, id="unknown reason"),
])
def test_should_turn_a_tip_into_a_sentence(advice: str, expected_output: str | None) -> None:
    assert tip_phrase(SimpleNamespace(corner="T5", advice=advice)) == expected_output
