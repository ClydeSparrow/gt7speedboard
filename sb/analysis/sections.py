"""What the driver has already shown in each part of the track, over all laps of the session.

A section is a corner with the straight after it, so that a slow exit counts where it began. The
first section is the way from the line to the first corner. For each section one lap is the model:
a good one that the driver can repeat, not the very best, which may be due to a slipstream."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from statistics import median
from typing import TYPE_CHECKING

from sb.analysis.lap_comparator import (
    ON_PACE_THRESHOLD_MS,
    AnchoredComparer,
    CornerDelta,
    LapComparison,
    classify,
)

if TYPE_CHECKING:
    from sb.laps import Lap

MIN_LAPS = 5
MANY_LAPS = 10
SECOND_BEST, THIRD_BEST = 1, 2


def is_same_drive(first: Lap, second: Lap) -> bool:
    """Whether both are the same driven lap. The one that was read from a file is another object."""
    if first is second:
        return True
    a, b = first.points[0], second.points[0]
    return (first.time == second.time and len(first.points) == len(second.points)
            and (a.position_x, a.position_z) == (b.position_x, b.position_z))


def laps_to_study(laps: Sequence[Lap], anchor: Lap) -> list[Lap]:
    """With the anchor, and without copies of it, so that no lap counts twice"""
    return [*(lap for lap in laps if not is_same_drive(lap, anchor)), anchor]


@dataclass(frozen=True)
class CornerHabit:
    corner_id: int
    typical_loss_ms: float
    lap_count: int
    costly_lap_count: int
    cause: str  # most frequent classification of the costly laps


class SectionStudy:
    """All laps are measured at the corners of the anchor lap, so corners have its numbers"""

    def __init__(self, laps: Sequence[Lap], anchor: Lap, comparer: AnchoredComparer) -> None:
        self.anchor = anchor
        self._comparer = comparer
        self._times = {lap: comparer.section_times(lap, anchor) for lap in laps}
        section_count = len(comparer.section_times(anchor, anchor))
        self.models = [self._model_of(section) for section in range(section_count)]

    @property
    def possible_time_ms(self) -> float:
        """The anchor lap, with the sections where it was slower than the model driven like the model"""
        return self.anchor.time - sum(
            max(self._loss(self.anchor, section) or 0.0, 0.0) for section in range(len(self.models)))

    def compare(self, lap: Lap) -> LapComparison:
        """Each corner against its own model. The time also covers the straight after the corner."""
        comparison = self._comparer.compare(lap, self.anchor, self.anchor)
        deltas = (self._delta(lap, corner.corner_id) for corner in comparison.corners)
        return LapComparison(comparison.corner_count, comparison.corners, [d for d in deltas if d is not None])

    def habits(self) -> list[CornerHabit]:
        """In the order of the corners, without those that too few laps drove properly"""
        return [self._habit(section) for section in range(1, len(self.models)) if self.models[section] is not None]

    def _model_of(self, section: int) -> Lap | None:
        laps = sorted((lap for lap, times in self._times.items() if times and times[section] is not None),
                      key=lambda lap: self._times[lap][section])
        if len(laps) < MIN_LAPS:
            return None
        return laps[SECOND_BEST if len(laps) < MANY_LAPS else THIRD_BEST]

    def _loss(self, lap: Lap, section: int) -> float | None:
        model, times = self.models[section], self._times.get(lap)
        if model is None or not times or times[section] is None:
            return None
        return times[section] - self._times[model][section]

    def _delta(self, lap: Lap, corner_id: int) -> CornerDelta | None:
        loss = self._loss(lap, corner_id)
        if loss is None:
            return None
        deltas = self._comparer.compare(lap, self.models[corner_id], self.anchor).deltas
        delta = next((delta for delta in deltas if delta.corner_id == corner_id), None)
        if delta is None:
            return None
        changed = replace(delta, time_delta_ms=loss)
        return replace(changed, classification=classify(changed))

    def _habit(self, corner_id: int) -> CornerHabit:
        losses = {lap: loss for lap in self._times if (loss := self._loss(lap, corner_id)) is not None}
        costly = [lap for lap, loss in losses.items() if loss > ON_PACE_THRESHOLD_MS]
        causes = Counter(delta.classification for lap in costly if (delta := self._delta(lap, corner_id)))
        return CornerHabit(
            corner_id=corner_id,
            typical_loss_ms=median(losses.values()),
            lap_count=len(losses),
            costly_lap_count=len(costly),
            cause=causes.most_common(1)[0][0] if causes else "",
        )
