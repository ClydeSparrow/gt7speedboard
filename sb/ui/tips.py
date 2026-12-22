"""Driving tips for the next lap, from the lap just finished."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sb.analysis.coaching_generator import CoachingMessage, generate_coaching_messages
from sb.race.config import RaceConfig

if TYPE_CHECKING:
    from sb.analysis.lap_comparator import CornerDelta, LapComparison
    from sb.gt7telepoint import Point

TIP_ADVANCE_SECONDS = 5
# The full difference can be far more than is safe to try at once
MAX_BRAKE_SUGGESTION_M = 10


@dataclass(frozen=True)
class Tip:
    corner: str
    advice: str
    start: Point  # where to show it first
    entry: Point
    apex: Point


def make_tips(comparison: LapComparison, points: list[Point]) -> list[Tip]:
    """Expects the points of the compared lap"""
    advance = int(RaceConfig.psFPS * TIP_ADVANCE_SECONDS)
    messages = generate_coaching_messages(comparison.deltas, comparison.corners, points, advance_frames=advance)
    corners = {corner.corner_id: corner for corner in comparison.corners}
    deltas = {delta.corner_id: delta for delta in comparison.deltas}

    tips = []
    for message in messages:
        corner = corners[message.corner_id]
        tips.append(Tip(
            corner=f"T{message.corner_id}",
            advice=_advice(message, deltas[message.corner_id]),
            start=points[max(corner.entry_index - advance, 0)],
            entry=points[corner.entry_index],
            apex=points[corner.apex_index],
        ))
    return tips


def _advice(message: CoachingMessage, delta: CornerDelta) -> str:
    advice, _, has_distance = message.text.removesuffix(f"T{message.corner_id}").strip().partition(" +")
    if not has_distance:
        return advice
    return f"{advice} +{min(abs(delta.brake_point_delta_m), MAX_BRAKE_SUGGESTION_M):.0f} m"
