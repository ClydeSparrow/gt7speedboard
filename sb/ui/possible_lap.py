"""The lap the driver could already do, and the corners that cost time again and again."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from sb.analysis.coaching_generator import CLASSIFICATION_TEXT
from sb.analysis.lap_comparator import ON_PACE_THRESHOLD_MS, AnchoredComparer
from sb.analysis.sections import MIN_LAPS, CornerHabit, SectionStudy, is_same_drive, laps_to_study
from sb.helpers import msToTime
from sb.laps import Lap
from sb.ui.report import (
    Advice,
    CornerLine,
    CornersView,
    LapEntry,
    LapSelection,
    count_text,
    format_difference,
    map_line,
    map_marks,
)

LISTED_HABITS = 3
NO_CAUSE = "LOST TIME"


@dataclass(frozen=True)
class PossibleLapView:
    corners: CornersView
    model_laps: list[str] = field(default_factory=list)  # one per corner


def build_possible_lap_view(
    selection: LapSelection, comparer: AnchoredComparer, saved_laps: Sequence[Lap] = ()
) -> PossibleLapView:
    anchor = selection.anchor_lap()
    laps = [*saved_laps, *(entry.lap for entry in selection.entries if entry.is_usable)]
    if anchor is not None:
        laps = laps_to_study(laps, anchor)
    if anchor is None or len(laps) < MIN_LAPS:
        return PossibleLapView(_too_early(len(laps)))

    study = SectionStudy(laps, anchor, comparer)
    habits = study.habits()
    costly = sorted((h for h in habits if h.typical_loss_ms > ON_PACE_THRESHOLD_MS),
                    key=lambda habit: habit.typical_loss_ms, reverse=True)[:LISTED_HABITS]
    corner_ids = [habit.corner_id for habit in costly]
    return PossibleLapView(
        CornersView(
            title=f"Possible lap   {msToTime(study.possible_time_ms)}",
            subtitle=_subtitle(anchor.time - study.possible_time_ms, len(laps)),
            corners=_corner_lines(study, habits, corner_ids),
            split="Each corner with the straight after it, against a good lap of yours",
            map_line=map_line(anchor),
            marks=map_marks(anchor, comparer.compare(anchor, anchor, anchor), corner_ids),
            advice=[_advice(habit) for habit in costly],
            has_reference=True,
        ),
        [_lap_name(model, selection.entries) for model in study.models[1:]],
    )


def _too_early(lap_count: int) -> CornersView:
    missing = MIN_LAPS - lap_count
    return CornersView(
        title="Possible lap", subtitle=f"Drive {count_text(missing, 'more valid lap')} to see this page",
        corners=[], split="", map_line=[], marks=[], advice=[], has_reference=False)


def _subtitle(gain_ms: float, lap_count: int) -> str:
    if gain_ms <= 0:
        return f"Your best lap is already as good as your {lap_count} laps together"
    return f"{gain_ms / 1000:.3f} s faster than your best, with what you showed in {lap_count} laps"


def _corner_lines(study: SectionStudy, habits: list[CornerHabit], highlighted: list[int]) -> list[CornerLine]:
    losses = {habit.corner_id: habit.typical_loss_ms for habit in habits}
    return [
        CornerLine(i, format_difference(losses[i]), losses[i], i in highlighted)
        if i in losses else CornerLine(i, "too few laps")
        for i in range(1, len(study.models))
    ]


def _advice(habit: CornerHabit) -> Advice:
    has_cause = habit.cause in CLASSIFICATION_TEXT and habit.cause != NO_CAUSE
    text = CLASSIFICATION_TEXT[habit.cause].capitalize() if has_cause else "Different causes"
    return Advice(habit.corner_id, text, format_difference(habit.typical_loss_ms),
                  f"on {habit.costly_lap_count} of {habit.lap_count} laps")


def _lap_name(model: Lap | None, entries: list[LapEntry]) -> str:
    if model is None:
        return "-"
    number = next((entry.number for entry in entries if is_same_drive(entry.lap, model)), None)
    return "saved lap" if number is None else f"lap {number}"
