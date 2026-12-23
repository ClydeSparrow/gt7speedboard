"""Decides what the race engineer says and when. Says one thing at a time, and nothing under braking."""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from sb.analysis.corner_segmenter import MS_PER_FRAME
from sb.ui.corner_watch import CornerWatch, Improvement
from sb.ui.fuel import Fuel
from sb.ui.phrases import (
    BOX_NOW,
    BOX_REMINDER,
    LAST_LAP,
    fuel_phrase,
    lap_phrase,
    late_praise_phrase,
    pit_phrase,
    praise_phrase,
    spoken_seconds,
    tip_phrase,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from sb.laps import Lap
    from sb.race.state import RaceState
    from sb.ui.guide import RoadAhead

# There has to be time to think about a tip. What would come later than this is left out.
TIP_END_BEFORE_BRAKING_S = 4.5
LATEST_TIP_END_S = 1.5
# After that, the driver no longer knows what "good" was about
MAX_PRAISE_DELAY_MS = 5000
MAX_LATE_PRAISES = 2
# Still early enough to drive into the pit lane on most tracks
REMINDER_PROGRESS = 0.75


class Voice(Protocol):
    @property
    def is_speaking(self) -> bool: ...
    def speak(self, text: str) -> None: ...
    def stop(self) -> None: ...


@dataclass(frozen=True)
class FinishedLap:
    lap: Lap
    target: Lap | None  # when it was driven


class Engineer:
    def __init__(self, voice: Voice | None, is_on: bool = True) -> None:
        self._voice = voice
        self.is_on = is_on and voice is not None
        self._said = ""
        self.restart()

    def restart(self) -> None:
        """For a new session"""
        self._urgent: deque[str] = deque()
        self._news: deque[str] = deque()
        self._finished: FinishedLap | None = None
        self._has_new_lap = False
        self._announced: set[str] = set()  # corners in this lap
        self._watch = CornerWatch()
        self._improvement: Improvement | None = None  # waits for a good moment
        self._improved_at_ms = 0.0
        self._unpraised: list[str] = []
        self._tip_laps: Counter[str] = Counter()  # laps in a row with a tip, by corner
        self._must_box = False
        self._knows_fuel_is_short = False
        self._was_in_pit = False
        self._has_finished = False
        self.be_quiet()

    @property
    def is_available(self) -> bool:
        return self._voice is not None

    @property
    def said(self) -> str | None:
        """What is being said right now"""
        return self._said if self._voice is not None and self._voice.is_speaking else None

    def switch(self, is_on: bool) -> None:
        self.is_on = is_on and self.is_available
        self.be_quiet()
        if self.is_on:
            self._speak("Engineer on")

    def be_quiet(self) -> None:
        """What was still waiting would be old news later"""
        self._urgent.clear()
        self._news.clear()
        if self._voice is not None:
            self._voice.stop()

    def lap_finished(self, lap: Lap | None, target: Lap | None) -> None:
        """Without the lap if it does not count"""
        self._finished = None if lap is None else FinishedLap(lap, target)
        self._has_new_lap = True
        self._announced.clear()
        self._keep_praise_for_later()
        self._watch = CornerWatch()

    def use_tips(self, corners: Iterable[str]) -> None:
        """Of the lap just finished"""
        self._tip_laps = Counter({corner: self._tip_laps[corner] + 1 for corner in corners})

    def follow(self, state: RaceState, road: RoadAhead) -> None:
        """For every packet from the track"""
        if self._has_new_lap:
            self._has_new_lap = False
            self._start_lap(state)
        self._follow_pit(state)
        if self._must_box and not state.in_pit and state.lap_progress >= REMINDER_PROGRESS:
            self._must_box = False
            self._urgent.append(BOX_REMINDER)
        self._follow_corners(state, road)

        if not self.is_on:
            self._urgent.clear()
            self._news.clear()
            self._unpraised.clear()
        elif not self._voice.is_speaking and (text := self._next(state.in_pit, road)):
            self._speak(text)

    def _follow_corners(self, state: RaceState, road: RoadAhead) -> None:
        if state.in_pit or road.index is None or state.time_difference_ms is None:
            return
        elapsed_ms = road.index * MS_PER_FRAME + state.time_difference_ms
        if self._improvement is not None and elapsed_ms - self._improved_at_ms > MAX_PRAISE_DELAY_MS:
            self._keep_praise_for_later()
        improvement = self._watch.follow(road.tasks, road.index, elapsed_ms)
        if improvement is not None:
            self._keep_praise_for_later()
            self._improvement, self._improved_at_ms = improvement, elapsed_ms

    def _keep_praise_for_later(self) -> None:
        if self._improvement is not None:
            self._unpraised.append(self._improvement.corner)
            self._improvement = None

    def _speak(self, text: str) -> None:
        self._said = text
        self._voice.speak(text)

    def _start_lap(self, state: RaceState) -> None:
        self._news.clear()  # about the lap before
        praised, self._unpraised = self._unpraised[:MAX_LATE_PRAISES], []
        self._must_box = False
        if state.laps_left == 0:
            if not self._has_finished:
                self._has_finished = True
                self._urgent.append(_with_position("Finish", state))
            return
        if state.in_pit:
            return
        self._call_fuel(state)
        parts = [LAST_LAP] if state.laps_left == 1 else []
        if self._finished is not None:
            parts.append(lap_phrase(self._finished.lap, self._finished.target))
        if praised:
            parts.append(late_praise_phrase(praised))
        if parts:
            self._news.append(_with_position(". ".join(parts), state))

    def _call_fuel(self, state: RaceState) -> None:
        fuel = Fuel.of(state)
        text = fuel_phrase(fuel) if fuel is not None else None
        if text is None:
            return
        if fuel.needs_stop:
            self._must_box = text == BOX_NOW
            self._urgent.append(text)
        elif not self._knows_fuel_is_short:
            self._knows_fuel_is_short = True
            self._news.append(text)

    def _follow_pit(self, state: RaceState) -> None:
        if state.in_pit == self._was_in_pit:
            return
        self._was_in_pit = state.in_pit
        if self._has_finished or state.laps_left == 0:  # the game drives the car after the finish too
            return
        self._urgent.clear()
        self._news.clear()
        self._must_box = self._knows_fuel_is_short = False
        fuel = Fuel.of(state)
        if state.in_pit and fuel is not None and (text := pit_phrase(fuel)):
            self._urgent.append(text)
        elif not state.in_pit and state.laps_left is not None and state.position is not None:
            self._news.append(_with_position("Out of the pits", state))

    def _next(self, is_in_pit: bool, road: RoadAhead) -> str | None:
        if is_in_pit:
            return self._urgent.popleft() if self._urgent else None
        if road.is_braking:
            return None
        if self._urgent:
            return self._urgent.popleft()
        if (text := self._due_tip(road)) is not None:
            return text
        if (text := self._due_praise(road)) is not None:
            return text
        if self._news and road.calm_seconds > spoken_seconds(self._news[0]):
            return self._news.popleft()
        return None

    def _due_tip(self, road: RoadAhead) -> str | None:
        """A tip that is not said must not keep back the one after it"""
        for upcoming in road.tips:
            text = tip_phrase(upcoming.tip)
            if text is None or upcoming.tip.corner in self._announced:
                continue
            spare = upcoming.seconds_to_corner - spoken_seconds(text)
            if LATEST_TIP_END_S <= spare <= TIP_END_BEFORE_BRAKING_S:
                self._announced.add(upcoming.tip.corner)
                return text
        return None

    def _due_praise(self, road: RoadAhead) -> str | None:
        if self._improvement is None:
            return None
        text = praise_phrase(self._improvement, self._tip_laps[self._improvement.corner])
        if road.seconds_to_brake <= spoken_seconds(text):
            return None
        self._improvement = None
        return text


def _with_position(text: str, state: RaceState) -> str:
    if state.laps_left is None or state.position is None:
        return text
    return f"{text}. Position {state.position}"
