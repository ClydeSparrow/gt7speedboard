import copy
import math
from pathlib import Path

import pytest

from sb.analysis.lap_comparator import LapComparison
from sb.components.coachingmessages import CoachingMessages
from sb.components.corneranalysis import CornerAnalysis
from sb.gt7telepoint import Point
from sb.laps import Lap
from sb.packets import iterPackets
from sb.race.config import RaceConfig
from sb.race.listener import RaceListener
from sb.race.session import RaceSession
from sb.race.state import DrivingState

FIXTURES = Path(__file__).parent / "fixtures"
RAW, PLAIN = next(iterPackets((FIXTURES / "base.gt7lap").read_bytes()))
FRAMES_PER_LAP = 400
RADIUS_M = 200.0
CAR, OTHER_CAR, NO_CAR = 3450, 3588, 0
MULTIPLE = "Multiple track candidates"


class Driver:
    """Drives laps of a circle and hands the points to the session"""

    def __init__(self, session: RaceSession, **fields: float | bool) -> None:
        self.session = session
        self.fields = {"car_id": CAR, "current_fuel": 100.0, "fuel_capacity": 100.0, "total_laps": 0,
                       "in_race": True, "is_paused": False, "loading_or_processing": False} | fields
        self.packet_id = 1000

    def drive(self, lap: int, frames: range | None = None, frames_per_lap: int = FRAMES_PER_LAP,
              last_lap: int = 90_000, **fields: float | bool) -> None:
        for frame in frames or range(frames_per_lap):
            self.packet_id += 1
            angle = 2 * math.pi * frame / frames_per_lap
            self.session.process(make_point(
                position_x=RADIUS_M * math.cos(angle), position_z=RADIUS_M * math.sin(angle), position_y=0.0,
                car_speed=150.0, package_id=self.packet_id, current_lap=lap,
                last_lap=last_lap if lap > 1 else -1, **(self.fields | fields)))


class FakeDetector:
    def __init__(self) -> None:
        self.track: str | None = None
        self.is_on_track = True

    def addPoint(self, p: Point) -> None: ...
    def reset(self) -> None: ...

    def getTrack(self) -> str:
        return self.track or MULTIPLE

    def trackIdentified(self) -> bool:
        return self.track is not None

    def determineTrackProgress(self, p: Point) -> float:
        return 0.0

    def isOnTrack(self, points: list[Point]) -> bool:
        return self.is_on_track


class Recorder(RaceListener):
    def __init__(self) -> None:
        self.events: list[str] = []
        self.driven_packet_ids: list[int] = []

    def addPoint(self, curPoint: Point, curLap: Lap) -> None:
        self.driven_packet_ids.append(curPoint.package_id)

    def newSession(self) -> None:
        self.events.append("newSession")

    def newTrack(self, curPoint: Point, track: str) -> None:
        self.events.append(track)

    def packetsLost(self, count: int) -> None:
        self.events.append(f"lost {count}")


def make_point(**fields: float | bool) -> Point:
    point = Point(PLAIN, RAW)
    vars(point).update(fields)
    return point


@pytest.fixture
def detector() -> FakeDetector:
    return FakeDetector()


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
def session(detector: FakeDetector, recorder: Recorder) -> RaceSession:
    return RaceSession(RaceConfig(), recorder, detector)


@pytest.fixture
def driver(session: RaceSession) -> Driver:
    return Driver(session)


def drive_one_and_a_half_laps(driver: Driver) -> None:
    driver.drive(0)
    driver.drive(1)
    driver.drive(2, range(FRAMES_PER_LAP // 2))


def test_should_keep_laps_when_the_track_gets_its_name(
    session: RaceSession, driver: Driver, detector: FakeDetector, recorder: Recorder,
) -> None:
    drive_one_and_a_half_laps(driver)
    best_lap = session.data.previousLaps[0]

    detector.track = "Kyoto - Yamagiwa"
    driver.drive(2, range(FRAMES_PER_LAP // 2, FRAMES_PER_LAP))
    driver.drive(3, range(1))

    assert recorder.events == ["Kyoto - Yamagiwa"]
    assert session.data.previousLaps[0] is best_lap
    assert [(lap.valid, len(lap.points)) for lap in session.data.previousLaps] == [(True, 400), (True, 400)]
    assert session.state().track == "Kyoto - Yamagiwa"


@pytest.mark.parametrize(("is_on_track", "expected_output"), [
    pytest.param(True, FRAMES_PER_LAP // 2 + 1, id="current lap driven on the new track"),
    pytest.param(False, 1, id="current lap began on the old track"),
])
def test_should_start_a_session_when_the_track_changes(
    session: RaceSession, driver: Driver, detector: FakeDetector, recorder: Recorder,
    is_on_track: bool, expected_output: int,
) -> None:
    detector.track = "Kyoto - Yamagiwa"
    detector.is_on_track = is_on_track
    drive_one_and_a_half_laps(driver)
    session.set_reference_lap(Lap(80_000, [make_point()]))

    detector.track = "Suzuka - Full"
    driver.drive(2, range(FRAMES_PER_LAP // 2, FRAMES_PER_LAP // 2 + 1))

    assert recorder.events == ["Kyoto - Yamagiwa", "newSession", "Suzuka - Full"]
    assert session.data.previousLaps == []
    assert len(session.data.curLap.points) == expected_output
    assert session.data.lastLap == 2
    assert session.data.target.lap is None


@pytest.mark.parametrize(("car_id", "is_loading", "expected_output"), [
    pytest.param(OTHER_CAR, False, 0, id="another car"),
    pytest.param(NO_CAR, False, 1, id="no car"),
    pytest.param(OTHER_CAR, True, 1, id="while loading"),
])
def test_should_drop_laps_only_when_the_car_changes(
    session: RaceSession, driver: Driver, car_id: int, is_loading: bool, expected_output: int,
) -> None:
    drive_one_and_a_half_laps(driver)

    driver.drive(2, range(200, 201), car_id=car_id, loading_or_processing=is_loading)

    assert len(session.data.previousLaps) == expected_output


@pytest.mark.parametrize(("total_laps", "session_time", "external_time", "expected_output"), [
    pytest.param(0, 90_000, 89_000, "external", id="time trial, external is faster"),
    pytest.param(0, 90_000, 91_000, "session", id="time trial, session is faster"),
    pytest.param(10, 90_000, 89_000, "session", id="race, session best although slower"),
    pytest.param(10, None, 89_000, "external", id="race without a session lap"),
    pytest.param(0, 90_000, None, "session", id="no external lap"),
])
def test_should_choose_the_target_lap(
    session: RaceSession, driver: Driver, total_laps: int, session_time: int | None,
    external_time: int | None, expected_output: str,
) -> None:
    external = Lap(external_time, [make_point()]) if external_time else None
    session.set_reference_lap(external)
    driver.drive(0, total_laps=total_laps)
    driver.drive(1, total_laps=total_laps)
    if session_time:
        driver.drive(2, range(1), last_lap=session_time, total_laps=total_laps)

    laps = {"external": external, "session": session.data.previousLaps[0] if session_time else None}
    assert session.state().target_lap is laps[expected_output]


def test_should_not_use_a_rejected_lap_as_the_target(session: RaceSession, driver: Driver) -> None:
    for lap, frames in ((0, 400), (1, 400), (2, 300)):
        driver.drive(lap, frames_per_lap=frames)
    driver.drive(3, range(200), last_lap=91_000)
    first, second = session.data.previousLaps

    targets = []
    for lap, is_rejected in ((first, True), (second, True), (first, False)):
        session.set_lap_rejected(lap, is_rejected)
        driver.drive(3, range(200, 202), last_lap=91_000)
        targets.append((session.state().target_lap, session.data.target.closest_index))

    assert targets == [(second, 151), (None, None), (first, 201)]


@pytest.mark.parametrize("component", [CoachingMessages, CornerAnalysis])
def test_should_coach_against_the_target_lap(
    monkeypatch: pytest.MonkeyPatch, session: RaceSession, component: type,
) -> None:
    external, completed = Lap(80_000, [make_point()]), Lap(90_000, [make_point()])
    session.set_reference_lap(external)
    references = []
    monkeypatch.setattr(session.data.cornerComparer, "compare",
                        lambda lap, reference: references.append(reference) or LapComparison(0, [], []))
    config = RaceConfig()
    config.messageAdvanceTime = 5

    component(config, session.data, None).completedLap(make_point(), completed, True)

    assert references == [external]


def test_should_report_time_lost_to_an_external_lap(session: RaceSession, driver: Driver) -> None:
    driver.drive(0)
    driver.drive(1)
    session.set_reference_lap(copy.copy(session.data.curLap))

    driver.drive(2, range(201), frames_per_lap=2 * FRAMES_PER_LAP)

    # Half as fast: after 200 frames the car is where the reference was after 100
    assert session.state().time_difference_ms == pytest.approx(100 * 1000 / 59.94)


@pytest.mark.parametrize(("in_race", "is_paused", "expected_output"), [
    pytest.param(True, False, DrivingState.ON_TRACK, id="driving"),
    pytest.param(True, True, DrivingState.PAUSED, id="paused"),
    pytest.param(False, True, DrivingState.IN_MENU, id="menu"),
])
def test_should_report_driving_state_and_connection_age(
    detector: FakeDetector, recorder: Recorder, in_race: bool, is_paused: bool, expected_output: DrivingState,
) -> None:
    times = iter([10.0, 13.5])
    session = RaceSession(RaceConfig(), recorder, detector, clock=lambda: next(times))
    session.process(make_point(in_race=in_race, is_paused=is_paused))

    state = session.state()

    assert (state.driving, state.connection_age_s) == (expected_output, 3.5)


@pytest.mark.parametrize(("lost", "expected_output"), [
    pytest.param(3, ([1001, 1002, 1003, 1004, 1005], []), id="filled"),
    pytest.param(50, ([1001, 1052], ["lost 50"]), id="too many"),
])
def test_should_fill_small_gaps_and_report_large_ones(
    driver: Driver, recorder: Recorder, lost: int, expected_output: tuple[list[int], list[str]],
) -> None:
    driver.drive(1, range(1))
    driver.packet_id += lost
    driver.drive(1, range(lost + 1, lost + 2))

    assert (recorder.driven_packet_ids, recorder.events) == expected_output
