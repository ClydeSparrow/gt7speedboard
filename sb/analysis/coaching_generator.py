from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sb.analysis.corner_segmenter import CornerSegment
from sb.analysis.lap_comparator import CornerDelta

if TYPE_CHECKING:
    from sb.gt7telepoint import Point

BRAKE_DELTA_SIGNIFICANT_M = 5.0

CLASSIFICATION_TEXT = {
    "BRAKED EARLY": "BRAKE LATER",
    "SLOW APEX": "CARRY SPEED",
    "SLOW ENTRY": "FASTER ENTRY",
    "SLOW EXIT": "GAS EARLIER",
    "LOST TIME": "PUSH T{corner_id}",
}


@dataclass
class CoachingMessage:
    position: tuple[float, float, float]
    text: str
    time_delta_ms: float
    corner_id: int


def _build_message_text(delta: CornerDelta) -> str:
    template = CLASSIFICATION_TEXT.get(delta.classification, f"PUSH T{delta.corner_id}")
    text = template.format(corner_id=delta.corner_id)

    brake_delta = delta.brake_point_delta_m
    if (delta.classification == "BRAKED EARLY" and brake_delta is not None
            and abs(brake_delta) >= BRAKE_DELTA_SIGNIFICANT_M):
        text += f" +{abs(brake_delta):.0f}m"

    return text


def generate_coaching_messages(
    deltas: list[CornerDelta],
    corners: list[CornerSegment],
    lap_points: list[Point],
    advance_frames: int = 300,
    max_messages: int = 5,
    min_time_loss_ms: float = 50.0,
) -> list[CoachingMessage]:
    if not deltas:
        return []

    corners_by_id = {c.corner_id: c for c in corners}

    losing_time = [d for d in deltas if d.time_delta_ms > min_time_loss_ms]
    losing_time.sort(key=lambda d: d.time_delta_ms, reverse=True)
    top_deltas = losing_time[:max_messages]

    messages: list[tuple[int, CoachingMessage]] = []

    for delta in top_deltas:
        corner = corners_by_id.get(delta.corner_id)
        if corner is None:
            continue

        placement_index = max(0, corner.entry_index - advance_frames)

        if placement_index >= len(lap_points):
            continue

        point = lap_points[placement_index]
        position = (point.position_x, point.position_y, point.position_z)
        text = _build_message_text(delta)

        messages.append((
            placement_index,
            CoachingMessage(
                position=position,
                text=text,
                time_delta_ms=delta.time_delta_ms,
                corner_id=delta.corner_id,
            ),
        ))

    messages.sort(key=lambda pair: pair[0])
    return [msg for _, msg in messages]
