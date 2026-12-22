"""The fixture is the stop on lap 16 of a real race, with tyres and fuel. Steady parts are thinned to every 10th packet."""
from pathlib import Path

import pytest

from sb.gt7telepoint import Point
from sb.packets import iterPackets
from sb.race.config import RaceConfig
from sb.race.listener import RaceListener
from sb.race.pit import PitDetector
from sb.race.session import RaceSession

PACKETS = list(iterPackets((Path(__file__).parent / "fixtures" / "pit_stop.gt7laps").read_bytes()))
ENTRY_INDEX = 12
EXIT_INDEX = next(i for i, (_, plain) in enumerate(PACKETS) if Point(plain, b"").current_lap == 17)


class NoTrack:
    def addPoint(self, p: Point) -> None: ...
    def reset(self) -> None: ...

    def getTrack(self) -> str:
        return "Unknown track"

    def trackIdentified(self) -> bool:
        return False


class PitStops(RaceListener):
    def __init__(self) -> None:
        self.count = 0

    def pitStop(self) -> None:
        self.count += 1


def _points() -> list[Point]:
    return [Point(plain, raw) for raw, plain in PACKETS]


@pytest.mark.parametrize("lost_packets", [
    pytest.param(range(0), id="all packets received"),
    pytest.param(range(ENTRY_INDEX, ENTRY_INDEX + 4), id="entry packets lost"),
])
def test_should_be_in_pit_from_entry_to_exit(lost_packets: range) -> None:
    listener = PitStops()
    session = RaceSession(RaceConfig(), listener, NoTrack())
    in_pit, callback_counts = [], []

    for index, point in enumerate(_points()):
        if index not in lost_packets:
            session.process(point)
        in_pit.append(session.state().in_pit)
        callback_counts.append(listener.count)

    entry = in_pit.index(True)
    assert entry == max(ENTRY_INDEX, lost_packets.stop)
    assert in_pit == [entry <= index < EXIT_INDEX for index in range(len(PACKETS))]
    assert callback_counts == [int(index >= EXIT_INDEX) for index in range(len(PACKETS))]


def test_should_describe_the_stop_and_the_lap_with_refuelling() -> None:
    session = RaceSession(RaceConfig(), PitStops(), NoTrack())
    changes_seen = set()
    for point in _points():
        session.process(point)
        changes_seen.add(session.state().tyres_changed)

    before, after = session.stints.stints
    (lap,) = session.stints.laps
    assert changes_seen == {False, True}
    assert (before.first_lap, before.last_lap, before.tyres_changed) == (16, 16, False)
    assert (after.first_lap, after.last_lap, after.tyres_changed, after.tyre_age_laps) == (17, None, True, 0)
    assert after.fuel_added == pytest.approx(88.15, abs=0.01)
    assert after.standing_seconds == pytest.approx(20.9, abs=0.3)
    assert (lap.lap_number, lap.stint_index, lap.position) == (16, 0, 10)
    assert 0 < lap.fuel_used < 0.5
    assert lap.fuel_left == pytest.approx(100.0)


@pytest.mark.parametrize("states", [
    # packet id, speed in km/h, distance driven in m, in gear
    pytest.param([(1, 120, 0, True), (2, 0, 60, False), (400, 0, 60, False)], id="reset to track"),
    pytest.param([(1, 120, 0, True), (2, 0, 0, False), (60, 0, 60, False), (61, 9, 60, True)], id="short freeze"),
    pytest.param([(1, 120, 0, True), (2, 60, 1, True), (3, 20, 1, True), (4, 0, 1, True)], id="crash"),
    pytest.param([(1, 120, 0, True), (2, 0, 1, True), (3, 0, 1, True)], id="stopped by a wall in gear"),
    pytest.param([(1, 0, 0, False), (400, 0, 0, False), (401, 5, 0, True)], id="standing start"),
])
def test_should_not_take_other_stops_for_a_pit_stop(states: list[tuple[int, float, float, bool]]) -> None:
    detector = PitDetector()
    for packet_id, speed, distance, in_gear in states:
        point = _points()[0]
        point.package_id, point.car_speed, point.in_gear = packet_id, speed, in_gear
        point.position_x += distance
        detector.update(point)

    assert not detector.in_pit


def test_should_leave_the_pit_when_the_race_is_left() -> None:
    session = RaceSession(RaceConfig(), PitStops(), NoTrack())
    points = _points()
    for point in points[:ENTRY_INDEX + 5]:
        session.process(point)

    points[ENTRY_INDEX + 5].in_race = False
    session.process(points[ENTRY_INDEX + 5])

    assert not session.state().in_pit
