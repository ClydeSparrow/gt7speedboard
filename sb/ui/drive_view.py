"""What the Drive screen shows and when, independent of how it is drawn."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING

from sb.race.config import RaceConfig
from sb.race.state import DrivingState, RaceState
from sb.race.stints import TyreTemperatures
from sb.ui.fuel import Fuel, FuelAdvice, FuelWarning, balance_text, laps_to_go, pit_advice, short_warning
from sb.ui.guide import COUNTDOWN_SECONDS, Cue, RoadAhead, TargetGuide

if TYPE_CHECKING:
    from sb.gt7telepoint import Point
    from sb.laps import Lap
    from sb.race.target import TargetLap
    from sb.ui.tips import Tip

SIGNAL_TIMEOUT_S = 2.0
# The panel with tyres and fuel is never shown for less time than this
MIN_PANEL_FRAMES = round(1.5 * RaceConfig.psFPS)
# The position on the target lap is unknown for a moment at the finish line
MAX_HELD_FRAMES = 15

# Further ahead of the target when the lap is first matched means that its start was not seen
MAX_INITIAL_LEAD_MS = 5000

NO_SIGNAL = "NO SIGNAL"
BRAKE_ACTION = "BRAKE"  # first word of the tip to brake later
NOTICES = {
    DrivingState.NO_DATA: NO_SIGNAL,
    DrivingState.PAUSED: "PAUSED",
    DrivingState.IN_MENU: "NOT ON TRACK",
    DrivingState.ON_TRACK: "",
}


class Trend(Enum):
    UNKNOWN = auto()
    EVEN = auto()
    FASTER = auto()
    SLOWER = auto()


@dataclass(frozen=True)
class Difference:
    text: str = "–"
    trend: Trend = Trend.UNKNOWN
    reference: str = "NO LAP TO COMPARE WITH YET"


@dataclass(frozen=True)
class Edges:
    """The frame around the screen. `second` and `filled` belong to the countdown."""

    second: int | None = None
    filled: float = 0.0
    is_braking: bool = False
    is_throttle_point: bool = False


@dataclass(frozen=True)
class FuelPanel:
    level: float
    percent: str
    laps: str
    balance: str
    is_short: bool
    per_lap: str


@dataclass(frozen=True)
class TipText:
    corner: str
    lines: tuple[str, ...]  # short, so that they can be large

    @classmethod
    def of(cls, tip: Tip) -> TipText:
        """"BRAKE" is never one of the large lines, because it would look like the braking point"""
        action, _, detail = tip.advice.partition(" ")
        if action == BRAKE_ACTION:
            word, _, distance = detail.partition(" ")
            return cls(f"{tip.corner} {action}", (word, distance) if distance else (word,))
        return cls(tip.corner, (action, detail) if detail else (action,))


@dataclass(frozen=True)
class DriveView:
    standing: str
    field: str
    distance: str
    difference: Difference
    notice: str
    warning: FuelWarning | None
    is_panel_shown: bool
    tyres: tuple[int, ...]
    fuel: FuelPanel | None
    tip: TipText | None
    edges: Edges


@dataclass(frozen=True)
class PitView:
    standing: str
    notice: str
    fuel_laps: str
    laps_left: str
    fuel_level: float
    fuel_percent: str
    full_tank: str
    advice: FuelAdvice
    has_new_tyres: bool
    tyres: tuple[int, ...]


class PanelSwitch:
    """Chooses between tyres and fuel and the instruction, without flicker"""

    def __init__(self) -> None:
        self.is_panel_shown = True
        self._frames = 0

    def update(self, needs_attention: bool, calm_frames: float) -> None:
        self._frames += 1
        if self.is_panel_shown:
            is_due = needs_attention and self._frames >= MIN_PANEL_FRAMES
        else:
            is_due = not needs_attention and calm_frames >= MIN_PANEL_FRAMES
        if is_due:
            self.is_panel_shown = not self.is_panel_shown
            self._frames = 0


class DriveModel:
    """Follows the race packet by packet, and says what to show whenever it is asked"""

    def __init__(self, target: TargetLap, has_instructions: bool = True) -> None:
        self._target = target
        self.has_instructions = has_instructions
        self.restart()

    def restart(self) -> None:
        self._guide: TargetGuide | None = None
        self._tips: Sequence[Tip] = ()
        self._switch = PanelSwitch()
        self._cue = Cue()
        self.road = RoadAhead(calm_seconds=0)
        self._calm_frames = 0.0
        self._held_frames = 0
        self._difference_ms: float | None = None
        self._matched: tuple[int | None, Lap | None] | None = None  # lap number and target
        self._is_difference_known = False
        self._tyres: tuple[int, ...] = ()
        self._position_before_pit: int | None = None

    def set_tips(self, tips: Sequence[Tip]) -> None:
        self._tips = tips
        self._guide = None

    def set_instructions(self, has_instructions: bool) -> None:
        """Without them the guide still works for the engineer"""
        self.has_instructions = has_instructions

    def add_point(self, point: Point, state: RaceState) -> None:
        self._tyres = tuple(round(value) for value in TyreTemperatures.of(point).values())
        if state.in_pit:
            self._switch = PanelSwitch()
            return
        self._position_before_pit = state.position
        self._look_ahead(state)
        self._switch.update(self._cue.needs_attention, self._calm_frames)

    def view(self, state: RaceState) -> DriveView | PitView:
        return self._pit_view(state) if state.in_pit else self._drive_view(state)

    def _look_ahead(self, state: RaceState) -> None:
        index = self._target.closest_index
        if index is None:
            self._held_frames += 1
            if self._held_frames > MAX_HELD_FRAMES:
                self._cue, self._calm_frames, self._difference_ms = Cue(), float("inf"), None
                self.road = RoadAhead()
            return

        self._held_frames = 0
        self._follow_difference(state)
        if self._guide is None or self._guide.lap is not state.target_lap:
            self._guide = TargetGuide(state.target_lap, self._tips)
        self.road = self._guide.road_from(index)
        if self.has_instructions:
            self._cue, self._calm_frames = self._guide.cue_at(index), self._guide.calm_frames_from(index)
        else:
            self._cue, self._calm_frames = Cue(), float("inf")

    def _follow_difference(self, state: RaceState) -> None:
        self._difference_ms = state.time_difference_ms
        match = (state.current_lap, state.target_lap)
        if match != self._matched and self._difference_ms is not None:
            self._matched = match
            self._is_difference_known = self._difference_ms > -MAX_INITIAL_LEAD_MS

    def _drive_view(self, state: RaceState) -> DriveView:
        notice = _notice(state)
        fuel = Fuel.of(state)
        has_cue = not notice
        standing, field = _standing(state)
        return DriveView(
            standing=standing,
            field=field,
            distance=_distance_text(state),
            difference=self._difference(state),
            notice=notice,
            warning=short_warning(fuel) if fuel else None,
            is_panel_shown=self._switch.is_panel_shown or not has_cue,
            tyres=self._tyres,
            fuel=_fuel_panel(fuel) if fuel else None,
            tip=TipText.of(self._cue.tip) if self._cue.tip else None,
            edges=_edges(self._cue) if has_cue else Edges(),
        )

    def _difference(self, state: RaceState) -> Difference:
        target = self._target.lap
        if target is None or not target.valid:
            return Difference()
        reference = "VS ALL-TIME BEST" if target is self._target.external else "VS SESSION BEST"
        milliseconds = self._difference_ms if state.time_difference_ms is None else state.time_difference_ms
        if milliseconds is None or not self._is_difference_known:
            return Difference(reference=reference)

        seconds = round(milliseconds / 1000, 2)
        if seconds == 0:
            return Difference("0.00", Trend.EVEN, reference)
        return Difference(f"{seconds:+.2f}", Trend.FASTER if seconds < 0 else Trend.SLOWER, reference)

    def _pit_view(self, state: RaceState) -> PitView:
        fuel = Fuel.of(state)
        remaining = laps_to_go(state)
        return PitView(
            standing=_places_text(self._position_before_pit, state.position) if remaining is not None else "",
            notice=_notice(state),
            fuel_laps=f"{fuel.laps:.1f} laps" if fuel.laps is not None else "–",
            laps_left="–" if remaining is None else f"{remaining:.0f}",
            fuel_level=round(fuel.level, 3),
            fuel_percent=f"{100 * fuel.level:.0f}%",
            full_tank=f"full = {1 / fuel.per_lap:.1f} laps" if fuel.per_lap else "",
            advice=pit_advice(fuel),
            has_new_tyres=state.tyres_changed,
            tyres=self._tyres,
        )


def _notice(state: RaceState) -> str:
    if state.connection_age_s is None or state.connection_age_s > SIGNAL_TIMEOUT_S:
        return NO_SIGNAL
    return NOTICES[state.driving]


def _standing(state: RaceState) -> tuple[str, str]:
    if state.laps_left is not None and state.position is not None:
        return f"P{state.position}", f"/ {state.total_positions}" if state.total_positions else ""
    if state.current_lap is None:
        return "", ""
    return f"LAP {state.current_lap}" if state.current_lap > 0 else "OUT LAP", ""


def _distance_text(state: RaceState) -> str:
    remaining = laps_to_go(state)
    if remaining is None:
        return ""
    if state.laps_left == 0:
        return "Finished"
    is_whole = remaining == int(remaining)  # the position on the lap is not known
    return f"{remaining:.0f} laps left" if is_whole else f"{remaining:.1f} laps left"


def _places_text(before: int | None, now: int | None) -> str:
    if now is None:
        return ""
    lost = now - (before or now)
    if lost == 0:
        return f"P{now}  no places lost"
    places = f"{abs(lost)} place{'s' if abs(lost) > 1 else ''}"
    return f"P{now}  {'lost' if lost > 0 else 'gained'} {places}"


def _fuel_panel(fuel: Fuel) -> FuelPanel:
    return FuelPanel(
        level=round(fuel.level, 3),
        percent=f"{100 * fuel.level:.0f}%",
        laps="" if fuel.laps is None else f"{fuel.laps:.1f} laps",
        balance=balance_text(fuel),
        is_short=short_warning(fuel) is not None,
        per_lap="" if fuel.per_lap is None else f"{100 * fuel.per_lap:.1f}% per lap",
    )


def _edges(cue: Cue) -> Edges:
    if cue.is_braking:
        return Edges(is_braking=True)
    if cue.seconds_to_brake is None:
        return Edges(is_throttle_point=cue.is_throttle_point)
    second = min(int(cue.seconds_to_brake) + 1, COUNTDOWN_SECONDS)
    return Edges(second=second, filled=max(round(1 - cue.seconds_to_brake / COUNTDOWN_SECONDS, 2), 0.0))
