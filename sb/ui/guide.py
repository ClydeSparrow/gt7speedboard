"""What the driver has to know at each point of the target lap: braking points, throttle points and tips."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sb.race.config import RaceConfig
from sb.ui.corner_watch import PlacedTask

if TYPE_CHECKING:
    from sb.ui.corner_watch import CornerTask
    from sb.gt7telepoint import Point
    from sb.laps import Lap
    from sb.ui.tips import Tip

COUNTDOWN_SECONDS = 3
COUNTDOWN_FRAMES = math.ceil(COUNTDOWN_SECONDS * RaceConfig.psFPS)
# Pedal positions in percent
BRAKE_PRESSED = 0.1
FULL_THROTTLE = 98
# A shorter release of the brake is still the same braking, see the lap comparator
BRAKE_RELEASE_FRAMES = 12
# Changing gear lifts the throttle for about 5 frames, and that is not a throttle point
THROTTLE_LIFT_FRAMES = 18
THROTTLE_HELD_FRAMES = 30
THROTTLE_CUE_FRAMES = 60
# Braking that ends earlier before a corner was for the corner before it
MAX_ROLLING_FRAMES = 60
SEARCH_STEP = 10


@dataclass(frozen=True)
class Cue:
    seconds_to_brake: float | None = None  # within the countdown only
    is_braking: bool = False
    is_throttle_point: bool = False
    tip: Tip | None = None

    @property
    def needs_attention(self) -> bool:
        return self.is_braking or self.seconds_to_brake is not None or self.tip is not None


@dataclass(frozen=True)
class UpcomingTip:
    tip: Tip
    seconds_to_corner: float  # until braking for it


@dataclass(frozen=True)
class RoadAhead:
    """What the engineer needs to find a good moment. Unknown means that nothing is in the way."""

    is_braking: bool = False
    calm_seconds: float = math.inf
    seconds_to_brake: float = math.inf
    tips: tuple[UpcomingTip, ...] = ()
    index: int | None = None  # on the target lap
    tasks: tuple[PlacedTask, ...] = ()


@dataclass(frozen=True)
class Stretch:
    """Points of a lap, without the last one"""

    first: int
    end: int

    def __contains__(self, index: int) -> bool:
        return self.first <= index < self.end


class TargetGuide:
    """Works everything out once per target lap, so that a look at one point costs next to nothing"""

    def __init__(self, lap: Lap, tips: Sequence[Tip] = ()) -> None:
        self.lap = lap
        self.tips = tips
        braking = _stretches([p.brake > BRAKE_PRESSED for p in lap.points], BRAKE_RELEASE_FRAMES)
        self._shown_tips = sorted(
            ((_tip_stretch(lap, tip, braking), tip) for tip in tips), key=lambda shown: shown[0].end)

        self._tasks = tuple(_placed(lap, tip.task) for tip in tips if tip.task is not None)

        size = len(lap.points)
        self._frames_to_brake = _frames_to_next(braking, size)
        self._is_throttle_point = _throttle_points(lap.points)
        self._calm_frames = self._count_calm_frames()

    def cue_at(self, index: int) -> Cue:
        frames = self._frames_to_brake[index]
        is_counting = 0 < frames <= COUNTDOWN_FRAMES
        return Cue(
            seconds_to_brake=frames / RaceConfig.psFPS if is_counting else None,
            is_braking=frames == 0,
            is_throttle_point=self._is_throttle_point[index],
            tip=self._tip_at(index),
        )

    def calm_frames_from(self, index: int) -> float:
        """How long nothing needs attention. 0 when something does already."""
        return self._calm_frames[index]

    def road_from(self, index: int) -> RoadAhead:
        return RoadAhead(
            is_braking=self._frames_to_brake[index] == 0,
            calm_seconds=self._calm_frames[index] / RaceConfig.psFPS,
            seconds_to_brake=self._frames_to_brake[index] / RaceConfig.psFPS,
            tips=tuple(UpcomingTip(tip, (stretch.end - index) / RaceConfig.psFPS)
                       for stretch, tip in self._shown_tips if stretch.end > index),
            index=index,
            tasks=self._tasks,
        )

    def _tip_at(self, index: int) -> Tip | None:
        return next((tip for stretch, tip in self._shown_tips if index in stretch), None)

    def _count_calm_frames(self) -> list[float]:
        size = len(self._frames_to_brake)
        # The next lap has the same braking points, and its tips are not known yet
        calm = max(self._frames_to_brake[0] - COUNTDOWN_FRAMES, 0) if size else 0
        result = [0.0] * size
        for index in reversed(range(size)):
            is_busy = self._frames_to_brake[index] <= COUNTDOWN_FRAMES or self._tip_at(index) is not None
            calm = 0 if is_busy else calm + 1
            result[index] = calm
        return result


def _stretches(flags: list[bool], max_gap: int = 0) -> list[Stretch]:
    found: list[Stretch] = []
    for index, flag in enumerate(flags):
        if not flag:
            continue
        if found and index - found[-1].end < max_gap + 1:
            found[-1] = Stretch(found[-1].first, index + 1)
        else:
            found.append(Stretch(index, index + 1))
    return found


def _frames_to_next(stretches: list[Stretch], size: int) -> list[float]:
    """Continues over the finish line, so that the first corner is announced too"""
    inside = {index for stretch in stretches for index in range(stretch.first, stretch.end)}
    frames = stretches[0].first if stretches else math.inf
    result = [math.inf] * size
    for index in reversed(range(size)):
        frames = 0 if index in inside else frames + 1
        result[index] = frames
    return result


def _throttle_points(points: list[Point]) -> list[bool]:
    result = [False] * len(points)
    full = _stretches([p.throttle > FULL_THROTTLE for p in points])
    previous_end = 0
    for stretch in full:
        was_lifted = stretch.first - previous_end >= THROTTLE_LIFT_FRAMES
        if stretch.end - stretch.first < THROTTLE_HELD_FRAMES:
            continue
        previous_end = stretch.end
        if was_lifted:
            for index in range(stretch.first, min(stretch.first + THROTTLE_CUE_FRAMES, stretch.end)):
                result[index] = True
    return result


def _closest_index(lap: Lap, point: Point) -> int:
    """Looks at a few points first, because looking at all of them for every tip stops the screen for 0.1 s"""
    def distance(index: int) -> float:
        return point.distance(lap.points[index])

    near = min(range(0, len(lap.points), SEARCH_STEP), key=distance)
    return min(range(max(near - SEARCH_STEP, 0), min(near + SEARCH_STEP + 1, len(lap.points))), key=distance)


def _placed(lap: Lap, task: CornerTask) -> PlacedTask:
    first, end = (_closest_index(lap, point) for point in (task.start, task.end))
    return PlacedTask(task, first, end)


def _tip_stretch(lap: Lap, tip: Tip, braking: list[Stretch]) -> Stretch:
    """Until the braking for that corner begins, or its entry if the target lap does not brake there"""
    first, entry, apex = (_closest_index(lap, p) for p in (tip.start, tip.entry, tip.apex))
    starts = [stretch.first for stretch in braking
              if first < stretch.first <= apex and stretch.end > entry - MAX_ROLLING_FRAMES]
    return Stretch(first, starts[-1] if starts else entry)
