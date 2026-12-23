import threading
from types import SimpleNamespace

import pytest

from sb.analysis.lap_comparator import AnchoredComparer, LapComparison
from sb.lap_library import LapExtras
from sb.laps import Lap
from sb.ui.background import Background
from sb.ui.lap_keeper import LapKeeper
from sb.ui.pitwall import Lesson, Pitwall
from test_lap_comparator import CRUISE_KMH, FIRST_CORNER, SECOND_CORNER, TWO_CORNERS, _between, _drive
from test_race_session import CAR, OTHER_CAR, Driver, FakeDetector, make_point

SPA = "Spa - Full"


class FakeLibrary:
    def __init__(self) -> None:
        self.saved: list[tuple[Lap, str]] = []
        self.marks: list[tuple[str, int]] = []
        self.best: Lap | None = None
        self.may_load = threading.Event()
        self.may_load.set()

    def add(self, lap: Lap, track: str, *details: object) -> SimpleNamespace:
        self.saved.append((lap, track))
        return SimpleNamespace(id=len(self.saved))

    def reject(self, lap_id: int) -> None:
        self.marks.append(("reject", lap_id))

    def unreject(self, lap_id: int) -> None:
        self.marks.append(("unreject", lap_id))

    def load_best(self, track: str, car_id: int) -> tuple[None, Lap] | None:
        self.may_load.wait(5)
        return (None, self.best) if car_id == CAR else None


class DirectWork:
    """A background that works at once"""

    def submit(self, work, on_done=None) -> None:
        result = work()
        if on_done is not None:
            on_done(result)


@pytest.fixture
def library() -> FakeLibrary:
    return FakeLibrary()


@pytest.fixture
def detector() -> FakeDetector:
    return FakeDetector()


@pytest.mark.parametrize(("change", "expected_output"), [
    pytest.param({}, [1, 2], id="same car"),
    pytest.param({"car_id": OTHER_CAR}, [], id="another car in between"),
])
def test_should_save_laps_once_their_track_is_known(
    library: FakeLibrary, detector: FakeDetector, change: dict[str, int], expected_output: list[int],
) -> None:
    driver = Driver(Pitwall(library, DirectWork(), detector).session)
    for lap in (0, 1, 2):
        driver.drive(lap)
    driver.drive(3, range(1))
    assert library.saved == []

    detector.track = SPA
    driver.drive(3, range(1, 3), **change)

    assert [lap.points[0].current_lap for lap, track in library.saved if track == SPA] == expected_output


def test_should_ignore_the_best_lap_of_the_car_that_was_left(
    monkeypatch: pytest.MonkeyPatch, library: FakeLibrary, detector: FakeDetector,
) -> None:
    library.best = Lap(80_000, [make_point()])
    library.may_load.clear()
    background = Background()
    pitwall = Pitwall(library, background, detector)
    driver = Driver(pitwall.session)
    detector.track = SPA
    driver.drive(1, range(3))
    driver.drive(1, range(3, 5), car_id=OTHER_CAR)

    used = []
    monkeypatch.setattr(pitwall.session, "set_reference_lap", used.append)

    library.may_load.set()
    background.close()
    background.deliver()

    assert used == [None]


def test_should_reject_a_lap_that_waits_for_its_track(library: FakeLibrary) -> None:
    keeper = LapKeeper(library, DirectWork())
    keeper.add(Lap(90_000, [make_point()]), None)
    keeper.toggle_rejected(keeper.laps[0])

    keeper.set_track(SPA)
    keeper.toggle_rejected(keeper.laps[0])

    assert library.marks == [("reject", 1), ("unreject", 1)]


def test_should_number_the_tips_after_a_new_best_lap_by_that_lap(
    monkeypatch: pytest.MonkeyPatch, library: FakeLibrary, detector: FakeDetector,
) -> None:
    compared = []
    monkeypatch.setattr(AnchoredComparer, "compare",
                        lambda self, *laps: compared.append(laps) or LapComparison(0, [], []))
    pitwall = Pitwall(library, DirectWork(), detector)
    driver = Driver(pitwall.session)
    for lap, last_lap in ((0, -1), (1, -1), (2, 90_000)):
        driver.drive(lap, last_lap=last_lap)

    driver.drive(3, range(2), last_lap=89_000)

    previous_best, new_best = pitwall.session.data.previousLaps
    assert compared == [(new_best, previous_best, new_best)]


def test_should_give_tips_for_a_corner_that_the_best_lap_got_wrong(
    library: FakeLibrary, detector: FakeDetector,
) -> None:
    pitwall = Pitwall(library, DirectWork(), detector)
    best = _drive(TWO_CORNERS, speed=_between(*SECOND_CORNER, 150, CRUISE_KMH))
    good_second = [_drive(TWO_CORNERS, speed=_between(*FIRST_CORNER, 120, CRUISE_KMH)) for _ in range(5)]
    tips = []
    pitwall.drive.set_tips = tips.append
    for lap in (*good_second, best):
        pitwall.keeper.add(lap, LapExtras())
    pitwall.session.set_reference_lap(best)

    pitwall._use_lesson(Lesson(best, good_second[0]))
    pitwall._update_tips()

    assert [(tip.corner, tip.advice) for tip in tips[-1]] == [("T2", "CARRY SPEED")]


def test_should_finish_saving_before_closing() -> None:
    background, saved = Background(), []
    may_finish = threading.Event()
    background.submit(may_finish.wait)
    background.submit(lambda: saved.append("lap"))
    threading.Timer(0.02, may_finish.set).start()

    background.close()

    assert saved == ["lap"]
