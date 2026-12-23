"""Decides what the race engineer says and when. Says one thing at a time, and nothing under braking."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from sb.ui.fuel import Fuel
from sb.ui.phrases import (
    BOX_NOW,
    BOX_REMINDER,
    LAST_LAP,
    fuel_phrase,
    lap_phrase,
    pit_phrase,
    spoken_seconds,
    tip_phrase,
)

if TYPE_CHECKING:
    from sb.laps import Lap
    from sb.race.state import RaceState
    from sb.ui.guide import RoadAhead

# A tip ends about when the countdown to the braking point begins, and never later than the second one
TIP_END_BEFORE_BRAKING_S = 3.0
LATEST_TIP_END_S = 0.5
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

    def follow(self, state: RaceState, road: RoadAhead) -> None:
        """For every packet from the track"""
        if self._has_new_lap:
            self._has_new_lap = False
            self._start_lap(state)
        self._follow_pit(state)
        if self._must_box and not state.in_pit and state.lap_progress >= REMINDER_PROGRESS:
            self._must_box = False
            self._urgent.append(BOX_REMINDER)

        if not self.is_on:
            self._urgent.clear()
            self._news.clear()
        elif not self._voice.is_speaking and (text := self._next(state.in_pit, road)):
            self._speak(text)

    def _speak(self, text: str) -> None:
        self._said = text
        self._voice.speak(text)

    def _start_lap(self, state: RaceState) -> None:
        self._news.clear()  # about the lap before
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
        if self._news and road.calm_seconds > spoken_seconds(self._news[0]):
            return self._news.popleft()
        return None

    def _due_tip(self, road: RoadAhead) -> str | None:
        if road.tip is None or road.tip.corner in self._announced:
            return None
        text = tip_phrase(road.tip)
        if text is None:
            return None
        spare = road.seconds_to_corner - spoken_seconds(text)
        if not LATEST_TIP_END_S <= spare <= TIP_END_BEFORE_BRAKING_S:
            return None
        self._announced.add(road.tip.corner)
        return text


def _with_position(text: str, state: RaceState) -> str:
    if state.laps_left is None or state.position is None:
        return text
    return f"{text}. Position {state.position}"
