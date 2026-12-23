"""Which corners cost the most, and how much of the lap difference came from the corners."""

from __future__ import annotations

from sb.analysis.lap_comparator import ON_PACE_THRESHOLD_MS, CornerDelta, LapComparison

OFF_TRACK_TEXT = "OFF TRACK / WIDE"
HIGHLIGHTED_LOSSES = 3
MAX_LISTED_CORNERS = 4


def biggest_losses(deltas: list[CornerDelta]) -> list[CornerDelta]:
    losses = [d for d in deltas if d.time_delta_ms > ON_PACE_THRESHOLD_MS]
    return sorted(losses, key=lambda d: d.time_delta_ms, reverse=True)[:HIGHLIGHTED_LOSSES]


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
