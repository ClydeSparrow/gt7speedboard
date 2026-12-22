class RaceConfig:
    """Constants the race logic needs, with their defaults. Configuration inherits them."""

    psFPS = 59.94

    circuitExperience = False
    circuitExperienceEndPointPurgeDistance = 15
    circuitExperienceShortLapSecondsThreshold = 10
    circuitExperienceNoThrottleTimeout = 10
    circuitExperienceJumpDistance = 10

    validLapEndpointDistance = 20

    fuelStatisticsLaps = 5
    fuelLastLapFactor = 0.667

    closestPointValidDistance = 15
    closestPointGetAwayDistance = 20
    closestPointCancelSearchDistance = 500
