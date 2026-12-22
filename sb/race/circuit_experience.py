from sb.helpers import indexToTime, logPrint
from sb.laps import Lap
from sb.race.config import RaceConfig


def attempt_time_ms(lap: Lap, config: RaceConfig) -> float:
    return 1000 * (len(lap.points) / config.psFPS + 1 / (2 * config.psFPS))


def trim_roll_out(lap: Lap, config: RaceConfig) -> Lap:
    """Removes the end without throttle, which is driven after the finish line"""
    if len(lap.points) == 0 or lap.points[-1].throttle > 0:
        return lap
    if len(lap.points) < config.circuitExperienceShortLapSecondsThreshold * config.psFPS:
        return lap

    rolled_out = 0
    for point in reversed(lap.points[1:]):
        if point.throttle != 0:
            break
        rolled_out += 1

    logPrint("Remove", rolled_out, "of", len(lap.points))
    return Lap(lap.time, lap.points[:-rolled_out], lap.valid, preceeding=lap.preceeding)


def drop_unfinished_attempts(laps: list[Lap], config: RaceConfig) -> list[Lap]:
    """Keeps the laps that end where the longest one ends"""
    longest = max(laps, key=lambda lap: lap.length(), default=None)
    if longest is None or longest.length() == 0:
        return laps

    finished = []
    for lap in laps:
        distance = longest.points[-1].distance(lap.points[-1])
        if distance > config.circuitExperienceEndPointPurgeDistance:
            logPrint("PURGE lap", indexToTime(len(lap.points)), distance)
        else:
            finished.append(lap)
    return finished
