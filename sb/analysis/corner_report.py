"""What the Corner Analysis page says about a lap, independent of how it is drawn."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from sb.analysis.coaching_generator import build_advice_text
from sb.analysis.corner_segmenter import CornerSegment
from sb.analysis.lap_comparator import (
    BRAKE_POINT_THRESHOLD_M,
    ON_PACE_THRESHOLD_MS,
    CornerDelta,
    LapComparison,
)

COLUMNS = ("T#", "Entry", "Apex", "Exit", "Time", "\u0394 Time", "\u0394 Brake", "Tip")
NO_VALUE = "\u2014"
OFF_TRACK_TEXT = "OFF TRACK / WIDE"
HIGHLIGHTED_LOSSES = 3
MAX_LISTED_CORNERS = 4


class Tone(Enum):
    PLAIN = auto()
    NEUTRAL = auto()
    GAIN = auto()
    LOSS = auto()


@dataclass(frozen=True)
class Cell:
    text: str
    tone: Tone = Tone.PLAIN


@dataclass(frozen=True)
class CornerRow:
    cells: list[Cell]
    highlighted: bool = False


def build_rows(comparison: LapComparison) -> list[CornerRow]:
    corners = {c.corner_id: c for c in comparison.corners}
    deltas = {d.corner_id: d for d in comparison.deltas}
    highlighted = {d.corner_id for d in biggest_losses(comparison.deltas)}
    return [
        CornerRow(_corner_cells(corner_id, corners.get(corner_id), deltas.get(corner_id)),
                  corner_id in highlighted)
        for corner_id in range(1, comparison.corner_count + 1)
    ]


def biggest_losses(deltas: list[CornerDelta]) -> list[CornerDelta]:
    losses = [d for d in deltas if d.time_delta_ms > ON_PACE_THRESHOLD_MS]
    return sorted(losses, key=lambda d: d.time_delta_ms, reverse=True)[:HIGHLIGHTED_LOSSES]


def biggest_loss_message(deltas: list[CornerDelta]) -> str | None:
    losses = biggest_losses(deltas)
    if not losses:
        return None
    corner, advice = f"T{losses[0].corner_id}", build_advice_text(losses[0])
    return advice if corner in advice.split() else f"{corner}: {advice}"


def lap_split_text(lap_delta_ms: float, comparison: LapComparison) -> str:
    """Where the lap difference comes from. Corners without a time are part of the remainder."""
    corners_ms = sum(d.time_delta_ms for d in comparison.deltas)
    remainder = " + ".join(["Straights", *_untimed_corners(comparison)])
    return (f"Corners: {format_seconds_delta(corners_ms)}  |  "
            f"{remainder}: {format_seconds_delta(lap_delta_ms - corners_ms)}")


def format_seconds_delta(delta_ms: float) -> str:
    return f"{delta_ms / 1000:+.3f}s"


def _untimed_corners(comparison: LapComparison) -> list[str]:
    timed = {d.corner_id for d in comparison.deltas}
    untimed = [f"T{i}" for i in range(1, comparison.corner_count + 1) if i not in timed]
    if len(untimed) > MAX_LISTED_CORNERS:
        return [f"{len(untimed)} untimed corners"]
    return [", ".join(untimed)] if untimed else []


def _corner_cells(corner_id: int, corner: CornerSegment | None, delta: CornerDelta | None) -> list[Cell]:
    name = Cell(f"T{corner_id}")
    if corner is None:
        return [name, *[Cell(NO_VALUE)] * (len(COLUMNS) - 2), Cell(OFF_TRACK_TEXT)]

    time = Cell(f"{corner.time_ms / 1000:.3f}s")
    speeds = (corner.entry_speed, corner.apex_speed, corner.exit_speed)
    if delta is None:
        return [name, *[Cell(f"{speed:.0f}") for speed in speeds], time, *[Cell(NO_VALUE)] * 3]

    speed_deltas = (delta.entry_speed_delta, delta.apex_speed_delta, delta.exit_speed_delta)
    return [
        name,
        *[Cell(f"{speed:.0f} ({round(change):+d})") for speed, change in zip(speeds, speed_deltas)],
        time,
        Cell(format_seconds_delta(delta.time_delta_ms), _time_tone(delta)),
        _brake_cell(delta.brake_point_delta_m),
        _tip_cell(delta),
    ]


def _time_tone(delta: CornerDelta) -> Tone:
    if abs(delta.time_delta_ms) <= ON_PACE_THRESHOLD_MS:
        return Tone.NEUTRAL
    return Tone.LOSS if delta.time_delta_ms > 0 else Tone.GAIN


def _brake_cell(brake_delta_m: float | None) -> Cell:
    if brake_delta_m is None:
        return Cell(NO_VALUE)
    text = f"{brake_delta_m:+.1f}m"
    if abs(brake_delta_m) <= BRAKE_POINT_THRESHOLD_M:
        return Cell(text, Tone.NEUTRAL)
    return Cell(text, Tone.GAIN if brake_delta_m > 0 else Tone.LOSS)


def _tip_cell(delta: CornerDelta) -> Cell:
    tone = _time_tone(delta)
    if tone is Tone.NEUTRAL:
        return Cell("ON PACE", tone)
    return Cell(build_advice_text(delta) if tone is Tone.LOSS else delta.classification, tone)
