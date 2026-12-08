"""Ride-through envelopes and rule constants, as data.

ERCOT values are transcribed from the published rule: ERCOT Nodal Operating
Guide Section 2, file 02-080126.docx, effective 1 August 2026, Sections
2.6.4 and 2.15. The definition thresholds come from Nodal Protocols Section
2.1 as amended by NPRR1308. Both were approved by the PUCT on 9 July 2026 in
Project No. 54445.

Energinet values are transcribed from Energinet Technical Regulation 3.4.3,
Revision 1, effective 1 November 2024.

Nothing in this file is inferred. Every number appears in one of those
documents. `validate/check_tables.py` and `validate/check_scalars.py` assert
the ERCOT tables and each constant from Sections 2.15 and 2.6.4 against the
rule text in `validate/`. The definition thresholds and the Energinet values
are not covered by those scripts.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

CONTINUOUS = float("inf")
NOT_REQUIRED = None

# Seconds. A time this close to a corner of a voltage against time curve
# counts as on that corner. A nanosecond is far below any recorder's sample
# spacing and far above the rounding error in adding two sample times.
PROFILE_TIME_TOLERANCE = 1e-9


@dataclass(frozen=True)
class Band:
    """One row of a grid code ride-through table.

    The band covers values in [low, high). `inclusive_high` makes the top
    edge closed instead, matching how the source table is written.

    minimum_time is the minimum ride-through time in seconds,
    CONTINUOUS for the continuous operating range,
    or NOT_REQUIRED where the code says "may ride through or trip".
    """

    low: float
    high: float
    minimum_time: float | None
    inclusive_low: bool = True
    inclusive_high: bool = False
    note: str = ""

    def contains(self, value: float) -> bool:
        above = value >= self.low if self.inclusive_low else value > self.low
        below = value <= self.high if self.inclusive_high else value < self.high
        return above and below


@dataclass(frozen=True)
class Envelope:
    name: str
    source: str
    quantity: str
    unit: str
    bands: tuple[Band, ...]
    continuous_low: float
    continuous_high: float

    def band_for(self, value: float) -> Band:
        for band in self.bands:
            if band.contains(value):
                return band
        raise ValueError(f"{value} {self.unit} falls in no band of {self.name}")

    def minimum_time(self, value: float) -> float | None:
        """Minimum ride-through time in seconds for a held value."""
        return self.band_for(value).minimum_time

    def is_continuous(self, value: float) -> bool:
        return self.continuous_low <= value <= self.continuous_high

    def corner_points(self) -> tuple[tuple[float, float], ...]:
        """Worst cases this envelope actually requires: each sag band held
        for exactly as long as the table allows it."""
        corners: list[tuple[float, float]] = []
        for band in self.bands:
            if band.minimum_time in (None, CONTINUOUS):
                continue
            if band.high <= self.continuous_low:
                corners.append((round(band.high - 0.05, 4), band.minimum_time))
                corners.append((round(band.low, 4), band.minimum_time))
        seen: set[tuple[float, float]] = set()
        unique: list[tuple[float, float]] = []
        for point in corners:
            if point not in seen:
                seen.add(point)
                unique.append(point)
        return tuple(sorted(unique, reverse=True))


# ERCOT Nodal Operating Guide Section 2.15(3), Table A, as published.
ERCOT_VOLTAGE = Envelope(
    name="ERCOT NOGRR282 voltage",
    source=(
        "ERCOT Nodal Operating Guide Section 2, file 02-080126.docx, "
        "effective 1 August 2026, Section 2.15(3) Table A"
    ),
    quantity="RMS voltage",
    unit="pu",
    continuous_low=0.90,
    continuous_high=1.10,
    bands=(
        Band(1.20, float("inf"), NOT_REQUIRED, inclusive_low=False,
             note="May ride-through or trip"),
        Band(1.10, 1.20, 1.0, inclusive_low=False, inclusive_high=True),
        Band(0.90, 1.10, CONTINUOUS, inclusive_high=True,
             note="Continuous operating range"),
        Band(0.80, 0.90, 2.0),
        Band(0.50, 0.80, 0.5),
        Band(0.35, 0.50, 0.25),
        Band(0.0, 0.35, 0.15),
    ),
)

# ERCOT Nodal Operating Guide Section 2.6.4(3), Table A, as published.
ERCOT_FREQUENCY = Envelope(
    name="ERCOT NOGRR282 frequency",
    source=(
        "ERCOT Nodal Operating Guide Section 2, file 02-080126.docx, "
        "effective 1 August 2026, Section 2.6.4(3) Table A"
    ),
    quantity="system frequency",
    unit="Hz",
    continuous_low=58.8,
    continuous_high=61.2,
    bands=(
        Band(63.0, float("inf"), NOT_REQUIRED, inclusive_low=False,
             note="May ride-through or trip"),
        Band(61.2, 63.0, 299.0, inclusive_low=False, inclusive_high=True),
        Band(58.8, 61.2, CONTINUOUS, inclusive_high=True,
             note="Continuous operating range"),
        Band(57.5, 58.8, 299.0),
        Band(0.0, 57.5, NOT_REQUIRED,
             note="May ride-through or trip"),
    ),
)

# Every constant below is transcribed from ERCOT Nodal Operating Guide
# Section 2, file 02-080126.docx, effective 1 August 2026.

# 2.15(3)(d): current during a disturbance below the continuous range shall
# not exceed this multiple of maximum normal current.
ERCOT_CURRENT_LIMIT = 1.50

# 2.15(3)(d): the allowable overcurrent "shall only persist during the
# voltage transient with a duration not to exceed 0.5 seconds".
ERCOT_OVERCURRENT_MAX_SECONDS = 0.5

# 2.15(3)(b) and (c): return to at least this fraction of pre-disturbance
# consumption, within this many seconds of voltage returning above 0.90 pu.
ERCOT_RECOVERY_FRACTION = 0.90
ERCOT_RECOVERY_SECONDS = 2.0
ERCOT_RECOVERY_VOLTAGE = 0.90

# 2.15(3)(e): a load-transfer or control stabilization scheme shall begin
# returning within this many seconds of recovery above 0.9 pu, and reach the
# recovery fraction within this many seconds.
ERCOT_TRANSFER_START_SECONDS = 0.25
ERCOT_TRANSFER_RECOVERY_SECONDS = 0.5

# 2.15(3)(a): overvoltage above 1.1 pu and below 1.2 pu for less than this
# many seconds requires consumption at the pre-disturbance level.
ERCOT_OVERVOLTAGE_SECONDS = 1.0

# 2.15(3), final sentence, and 2.15(3)(c): cooling or mechanical load may
# ride through or trip below this voltage for any duration, and tripped
# cooling is subtracted from pre-disturbance consumption.
ERCOT_COOLING_EXEMPT_BELOW_PU = 0.35

# 2.15(3)(f): before this date an LCL may trip above this voltage if it
# persists for this many seconds or more.
ERCOT_HIGH_VOLTAGE_TRIP_PU = 1.08
ERCOT_HIGH_VOLTAGE_TRIP_SECONDS = 5.0

# 2.15(7): a facility forced to use a counting scheme must remain connected
# for at least this many sags or swells within this window.
ERCOT_MIN_SAGS = 6
ERCOT_MIN_SAGS_WINDOW_SECONDS = 90.0

# 2.6.4(5): an LCL "should" continue to consume active power within this
# fraction of the pre-disturbance level during frequency deviations. The
# rule says should, not shall, so this grader reports it without scoring it.
ERCOT_FREQUENCY_POWER_BAND = 0.10

# 2.6.4(6): a frequency load-transfer or control-stabilization scheme shall
# return to the recovery fraction within this many seconds.
ERCOT_FREQUENCY_TRANSFER_SECONDS = 2.0


# NPRR1308 as approved 9 July 2026, Nodal Protocols Section 2.1: a Large
# Load has aggregate peak Demand at or above this, and a Large Computational
# Load is a Large Load with at least this fraction of power electronic
# computational load.
LARGE_LOAD_MIN_MW = 75.0
LCL_MIN_COMPUTATIONAL_FRACTION = 0.50


@dataclass(frozen=True)
class VoltageProfile:
    """A ride-through envelope given as a voltage against time curve.

    Some codes state the envelope as a floor that rises with time from the
    moment of the fault, rather than as a table of bands. The facility must
    stay connected while the retained voltage is on or above the floor.

    `points` are (seconds since fault inception, minimum voltage in pu),
    in order. Between points the floor is held at the earlier value until
    `ramped` says otherwise, in which case it is interpolated.

    The floor never falls. Every code carried here draws its curve that
    way, the grader relies on it, and a profile that breaks it is refused.

    `ceiling` is the same for over voltage, where a code draws one: (seconds
    since the voltage rose above the continuous range, maximum voltage in
    pu), held at each value until the next, with no ramp. The facility must
    stay connected while the voltage is on or below it. The ceiling never
    rises. A profile with no ceiling covers under voltage only, as before.
    """

    name: str
    source: str
    unit: str
    points: tuple[tuple[float, float], ...]
    continuous_low: float
    continuous_high: float
    ramped_from: float = float("inf")
    ceiling: tuple[tuple[float, float], ...] = ()

    def __post_init__(self) -> None:
        if not self.points:
            raise ValueError(f"{self.name} has no points")
        times = [t for t, _ in self.points]
        values = [v for _, v in self.points]
        if any(b <= a for a, b in zip(times, times[1:], strict=False)):
            raise ValueError(f"{self.name}: point times must strictly increase")
        if any(b < a for a, b in zip(values, values[1:], strict=False)):
            raise ValueError(f"{self.name}: the floor must never fall")
        if self.ceiling:
            times = [t for t, _ in self.ceiling]
            values = [v for _, v in self.ceiling]
            if times[0] != 0.0:
                raise ValueError(f"{self.name}: the ceiling must start at 0 s")
            if any(b <= a for a, b in zip(times, times[1:], strict=False)):
                raise ValueError(
                    f"{self.name}: ceiling times must strictly increase"
                )
            if any(b > a for a, b in zip(values, values[1:], strict=False)):
                raise ValueError(f"{self.name}: the ceiling must never rise")
            if values[-1] < self.continuous_high:
                raise ValueError(
                    f"{self.name}: the ceiling must not end below the "
                    f"continuous range"
                )

    def ceiling_at(self, t: float) -> float:
        """The maximum voltage allowed t seconds after the voltage rose
        above the continuous range. Without a ceiling, the top of the
        continuous range."""
        if not self.ceiling or t < 0:
            return self.continuous_high
        level = self.ceiling[0][1]
        for point_t, point_v in self.ceiling:
            if t < point_t:
                return level
            level = point_v
        return level

    def ceiling_before(self, t: float) -> float:
        """The ceiling that binds a voltage held until t seconds after the
        rise: its value just before t, as `floor_before` reads the floor. A
        rise that ends exactly where the ceiling steps down is on it."""
        return self.ceiling_at(t - PROFILE_TIME_TOLERANCE)

    def floor_at(self, t: float) -> float:
        """The minimum voltage required at t seconds after fault inception."""
        if t < 0:
            return self.continuous_low
        last_t, last_v = self.points[0]
        for point_t, point_v in self.points:
            if t < point_t:
                if last_t >= self.ramped_from and point_t > last_t:
                    span = (t - last_t) / (point_t - last_t)
                    return last_v + span * (point_v - last_v)
                return last_v
            last_t, last_v = point_t, point_v
        return last_v

    def floor_before(self, t: float) -> float:
        """The floor that binds a voltage held until t seconds after fault
        inception: its value just before t.

        A held stretch of voltage ends at t without reaching it, and the
        floor never falls, so the stretch has to sit on or above the floor
        everywhere before t, not at t itself. A dip that ends exactly where
        the curve steps up is therefore on the curve, which is how the
        codes draw it. Times within PROFILE_TIME_TOLERANCE of a corner
        count as on it, so the binary rounding of a sample time cannot
        decide a verdict.
        """
        return self.floor_at(t - PROFILE_TIME_TOLERANCE)

    def is_continuous(self, value: float) -> bool:
        return self.continuous_low <= value <= self.continuous_high

    def longest_hold_at(self, depth_pu: float, resolution: float = 1e-3) -> float:
        """How long a flat sag to `depth_pu` may be held and still sit on or
        above the floor: the moment the floor first rises above it.

        Worked out from the points, so a hold that ends exactly where the
        curve steps up counts in full, as `floor_before` reads it. Where
        the floor never rises above `depth_pu`, the time of the last point
        is returned. `resolution` is no longer used, because the walk it
        set the step of has gone, and is kept so existing callers work.
        """
        level = depth_pu + 1e-12
        for (t0, v0), (t1, v1) in zip(self.points, self.points[1:], strict=False):
            if v0 > level:
                return t0
            if v1 > level:
                if t0 >= self.ramped_from:
                    return t0 + (depth_pu - v0) / (v1 - v0) * (t1 - t0)
                return t1
        if self.points[0][1] > level:
            return self.points[0][0]
        return self.points[-1][0]

    def corner_points(self) -> tuple[tuple[float, float], ...]:
        """Worst cases this profile requires: each stated voltage below the
        continuous range, held for as long as the floor allows it. The hold
        is rounded down to the millisecond, never up, so a corner never
        asks for more than the curve allows."""
        depths = sorted(
            {
                depth
                for depth in (
                    {round(v, 4) for _, v in self.points}
                    | {round(self.floor_at(1.0), 2)}
                )
                if depth < self.continuous_low
            },
            reverse=True,
        )
        return tuple(
            (depth, math.floor(self.longest_hold_at(depth) * 1000 + 1e-6) / 1000)
            for depth in depths
        )


# Energinet Technical Regulation 3.4.3, Section 11(2), Table 2.
# Uret 0 pu at tclear 0.15 s; Uclear 0.35 pu at trec1 0.15 s;
# Urec1 0.35 pu at trec2 0.55 s; Urec2 0.90 pu at trec3 1.5 s.
ENERGINET_UV_FRT = VoltageProfile(
    name="Energinet TR 3.4.3 UV-FRT",
    source=(
        "Energinet, Technical Regulation 3.4.3, Requirements for "
        "Transmission-Connected Demand Facilities, Revision 1, effective "
        "1 November 2024, Section 11(2), Table 2"
    ),
    unit="pu",
    continuous_low=0.90,
    continuous_high=1.10,
    points=(
        (0.00, 0.00),
        (0.15, 0.35),
        (0.55, 0.35),
        (1.50, 0.90),
    ),
    ramped_from=0.55,
)
