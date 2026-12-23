"""The sentences of the engineer. Short, because the driver is busy."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sb.ui.fuel import Fuel, Need, pit_advice

if TYPE_CHECKING:
    from sb.laps import Lap
    from sb.ui.corner_watch import Improvement
    from sb.ui.tips import Tip

BOX_NOW, BOX_REMINDER, LAST_LAP = "Box this lap", "Box, box", "Last lap"
FIRST_BOX_CALL_LAPS = 3
LONG_PROBLEM_LAPS = 3
SPOKEN_ADVICE = {
    "BRAKE LATER": "brake a little later",
    "CARRY SPEED": "carry more speed",
    "FASTER ENTRY": "faster on entry",
    "GAS EARLIER": "on the gas earlier",
}


def spoken_seconds(text: str) -> float:
    """Measured with the English voices of macOS at the speed of the engineer, rounded up"""
    return 0.6 + len(text) / 15


def tip_phrase(tip: Tip) -> str | None:
    """None if the reason for the loss is not known, because "push" helps nobody"""
    action, _, metres = tip.advice.partition(" +")
    advice = SPOKEN_ADVICE.get(action)
    if advice is None:
        return None
    if metres:
        advice = f"brake {metres.removesuffix(' m')} metres later"
    return f"Turn {tip.corner.removeprefix('T')}, {advice}"


def praise_phrase(improvement: Improvement, lap_count: int) -> str:
    """lap_count: how many laps in a row this corner had a tip"""
    gain = _tenths_phrase(improvement.gain_ms)
    if lap_count >= LONG_PROBLEM_LAPS:
        return f"Yes! Turn {improvement.corner[1:]} sorted, {gain} better"
    return f"Good, turn {improvement.corner[1:]}. {gain} better"


def late_praise_phrase(corners: list[str]) -> str:
    """For a moment after the corner"""
    return "Better in turn " + " and ".join(corner[1:] for corner in corners)


def lap_phrase(lap: Lap, target: Lap | None) -> str:
    time = _time_phrase(lap.time)
    if target is None:
        return time
    if lap.time < target.time:
        return f"New best, {time}"
    if lap.time - target.time < 50:
        return f"{time}, level with your best"
    return f"{time}, {_tenths_phrase(lap.time - target.time)} off"


def _tenths_phrase(milliseconds: float) -> str:
    tenths = round(milliseconds / 100)
    if tenths < 10:
        return f"{tenths} tenth{'' if tenths == 1 else 's'}"
    return f"{tenths / 10:.1f} seconds"


def _time_phrase(milliseconds: float) -> str:
    minutes, tenths = divmod(round(milliseconds / 100), 600)
    seconds = f"{tenths / 10:.1f}"
    if minutes == 0:
        return seconds
    return f"{minutes} oh {seconds}" if tenths < 100 else f"{minutes} {seconds}"


def fuel_phrase(fuel: Fuel) -> str | None:
    """At the start of a lap"""
    if not fuel.is_short:
        return None
    if not fuel.needs_stop:
        return f"Fuel is {-fuel.spare_laps:.1f} laps short. Save fuel"
    whole_laps = int(fuel.laps)
    if whole_laps > FIRST_BOX_CALL_LAPS:
        return None
    return BOX_NOW if whole_laps <= 1 else f"Box within {whole_laps} laps"


def pit_phrase(fuel: Fuel) -> str | None:
    advice = pit_advice(fuel)
    if advice.need is Need.UNKNOWN:
        return None
    if advice.need is Need.NOTHING:
        return "No fuel needed"
    return advice.text.replace("Fuel to finish: add", "Add").replace("%", " percent")
