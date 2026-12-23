"""What the Review and Home screens say, independent of how it is drawn."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from sb import helpers
from sb.analysis.coaching_generator import build_advice_text
from sb.analysis.corner_report import OFF_TRACK_TEXT, biggest_losses, lap_split_text
from sb.analysis.lap_comparator import CornerDelta, LapComparison
from sb.lap_library import LAYOUT_SEPARATOR, LapRecord, SessionSummary
from sb.laps import Lap
from sb.race.fuel import ELECTRIC_CAPACITY
from sb.race.stints import LapFigures, Stint, StintLog
from sb.ui.tips import MAX_BRAKE_SUGGESTION_M

NO_VALUE = "-"
WHEELS = ("FL", "FR", "RL", "RR")
CAR_SEPARATOR = " - "  # between maker and model, see helpers.idToCar()
MAIN_LAYOUT = "Full Course"
MAP_FRAME_STEP = 10
BYTES_PER_MB, BYTES_PER_GB = 10**6, 10**9

type Position = tuple[float, float]


@dataclass(frozen=True)
class LapEntry:
    """A completed lap of the session. The key is passed back to the app, which knows what it means."""

    key: object
    number: int
    lap: Lap
    is_rejected: bool

    @property
    def has_time(self) -> bool:
        return self.lap.time is not None and self.lap.time > 0

    @property
    def is_usable(self) -> bool:
        """Whether other laps can be measured against it"""
        return self.lap.valid and self.has_time and not self.is_rejected


@dataclass(frozen=True)
class HomeView:
    connection: str
    detail: str
    is_connected: bool
    best_laps: list[LapRecord]
    sessions: list[SessionSummary]
    library_size_bytes: int
    library_lap_count: int | None = None
    loaded_key: tuple[str, str, int] | None = None  # of the session that is loaded, or being loaded
    loading: str = ""  # progress, empty when it is done


class LapStatus(StrEnum):
    TIMED = "timed"
    NOT_VALID = "not valid"
    PIT = "pit"


@dataclass(frozen=True)
class LapRow:
    number: int
    text: str
    status: LapStatus
    is_rejected: bool
    is_fastest: bool


@dataclass(frozen=True)
class CornerLine:
    corner_id: int
    text: str
    difference_ms: float | None = None  # None without a comparison, or off the track
    is_highlighted: bool = False


@dataclass(frozen=True)
class MapMark:
    corner_id: int
    line: list[Position]
    apex: Position


@dataclass(frozen=True)
class Advice:
    corner_id: int
    text: str
    difference: str
    detail: str = ""


@dataclass(frozen=True)
class CornersView:
    title: str
    subtitle: str
    corners: list[CornerLine]
    split: str
    map_line: list[Position]
    marks: list[MapMark]
    advice: list[Advice]
    has_reference: bool


@dataclass(frozen=True)
class StintRow:
    """The stop figures describe the stop that ended the stint"""

    number: int
    laps: str
    tyres: str
    fuel_use: str = NO_VALUE
    fuel_added: str = NO_VALUE
    hottest: str = NO_VALUE
    hottest_celsius: float | None = None
    best_lap: str = NO_VALUE
    stopped: str = NO_VALUE


@dataclass(frozen=True)
class FuelTyresView:
    subtitle: str
    stints: list[StintRow] = field(default_factory=list)
    fuel_percent: list[float] = field(default_factory=list)  # one per lap
    temperatures: list[tuple[float, ...]] = field(default_factory=list)  # one per lap, in the order of WHEELS
    stops: list[int] = field(default_factory=list)  # number of laps before each stop


@dataclass(frozen=True)
class HomeCard:
    title: str
    detail: str
    value: str = ""
    is_marked: bool = False


class LapSelection:
    """Which lap is shown, and which one it is compared with"""

    def __init__(self) -> None:
        self.entries: list[LapEntry] = []  # newest first
        self.selected: LapEntry | None = None
        self.candidate: LapEntry | None = None  # while the lap to compare with is being chosen
        self._target: Lap | None = None
        self._chosen: LapEntry | None = None

    @property
    def is_choosing(self) -> bool:
        return self.candidate is not None

    def update(self, laps: list[LapEntry], target: Lap | None) -> None:
        """Keeps the selection, but moves on to a new lap if the newest one was selected"""
        follows_newest = self.selected is None or self.selected is self.entries[0]
        has_new_lap = bool(laps) and all(laps[-1].key != entry.key for entry in self.entries)
        self.entries, self._target = laps[::-1], target
        self.selected = None if follows_newest and has_new_lap else self._current(self.selected)
        self.selected = self.selected or next(iter(self.entries), None)
        self._chosen = self._current(self._chosen)
        self.candidate = self._current(self.candidate)
        if self.candidate not in self._candidates():
            self.candidate = None

    def move(self, step: int) -> None:
        if self.is_choosing:
            self.candidate = _neighbour(self._candidates(), self.candidate, step)
        elif self.selected is not None:
            self.selected = _neighbour(self.entries, self.selected, step)

    def pick(self, entry: LapEntry) -> None:
        if not self.is_choosing:
            self.selected = entry
        elif entry in self._candidates():
            self.candidate = entry
            self.confirm_choice()

    def start_choosing(self) -> None:
        candidates = self._candidates()
        compared = self.compared_entry()
        self.candidate = compared if compared in candidates else next(iter(candidates), None)

    def confirm_choice(self) -> None:
        self._chosen, self.candidate = self.candidate, None

    def compare_with_default(self) -> None:
        self._chosen = self.candidate = None

    def cancel_choosing(self) -> None:
        self.candidate = None

    def compared_lap(self) -> Lap | None:
        selected, chosen, target = self.selected, self._chosen, self._target
        if selected is None:
            return None
        if chosen is not None and chosen.is_usable and chosen is not selected:
            return chosen.lap
        if target is not None and target.valid and target is not selected.lap:
            return target
        next_best = fastest_entry(self._candidates())
        return next_best.lap if next_best else None

    def anchor_lap(self) -> Lap | None:
        """The lap that gives the corners their places and numbers, the same one as in the tips of Drive"""
        if self._target is not None and self._target.valid:
            return self._target
        fastest = fastest_entry(self.entries)
        return fastest.lap if fastest else None

    def compared_entry(self) -> LapEntry | None:
        lap = self.compared_lap()
        return next((entry for entry in self.entries if entry.lap is lap), None)

    def _candidates(self) -> list[LapEntry]:
        return [entry for entry in self.entries if entry.is_usable and entry is not self.selected]

    def _current(self, old: LapEntry | None) -> LapEntry | None:
        return next((entry for entry in self.entries if old is not None and entry.key == old.key), None)


def _neighbour(entries: list[LapEntry], entry: LapEntry, step: int) -> LapEntry:
    index = next(i for i, other in enumerate(entries) if other is entry)
    return entries[min(max(index + step, 0), len(entries) - 1)]


# Laps and corners. All functions expect the newest lap first.

def build_lap_rows(entries: list[LapEntry], log: StintLog) -> list[LapRow]:
    fastest = fastest_entry(entries)
    return [
        _lap_row(entry, figures is not None and _ends_with_stop(figures, log), entry is fastest)
        for entry, figures in _match_figures(entries, log.laps)
    ]


def fastest_entry(entries: Iterable[LapEntry]) -> LapEntry | None:
    return min((e for e in entries if e.is_usable), key=lambda e: e.lap.time, default=None)


def build_corners_view(
    selection: LapSelection, reference: Lap | None, comparison: LapComparison
) -> CornersView:
    entry = selection.selected
    difference = _lap_difference(entry, reference)
    losses = biggest_losses(comparison.deltas)
    return CornersView(
        title=f"Lap {entry.number}   {_time_text(entry.lap.time)}",
        subtitle=_corners_subtitle(selection, reference, difference),
        corners=_corner_lines(comparison, losses, None if reference is None else _short_name(selection)),
        split=lap_split_text(difference, comparison) if difference is not None else "",
        map_line=map_line(entry.lap if entry.lap.valid or reference is None else reference),
        marks=map_marks(entry.lap, comparison, [delta.corner_id for delta in losses]),
        advice=[_advice(delta) for delta in losses],
        has_reference=reference is not None,
    )


def format_difference(milliseconds: float) -> str:
    return f"{round(milliseconds / 1000, 2) + 0.0:+.2f}"  # adding 0.0 turns -0.0 into 0.0


def _match_figures(
    entries: list[LapEntry], figures: list[LapFigures]
) -> list[tuple[LapEntry, LapFigures | None]]:
    """Lap numbers repeat after a restart, so both lists are followed from the newest lap back"""
    matches, end = [], len(figures)
    for entry in entries:
        index = next((i for i in range(end - 1, -1, -1) if figures[i].lap_number == entry.number), None)
        matches.append((entry, None if index is None else figures[index]))
        end = end if index is None else index
    return matches


def _ends_with_stop(figures: LapFigures, log: StintLog) -> bool:
    is_last = figures.lap_number == log.stints[figures.stint_index].last_lap
    return is_last and _stop_after(figures.stint_index, log) is not None


def _lap_row(entry: LapEntry, is_pit_lap: bool, is_fastest: bool) -> LapRow:
    status = LapStatus.TIMED
    if is_pit_lap:
        status = LapStatus.PIT
    elif not entry.lap.valid:
        status = LapStatus.NOT_VALID
    text = _time_text(entry.lap.time) if status is LapStatus.TIMED else status.value
    return LapRow(entry.number, text, status, entry.is_rejected, is_fastest)


def _time_text(milliseconds: float | None) -> str:
    return helpers.msToTime(milliseconds) if milliseconds is not None and milliseconds > 0 else "no time"


def _lap_difference(entry: LapEntry, reference: Lap | None) -> float | None:
    if reference is None or not reference.time or not entry.has_time:
        return None
    return entry.lap.time - reference.time


def _corners_subtitle(selection: LapSelection, reference: Lap | None, difference: float | None) -> str:
    entry = selection.selected
    notes = [] if entry.lap.valid else ["Not valid"]
    if entry.is_rejected:
        notes.append("Rejected")
    if reference is None:
        notes.append("No other valid lap to compare with yet")
    else:
        gap = "Compared with" if difference is None else f"{difference / 1000:+.3f} s against"
        notes.append(f"{gap} {_reference_name(selection, reference)}")
    return ".  ".join(notes)


def _reference_name(selection: LapSelection, reference: Lap) -> str:
    entry = selection.compared_entry()
    if entry is None:
        return f"your saved lap, {_time_text(reference.time)}"
    if entry is fastest_entry(selection.entries):
        return f"lap {entry.number}, your best this session"
    if entry is fastest_entry(other for other in selection.entries if other is not selection.selected):
        return f"lap {entry.number}, your next best"
    return f"lap {entry.number}, {_time_text(reference.time)}"


def _short_name(selection: LapSelection) -> str:
    entry = selection.compared_entry()
    return f"lap {entry.number}" if entry else "saved lap"


def _corner_lines(
    comparison: LapComparison, losses: list[CornerDelta], compared_name: str | None
) -> list[CornerLine]:
    if compared_name is None:
        return [CornerLine(corner.corner_id, f"{corner.time_ms / 1000:.2f} s") for corner in comparison.corners]

    differences = {delta.corner_id: delta.time_delta_ms for delta in comparison.deltas}
    highlighted = {delta.corner_id for delta in losses}
    driven = {corner.corner_id for corner in comparison.corners}
    return [
        CornerLine(i, format_difference(differences[i]), differences[i], i in highlighted)
        if i in differences else CornerLine(i, f"{compared_name} went wide" if i in driven else OFF_TRACK_TEXT.lower())
        for i in range(1, comparison.corner_count + 1)
    ]


def _advice(delta: CornerDelta) -> Advice:
    text, detail = build_advice_text(delta).capitalize(), ""
    if delta.classification == "BRAKED EARLY":
        metres = -delta.brake_point_delta_m
        text = f"Brake later +{min(metres, MAX_BRAKE_SUGGESTION_M):.0f} m"
        detail = f"braked {metres:.0f} m earlier" if round(metres) > MAX_BRAKE_SUGGESTION_M else ""
    elif delta.classification == "LOST TIME":
        text = _largest_speed_loss(delta)
    return Advice(delta.corner_id, text, format_difference(delta.time_delta_ms), detail)


def _largest_speed_loss(delta: CornerDelta) -> str:
    change, place = min((delta.entry_speed_delta, "entry"), (delta.apex_speed_delta, "apex"),
                        (delta.exit_speed_delta, "exit"))
    return f"{-change:.0f} km/h slower at {place}" if round(change) < 0 else "No clear cause"


def map_line(lap: Lap) -> list[Position]:
    line = _positions(lap, 0, len(lap.points))
    return line + line[:1] if lap.valid else line


def map_marks(lap: Lap, comparison: LapComparison, corner_ids: list[int]) -> list[MapMark]:
    corners = {corner.corner_id: corner for corner in comparison.corners}
    marked = [corners[corner_id] for corner_id in corner_ids]
    return [
        MapMark(corner.corner_id, _positions(lap, corner.entry_index, corner.exit_index + 1),
                *_positions(lap, corner.apex_index, corner.apex_index + 1))
        for corner in marked
    ]


def _positions(lap: Lap, start: int, stop: int) -> list[Position]:
    return [(point.position_x, point.position_z) for point in lap.points[start:stop:MAP_FRAME_STEP]]


# Fuel and tyres. All functions expect the newest lap first.

def build_fuel_tyres_view(entries: list[LapEntry], log: StintLog) -> FuelTyresView:
    if not log.laps:
        return FuelTyresView("No laps yet")

    percent = 100 / _fuel_capacity(entries)
    stops = [sum(lap.stint_index < index for lap in log.laps)
             for index, stint in enumerate(log.stints) if _began_with_stop(stint)]
    return FuelTyresView(
        subtitle=_race_summary(entries, log.laps, len(stops)),
        stints=_stint_rows(entries, log, percent),
        fuel_percent=[lap.fuel_left * percent for lap in log.laps],
        temperatures=[lap.average_temperatures.values() for lap in log.laps],
        stops=stops,
    )


def _fuel_capacity(entries: list[LapEntry]) -> float:
    capacity = entries[0].lap.points[-1].fuel_capacity if entries else 0
    return capacity or ELECTRIC_CAPACITY


def _race_summary(entries: list[LapEntry], laps: list[LapFigures], stop_count: int) -> str:
    parts = [count_text(len(laps), "lap"), count_text(stop_count, "stop") if stop_count else "no stops"]
    last_point = entries[0].lap.points[-1] if entries else None
    position = laps[-1].position
    if last_point is not None and last_point.total_positions > 1 and position > 0:
        is_finished = 0 < last_point.total_laps <= laps[-1].lap_number
        parts.append(f"{'finished ' if is_finished else ''}P{position} of {last_point.total_positions}")
    return ", ".join(parts)


def count_text(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _stint_rows(entries: list[LapEntry], log: StintLog, percent: float) -> list[StintRow]:
    """Leaves out starts that were given up before the end of a lap"""
    times: dict[int, list[float]] = {}
    for entry, figures in _match_figures(entries, log.laps):
        if figures is not None and entry.is_usable:
            times.setdefault(figures.stint_index, []).append(entry.lap.time)

    last = len(log.stints) - 1
    shown = [index for index, stint in enumerate(log.stints)
             if stint.completed_laps or _began_with_stop(stint) or index == last]
    return [_stint_row(number, index, log, percent, times.get(index, []))
            for number, index in enumerate(shown, start=1)]


def _stint_row(number: int, index: int, log: StintLog, percent: float, times: list[float]) -> StintRow:
    laps = [lap for lap in log.laps if lap.stint_index == index]
    stint, stop = log.stints[index], _stop_after(index, log)
    wheel, peak = _hottest(laps)
    return StintRow(
        number=number,
        laps=_lap_range(stint),
        tyres=_tyres_text(stint),
        fuel_use=f"{sum(lap.fuel_used for lap in laps) / len(laps) * percent:.1f}% / lap" if laps else NO_VALUE,
        fuel_added=f"+{stop.fuel_added * percent:.0f}%" if stop and stop.fuel_added > 0 else NO_VALUE,
        hottest=NO_VALUE if peak is None else f"{wheel} {peak:.0f}°",
        hottest_celsius=peak,
        best_lap=_time_text(min(times)) if times else NO_VALUE,
        stopped=f"{stop.standing_seconds:.0f} s" if stop else NO_VALUE,
    )


def _stop_after(index: int, log: StintLog) -> Stint | None:
    """The log keeps the figures of a stop with the stint that follows it"""
    following = log.stints[index + 1] if index + 1 < len(log.stints) else None
    return following if following is not None and _began_with_stop(following) else None


def _began_with_stop(stint: Stint) -> bool:
    return stint.standing_seconds > 0


def _tyres_text(stint: Stint) -> str:
    if not _began_with_stop(stint):
        return "Start"
    return "New" if stint.tyres_changed else "Kept"


def _lap_range(stint: Stint) -> str:
    if stint.last_lap in (None, stint.first_lap):
        return str(stint.first_lap)
    return f"{stint.first_lap}-{stint.last_lap}"


def _hottest(laps: list[LapFigures]) -> tuple[str, float | None]:
    peaks = [(peak, wheel) for lap in laps for wheel, peak in zip(WHEELS, lap.peak_temperatures.values())]
    if not peaks:
        return "", None
    peak, wheel = max(peaks)
    return wheel, peak


# Home

def build_best_lap_cards(records: list[LapRecord]) -> list[HomeCard]:
    return [
        HomeCard(track_title(record.track), f"{_car_name(record.car_id)}   {date_text(record.driven_at)}",
                 _time_text(record.time_ms))
        for record in sorted(records, key=lambda record: record.driven_at, reverse=True)
    ]


def build_session_cards(sessions: list[SessionSummary]) -> list[HomeCard]:
    return [
        HomeCard(track_title(session.track), ", ".join((
            count_text(session.lap_count, "lap"),
            f"{_time_text(session.best_time_ms)} best" if session.best_time_ms else "all rejected",
            date_text(session.last_driven_at))))
        for session in sorted(sessions, key=lambda session: session.last_driven_at, reverse=True)
    ]


def loaded_text(session: SessionSummary) -> str:
    return f"Loaded: {count_text(session.lap_count, 'lap')}, {date_text(session.last_driven_at)}"


def library_text(view: HomeView) -> str:
    size = view.library_size_bytes
    size_text = f"{size / BYTES_PER_GB:.1f} GB" if size >= BYTES_PER_GB else f"{size / BYTES_PER_MB:.0f} MB"
    if view.library_lap_count is None:
        return size_text
    return f"{count_text(view.library_lap_count, 'lap')}, {size_text}"


def track_title(track: str) -> str:
    return track.removesuffix(LAYOUT_SEPARATOR + MAIN_LAYOUT).replace(LAYOUT_SEPARATOR, ", ", 1)


def car_title(name: str) -> str:
    return name.replace(CAR_SEPARATOR, " ", 1)


def _car_name(car_id: int) -> str:
    if not helpers.carIds:
        helpers.loadCarIds()
    return car_title(helpers.idToCar(car_id))


def date_text(moment: datetime) -> str:
    local = moment.astimezone()
    return f"{local.day} {local:%b}"
