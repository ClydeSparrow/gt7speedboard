from pathlib import Path

import pytest

from gt7playbackserver import readPlainPackets
from sb.crypt import salsa20_dec
from sb.gt7telepoint import Point
from sb.laps import loadLaps
from sb.packets import CorruptTelemetryError, iterPackets

FIXTURES = Path(__file__).parent / "fixtures"
BASE = (FIXTURES / "base.gt7lap").read_bytes()  # two real 296-byte packets
TILDE = (FIXTURES / "tilde_corner.gt7lap").read_bytes()  # three real 344-byte packets, mid-corner


def _points(data: bytes) -> list[Point]:
    return [Point(plain, raw) for raw, plain in iterPackets(data)]


def test_should_parse_extended_fields_of_real_tilde_packet() -> None:
    point = _points(TILDE)[0]

    assert point.package_id == 44281
    assert point.car_speed == pytest.approx(122.194, abs=0.001)
    assert (point.steering_angle, point.steering_velocity) == pytest.approx((0.853633, 2.373904), abs=1e-6)
    assert (point.sway, point.heave, point.surge) == pytest.approx((-10.524593, -0.396221, 4.516573), abs=1e-6)
    assert (point.filtered_throttle, point.filtered_brake) == pytest.approx((231 / 2.55, 0))


def test_should_load_lap_file_that_mixes_packet_sizes(tmp_path: Path) -> None:
    path = tmp_path / "mixed.gt7lap"
    path.write_bytes(BASE + TILDE + BASE)

    (lap,) = loadLaps(str(path))

    assert [len(p.raw) for p in lap.points] == [296, 296, 344, 344, 344, 296, 296]
    assert [p.steering_angle is None for p in lap.points] == [True, True, False, False, False, True, True]


def test_should_infer_size_of_unencrypted_packets() -> None:
    plain = [bytes(p) for _, p in iterPackets(TILDE + BASE)]
    data = plain[0] + TILDE[:344] + plain[3] + BASE[:296] + plain[1]

    assert [len(raw) for raw, _ in iterPackets(data)] == [344, 344, 296, 296, 344]


@pytest.mark.parametrize("data", [
    pytest.param(TILDE[:-1], id="truncated 344-byte tail"),
    pytest.param(TILDE[:344] + b"\x01", id="tail shorter than a header"),
    pytest.param(BASE[:296] + bytes(344) + BASE[296:], id="garbage in the middle"),
])
def test_should_reject_corrupt_data(data: bytes) -> None:
    with pytest.raises(CorruptTelemetryError):
        list(iterPackets(data))


def test_should_play_frames_before_truncated_tail(tmp_path: Path) -> None:
    path = tmp_path / "truncated.gt7"
    path.write_bytes(TILDE[:-1])

    assert len(readPlainPackets(str(path))) == 2


def test_should_leave_extended_fields_unset_for_base_packet() -> None:
    point = _points(BASE)[0]

    extended = (point.steering_angle, point.steering_velocity, point.sway, point.heave, point.surge,
                point.filtered_throttle, point.filtered_brake)
    assert extended == (None,) * 7


@pytest.mark.parametrize(("data", "expected_output"), [
    pytest.param(BASE, 296, id="base"),
    pytest.param(TILDE, 344, id="tilde"),
])
def test_should_keep_size_and_extended_bytes_when_rebuilding(data: bytes, expected_output: int) -> None:
    point = _points(data)[0]
    original = salsa20_dec(point.raw)

    point.recreatePackage()

    assert len(point.raw) == expected_output
    assert salsa20_dec(point.raw)[296:] == original[296:]


@pytest.mark.parametrize(("start", "end", "expected_output"), [
    pytest.param(TILDE[:344], TILDE[344:688], (344, pytest.approx(0.870998, abs=1e-6)), id="both extended"),
    pytest.param(BASE[:296], TILDE[:344], (296, None), id="base to tilde"),
    pytest.param(TILDE[:344], BASE[:296], (296, None), id="tilde to base"),
])
def test_should_interpolate_extended_fields_only_when_both_have_them(
    start: bytes, end: bytes, expected_output: tuple[int, float | None],
) -> None:
    point, other = _points(start)[0], _points(end)[0]

    point.interpolate(other, 0.5)

    saved = _points(bytes(point.raw))[0]
    assert (len(saved.raw), saved.steering_angle) == expected_output


@pytest.mark.parametrize("data", [pytest.param(BASE, id="base"), pytest.param(TILDE, id="tilde")])
def test_should_read_back_the_same_values_after_rebuilding(data: bytes) -> None:
    point = _points(data)[0]
    original = _comparable_fields(point)

    point.recreatePackage()

    rebuilt = _comparable_fields(_points(bytes(point.raw))[0])
    assert rebuilt == {name: pytest.approx(value, rel=1e-5, abs=1e-5) if isinstance(value, float) else value
                       for name, value in original.items()}


def _comparable_fields(point: Point) -> dict[str, object]:
    # raw differs by encryption seed, which is also stored in the packet as unknown[0x40]
    fields = {name: value for name, value in vars(point).items() if name not in ("raw", "unknown")}
    return fields | {hex(offset): value for offset, value in point.unknown.items() if offset != 0x40}
