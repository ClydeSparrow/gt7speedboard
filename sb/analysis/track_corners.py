"""The corners of a track, found from its track file, so that a corner has the same number in every
session, whoever drives and in whichever car.

A track file has a point wherever the direction changed by about 10 degrees, and at least every 50 m.
Together with the driving direction at each point that is enough to rebuild the line between them."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from typing import TYPE_CHECKING

from sb.laps import loadLap
from sb.track_files import find_track_file

if TYPE_CHECKING:
    from sb.gt7telepoint import Point

REVERSED_SUFFIX = " - reversed"

STEP_M = 2.0
SMOOTHING_STEPS = 2  # on each side
# Chosen so that well-known tracks get about as many corners as they officially have
TURNING_DEG_PER_M = 0.15  # a radius of 380 m
TIGHTEST_DEG_PER_M = 0.25  # somewhere in the corner; a radius of 230 m
MIN_CHANGE_DEG = 15.0
LONG_BEND_DEG = 40.0  # a corner even if it is nowhere tight, like the banking of an oval
MAX_GAP_M = 12.0


@dataclass(frozen=True)
class TrackCorner:
    corner_id: int
    start: tuple[float, float]  # x and z where the turning begins
    end: tuple[float, float]
    start_ratio: float  # part of the lap driven until there
    end_ratio: float


@dataclass(frozen=True)
class LinePoint:
    x: float
    z: float
    heading: float  # radians


@dataclass(frozen=True)
class _Step:
    position: tuple[float, float]
    distance: float  # from the finish line to the end of the step
    turn_deg: float
    length: float


def corners_of_track(name: str | None) -> tuple[TrackCorner, ...]:
    """Empty if the track is not recognised, or not yet exactly"""
    return _load_corners(name) if name else ()


@lru_cache(maxsize=16)
def _load_corners(name: str) -> tuple[TrackCorner, ...]:
    path = find_track_file(name.removesuffix(REVERSED_SUFFIX))
    if path is None:
        return ()
    line = [_line_point(point) for point in loadLap(str(path)).points]
    if name.endswith(REVERSED_SUFFIX):
        line = [LinePoint(point.x, point.z, point.heading + math.pi) for point in reversed(line)]
    return find_corners(line)


def _line_point(point: Point) -> LinePoint:
    return LinePoint(point.position_x, point.position_z, math.atan2(point.velocity_x, point.velocity_z))


def find_corners(line: Sequence[LinePoint]) -> tuple[TrackCorner, ...]:
    """The line starts at the finish line"""
    steps = _steps(line)
    if not steps:
        return ()
    rates = _smooth([step.turn_deg / step.length for step in steps])
    length = steps[-1].distance
    corners = [(first, last) for first, last in _turning_zones(rates, steps) if _is_corner(rates[first:last + 1])]
    return tuple(
        TrackCorner(number, steps[first].position, steps[last].position,
                    steps[first].distance / length, steps[last].distance / length)
        for number, (first, last) in enumerate(corners, start=1)
    )


def _steps(line: Sequence[LinePoint]) -> list[_Step]:
    steps: list[_Step] = []
    distance = 0.0
    for start, end in pairwise(line):
        chord = math.hypot(end.x - start.x, end.z - start.z)
        if chord == 0:
            continue
        count = max(1, round(chord / STEP_M))
        curve = [_on_curve(start, end, chord, i / count) for i in range(count + 1)]
        for before, after in pairwise(curve):
            distance += chord / count
            turn = math.degrees(_wrap(after.heading - before.heading))
            steps.append(_Step((after.x, after.z), distance, turn, chord / count))
    return steps


def _on_curve(start: LinePoint, end: LinePoint, chord: float, t: float) -> LinePoint:
    """On the cubic curve that leaves and arrives in the driven directions"""
    x, x_slope = _hermite((start.x, end.x), (math.sin(start.heading) * chord, math.sin(end.heading) * chord), t)
    z, z_slope = _hermite((start.z, end.z), (math.cos(start.heading) * chord, math.cos(end.heading) * chord), t)
    return LinePoint(x, z, math.atan2(x_slope, z_slope))


def _hermite(ends: tuple[float, float], slopes: tuple[float, float], t: float) -> tuple[float, float]:
    """Value and slope"""
    change = ends[1] - ends[0]
    leaving, arriving = slopes
    value = (ends[0] + (3 * t**2 - 2 * t**3) * change
             + (t**3 - 2 * t**2 + t) * leaving + (t**3 - t**2) * arriving)
    slope = (6 * t - 6 * t**2) * change + (3 * t**2 - 4 * t + 1) * leaving + (3 * t**2 - 2 * t) * arriving
    return value, slope


def _wrap(angle: float) -> float:
    return (angle + math.pi) % (2 * math.pi) - math.pi


def _smooth(values: list[float]) -> list[float]:
    windows = (values[max(i - SMOOTHING_STEPS, 0):i + SMOOTHING_STEPS + 1] for i in range(len(values)))
    return [sum(window) / len(window) for window in windows]


def _turning_zones(rates: list[float], steps: list[_Step]) -> list[tuple[int, int]]:
    """Stretches that turn the same way, with at most a short straight in between"""
    zones: list[tuple[int, int]] = []
    for i, rate in enumerate(rates):
        if abs(rate) < TURNING_DEG_PER_M:
            continue
        if zones and rates[zones[-1][1]] * rate > 0:
            first, last = zones[-1]
            if steps[i].distance - steps[last].distance <= MAX_GAP_M:
                zones[-1] = (first, i)
                continue
        zones.append((i, i))
    return zones


def _is_corner(rates: list[float]) -> bool:
    change = abs(sum(rates)) * STEP_M
    is_tight = max(map(abs, rates)) >= TIGHTEST_DEG_PER_M
    return change >= LONG_BEND_DEG or (change >= MIN_CHANGE_DEG and is_tight)
