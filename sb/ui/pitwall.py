"""Connects the race engine with the lap library, the tips and the Drive screen, without any Qt."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from sb.analysis.lap_comparator import AnchoredComparer
from sb.analysis.sections import MIN_LAPS, SectionStudy, laps_to_study
from sb.analysis.track_corners import corners_of_track
from sb.lap_library import LapLibrary, LapOrder, LapQuery, LapRecord, SessionSummary
from sb.race.config import RaceConfig
from sb.race.listener import RaceListener
from sb.race.session import RaceSession
from sb.race.state import DrivingState, RaceState
from sb.ui.background import skip_in_garbage_collection
from sb.ui.drive_view import DriveModel
from sb.ui.engineer import Engineer, Voice
from sb.ui.lap_keeper import LapKeeper, extras_of_last_lap
from sb.ui.saved_session import SavedLap, SessionLoader
from sb.ui.tips import Tip, make_tips

if TYPE_CHECKING:
    from sb.gt7telepoint import Point
    from sb.laps import Lap
    from sb.race.track_follower import TrackSource
    from sb.ui.background import Background
    from sb.ui.lap_keeper import SessionLap


# The game sends single packets of a car that is not on track in the middle of a race
MIN_AWAY_PACKETS = 30


@dataclass(frozen=True)
class LibraryOverview:
    best_laps: list[LapRecord] = field(default_factory=list)
    sessions: list[SessionSummary] = field(default_factory=list)
    size_bytes: int = 0
    lap_count: int = 0


@dataclass(frozen=True)
class PitwallOptions:
    is_saving: bool = True
    has_instructions: bool = True
    has_engineer: bool = True


@dataclass(frozen=True)
class Lesson:
    """The laps that the tips come from"""

    lap: Lap
    target: Lap  # when the lap was driven


class Pitwall(RaceListener):
    def __init__(
        self, library: LapLibrary | None, background: Background, detector: TrackSource,
        options: PitwallOptions = PitwallOptions(), voice: Voice | None = None,
    ) -> None:
        self._library = library
        self._background = background
        self._track: str | None = None
        self._newest_request: object = None
        self._packets_away = MIN_AWAY_PACKETS
        self._comparer = AnchoredComparer()
        self._study_comparer = AnchoredComparer()  # for the worker thread only
        self._lesson: Lesson | None = None
        self._tips_anchor: Lap | None = None

        self.session = RaceSession(RaceConfig(), self, detector)
        self.drive = DriveModel(self.session.data.target, options.has_instructions)
        self.engineer = Engineer(voice, options.has_engineer)
        self.keeper = LapKeeper(library, background, options.is_saving)
        self.saved = SessionLoader(library, background)

    def process(self, packet: Point | bytes, raw: bytes | None = None) -> None:
        self.session.process(packet, raw)
        is_on_track = self.session.state().driving is DrivingState.ON_TRACK
        self._packets_away = 0 if is_on_track else self._packets_away + 1

    def state(self) -> RaceState:
        """Like that of the session, but a pause or a menu counts only after half a second"""
        state = self.session.state()
        if self._packets_away < MIN_AWAY_PACKETS:
            return replace(state, driving=DrivingState.ON_TRACK)
        return state

    # Events of the race session

    def addPoint(self, curPoint: Point, curLap: Lap) -> None:
        self._update_tips()
        state = self.session.state()
        self.drive.add_point(curPoint, state)
        self.engineer.follow(state, self.drive.road)

    def completedLap(self, curPoint: Point, lastLap: Lap, isFullLap: bool) -> None:
        data = self.session.data
        lap, target = data.previousLaps[-1], data.target.lap
        self.keeper.add(lap, extras_of_last_lap(self.session.stints))
        can_compare = isFullLap and target is not None and target.valid
        self._use_lesson(Lesson(lap, target) if can_compare else None)
        self.engineer.lap_finished(lap if isFullLap and lap.valid else None, target if can_compare else None)
        skip_in_garbage_collection()

    def newSession(self) -> None:
        self._use_lesson(None)
        self.drive.restart()
        self.engineer.restart()
        self.keeper.restart()
        if self.session.state().track == self._track:  # another car, or else newTrack follows
            self._load_best_lap()

    def newTrack(self, curPoint: Point, track: str) -> None:
        self._track = track
        corners = corners_of_track(track)
        self._comparer, self._study_comparer = AnchoredComparer(corners), AnchoredComparer(corners)
        self._use_lesson(self._lesson)  # its tips get the numbers of the track
        self.keeper.set_track(track)
        self._load_best_lap()

    # Requests of the driver

    def toggle_rejected(self, entry: SessionLap) -> None:
        self.keeper.toggle_rejected(entry)
        self.session.set_lap_rejected(entry.lap, entry.is_rejected)
        if self._lesson is not None and entry.lap in (self._lesson.lap, self._lesson.target):
            self._use_lesson(None)
        self._load_best_lap()  # it may have been this one

    def load_session(self, summary: SessionSummary, on_ready: Callable[[], None]) -> None:
        def use() -> None:
            self._use_lesson(self._lesson)
            on_ready()

        self.saved.load(summary, use)

    def unload_session(self) -> None:
        self.saved.unload()
        self._use_lesson(self._lesson)

    def toggle_saved_rejected(self, saved: SavedLap) -> None:
        self.saved.toggle_rejected(saved)
        self._use_lesson(self._lesson)
        self._load_best_lap()

    def saved_laps(self) -> list[Lap]:
        """Of the loaded session, if they were driven here in this car"""
        return self.saved.session.usable_laps(*self._track_and_car()) if self.saved.session else []

    def load_overview(self, on_done: Callable[[LibraryOverview], None]) -> None:
        if self._library is not None:
            self._background.submit(lambda: _overview(self._library), on_done)

    def _use_lesson(self, lesson: Lesson | None) -> None:
        self._lesson = lesson
        self._tips_anchor = None
        self.drive.set_tips(())

    def _update_tips(self) -> None:
        """Corners are measured at the current target, like on the Review screen. That lap can change
        after the lap was finished, for example because it was the best one."""
        anchor = self.session.data.target.lap
        if self._lesson is None or anchor is None or anchor is self._tips_anchor:
            return
        self._tips_anchor = anchor
        lap = self._lesson.lap
        known_laps = self._usable_laps(anchor)
        if len(known_laps) >= MIN_LAPS:
            self._study_laps(known_laps, anchor)
        else:
            self._use_tips(make_tips(self._comparer.compare(lap, self._lesson.target, anchor), lap.points))

    def _use_tips(self, tips: list[Tip]) -> None:
        self.drive.set_tips(tips)
        self.engineer.use_tips(tip.corner for tip in tips)

    def _usable_laps(self, anchor: Lap) -> list[Lap]:
        laps = [entry.lap for entry in self.keeper.laps if entry.lap.valid and not entry.is_rejected]
        return laps_to_study([*self.saved_laps(), *laps], anchor)

    def _study_laps(self, known_laps: list[Lap], anchor: Lap) -> None:
        """Compares each corner with a lap that was good there. The best lap can be slow in some corners,
        and measuring all laps takes too long for the time between two packets."""
        lesson, comparer = self._lesson, self._study_comparer

        def work() -> list[Tip]:
            study = SectionStudy(known_laps, anchor, comparer)
            return make_tips(study.compare(lesson.lap), lesson.lap.points)

        def use(tips: list[Tip]) -> None:
            if lesson is self._lesson and anchor is self._tips_anchor:
                self._use_tips(tips)

        self._background.submit(work, use)

    def _load_best_lap(self) -> None:
        library, wanted = self._library, self._track_and_car()
        if library is None or None in wanted:
            return

        request = self._newest_request = object()

        def use(found: tuple[LapRecord, Lap] | None) -> None:
            if request is self._newest_request and wanted == self._track_and_car():
                self.session.set_reference_lap(found[1] if found else None)
                skip_in_garbage_collection()

        self._background.submit(lambda: library.load_best(*wanted), use)

    def _track_and_car(self) -> tuple[str | None, int | None]:
        state = self.session.state()
        return state.track, state.car_id


def _overview(library: LapLibrary) -> LibraryOverview:
    best: dict[tuple[str, int], LapRecord] = {}
    for record in library.laps(LapQuery(include_rejected=False, order=LapOrder.FASTEST)):
        best.setdefault((record.track, record.car_id), record)
    newest_first = sorted(best.values(), key=lambda record: record.driven_at, reverse=True)
    totals = library.totals()
    return LibraryOverview(newest_first, library.recent_sessions(), totals.size_bytes, totals.lap_count)
