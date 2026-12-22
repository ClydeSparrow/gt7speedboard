import shutil
from pathlib import Path

import pytest

from sb.laps import loadLap
from sb.trackdetector import TrackDetector

TRACKS = Path(__file__).parent.parent / "tracks"
DRIVEN, OTHER = "Alsace - Village", "Alsace - Test Course"


def test_should_identify_the_track_without_a_thread(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "tracks").mkdir()
    for name in (DRIVEN, OTHER):
        shutil.copy(TRACKS / f"{name}.gt7track", tmp_path / "tracks")
    monkeypatch.chdir(tmp_path)
    driven, other = (loadLap(str(TRACKS / f"{name}.gt7track")).points for name in (DRIVEN, OTHER))

    detector = TrackDetector(synchronous=True)
    for point in driven * 4:
        detector.addPoint(point)

    assert detector.getTrack() == DRIVEN
    assert detector.isOnTrack(driven)
    assert not detector.isOnTrack(driven + other)


def test_should_forget_earlier_hits_after_reset(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "tracks").mkdir()
    shutil.copy(TRACKS / f"{DRIVEN}.gt7track", tmp_path / "tracks")
    monkeypatch.chdir(tmp_path)
    driven = loadLap(str(TRACKS / f"{DRIVEN}.gt7track")).points
    detector = TrackDetector(synchronous=True)
    for point in driven * 4:
        detector.addPoint(point)

    detector.reset()

    assert not any(detector.tracks[0].hits)
    assert not detector.trackIdentified()
