"""Grade a facility's response to a disturbance against a grid code.

Inputs are traces. This module does not model a facility. It judges one.

`grade` handles voltage, ERCOT Section 2.15. `grade_frequency` handles
frequency, Section 2.6.4. They are separate because the rule is. The same
two functions grade the other codes in `codes.py`, and each check names the
clause it rests on under the code it was graded against.

Two readings in here are ours rather than the rule's, and both are carried
as open questions on each code object rather than buried here. The first is
how a band table applies to an event that moves through several bands. The
second is whether a train of reclosing sags is one disturbance event or
several, which 2.15(3)(e)(i) and 2.15(7) both turn on.

A check carrying `counts=False` is reported without deciding the verdict.
That is how this module handles a clause whose application the rule leaves
unsettled, and the clause each one rests on is named in `Check.clause`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from .codes import CODES, ERCOT, DipSeries, GridCode
from .envelope import (
    CONTINUOUS,
    ERCOT_RECOVERY_FRACTION,
    ERCOT_VOLTAGE,
    Envelope,
    VoltageProfile,
)

RIDES_THROUGH = "rides through"
TRIPS = "trips"
NOT_REQUIRED = "not required"
ERROR = "error"


@dataclass
class Trace:
    """A sampled signal. Zero-order hold between samples."""

    times: Sequence[float]
    values: Sequence[float]

    def __post_init__(self) -> None:
        if len(self.times) != len(self.values):
            raise ValueError("times and values must be the same length")
        if len(self.times) < 2:
            raise ValueError("a trace needs at least two samples")
        if any(b <= a for a, b in zip(self.times, self.times[1:], strict=False)):
            raise ValueError("times must be strictly increasing")

    def at(self, t: float) -> float:
        if t <= self.times[0]:
            return self.values[0]
        for i in range(len(self.times) - 1):
            if self.times[i] <= t < self.times[i + 1]:
                return self.values[i]
        return self.values[-1]

    def time_below(self, level: float) -> float:
        """Total seconds the signal is strictly below `level`."""
        total = 0.0
        for i in range(len(self.times) - 1):
            if self.values[i] < level:
                total += self.times[i + 1] - self.times[i]
        return total

    def time_above(self, level: float) -> float:
        total = 0.0
        for i in range(len(self.times) - 1):
            if self.values[i] > level:
                total += self.times[i + 1] - self.times[i]
        return total

    def first_time_at_or_above(self, level: float, after: float) -> float | None:
        for t, v in zip(self.times, self.values, strict=True):
            if t >= after and v >= level:
                return t
        return None

    def reaches_and_holds(
        self, level: float, after: float, by: float
    ) -> float | None:
        """When the signal reached `level` within the window and is still
        there at the end of it, or None.

        **Model statement.** The rule requires a facility to "return to at
        least 90% of its pre-disturbance consumption level" within a stated
        time. A level is not a transient. This method therefore asks two
        things: did the signal reach the level inside the window, and is it
        still at or above the level when the window closes.

        That reading matters. Without it, a UPS drawing full rated current
        for fifty milliseconds to rebuild its DC bus, while the IT load it
        serves is switched off, was read as the facility returning to 90% of
        its consumption. That is a false pass, and a false pass is the worst
        failure a conformance tool can have.
        """
        reached = None
        for t, v in zip(self.times, self.values, strict=True):
            if after <= t <= after + by and v >= level:
                reached = t
                break
        if reached is None:
            return None
        return reached if self.at(after + by) >= level else None

    def minimum(self) -> float:
        return min(self.values)

    def maximum(self) -> float:
        return max(self.values)


@dataclass
class Check:
    """One obligation, judged.

    `counts` is False for a check that is reported but does not decide the
    verdict, which is how this grader handles a clause whose application is
    genuinely unsettled in the rule. Reporting it and declining to score it
    is more honest than picking a reading and calling it compliance.
    """

    name: str
    passed: bool | None
    detail: str
    margin: float | None = None
    counts: bool = True
    clause: str = ""


@dataclass
class Result:
    verdict: str
    checks: list[Check] = field(default_factory=list)
    trip_driver: str | None = None
    required: bool | None = None
    code: str | None = None

    def failed(self) -> list[Check]:
        """Failures that decide the verdict."""
        return [c for c in self.checks if c.passed is False and c.counts]

    def reported(self) -> list[Check]:
        """Failures reported but not scored, because the rule is unsettled."""
        return [c for c in self.checks if c.passed is False and not c.counts]


def _one_dip_by_profile(
    dip: Trace, profile: VoltageProfile
) -> tuple[bool, str]:
    """One dip against the floor, measured from its own inception, which is
    its first sample."""
    inception = dip.times[0]
    # Samples are held between points, and the floor rises with time, so the
    # binding moment inside a held segment is its end, not its start. The
    # segment stops short of its end, so the floor just before the end is
    # the one it must meet: a dip that ends exactly where the curve steps
    # up is on the curve.
    for i in range(len(dip.times) - 1):
        end = dip.times[i + 1]
        held = dip.values[i]
        floor = profile.floor_before(end - inception)
        if held < floor - 1e-9:
            return False, (
                f"voltage {held:.3f} pu at {end - inception:.3f} s after "
                f"inception is below the {floor:.3f} pu floor, so the "
                f"facility may disconnect"
            )
    return True, ""


def _required_by_profile(
    voltage: Trace, profile: VoltageProfile
) -> tuple[bool | None, str]:
    """A voltage against time floor, measured from fault inception.

    Each time voltage falls below the continuous range is a dip of its own,
    measured from its own inception, as `excursions` splits a band table's
    run. A reclosing train is several faults, and the second is not judged
    by how long ago the first began.
    """
    dips = excursions(voltage, profile.continuous_low, float("inf"))
    if profile.ceiling:
        return _required_by_both_curves(voltage, profile, dips)
    if not dips:
        if any(v < profile.continuous_low for v in voltage.values):
            return None, (
                "voltage leaves the continuous operating range only at the "
                "last sample, so this run tests nothing"
            )
        if voltage.maximum() <= profile.continuous_high:
            return None, (
                "voltage never leaves the continuous operating range, so this "
                "run tests nothing"
            )
        return None, "overvoltage only, which this profile does not cover"

    for index, dip in enumerate(dips, start=1):
        on_curve, reason = _one_dip_by_profile(dip, profile)
        if not on_curve:
            where = f"dip {index} of {len(dips)}: " if len(dips) > 1 else ""
            return False, where + reason
    if len(dips) == 1:
        return True, (
            f"disturbance stays on or above the floor throughout "
            f"(deepest {voltage.minimum():.3f} pu)"
        )
    return True, (
        f"{len(dips)} separate dips, each on or above the floor "
        f"(deepest {voltage.minimum():.3f} pu)"
    )


def _one_swell_by_profile(
    swell: Trace, profile: VoltageProfile
) -> tuple[bool, str]:
    """One over voltage against the ceiling, measured from its own start,
    which is its first sample. The mirror of `_one_dip_by_profile`: the
    ceiling falls with time, so the binding moment inside a held segment is
    its end, and a rise that ends exactly where the ceiling steps down is
    on it."""
    inception = swell.times[0]
    for i in range(len(swell.times) - 1):
        end = swell.times[i + 1]
        held = swell.values[i]
        ceiling = profile.ceiling_before(end - inception)
        if held > ceiling + 1e-9:
            return False, (
                f"voltage {held:.3f} pu at {end - inception:.3f} s after the "
                f"rise is above the {ceiling:.3f} pu ceiling, so the facility "
                f"may disconnect"
            )
    return True, ""


def _required_by_both_curves(
    voltage: Trace, profile: VoltageProfile, dips: list[Trace]
) -> tuple[bool | None, str]:
    """A profile with a floor and a ceiling. Each dip below the continuous
    range is judged against the floor and each rise above it against the
    ceiling, each from its own start, in the order they happen."""
    swells = excursions(voltage, float("-inf"), profile.continuous_high)
    if not dips and not swells:
        if any(not profile.is_continuous(v) for v in voltage.values):
            return None, (
                "voltage leaves the continuous operating range only at the "
                "last sample, so this run tests nothing"
            )
        return None, (
            "voltage never leaves the continuous operating range, so this "
            "run tests nothing"
        )

    events = sorted(
        [(dip.times[0], "dip", dip) for dip in dips]
        + [(swell.times[0], "over voltage", swell) for swell in swells],
        key=lambda event: event[0],
    )
    for index, (_, kind, piece) in enumerate(events, start=1):
        if kind == "dip":
            inside, reason = _one_dip_by_profile(piece, profile)
        else:
            inside, reason = _one_swell_by_profile(piece, profile)
        if not inside:
            where = (
                f"disturbance {index} of {len(events)}, {kind}: "
                if len(events) > 1
                else ""
            )
            return False, where + reason

    if len(events) == 1:
        if dips:
            return True, (
                f"disturbance stays on or above the floor throughout "
                f"(deepest {voltage.minimum():.3f} pu)"
            )
        return True, (
            f"disturbance stays on or below the ceiling throughout "
            f"(highest {voltage.maximum():.3f} pu)"
        )
    return True, (
        f"{len(events)} separate disturbances, each inside the curves "
        f"(lowest {voltage.minimum():.3f} pu, highest "
        f"{voltage.maximum():.3f} pu)"
    )


def excursions(voltage: Trace, low: float, high: float) -> list[Trace]:
    """Split a trace into the separate times it leaves the continuous range.

    A train of reclosing sags is several disturbances, not one long one.
    ERCOT Section 2.15(7) is explicit that the facility must ride through
    each such condition, so each has to be measured against the envelope on
    its own. Summing the time below a level across a whole trace would call
    six short sags one long excursion and reach the wrong answer.
    """
    pieces: list[Trace] = []
    start: int | None = None
    for i, v in enumerate(voltage.values):
        outside = v < low or v > high
        if outside and start is None:
            start = i
        elif not outside and start is not None:
            pieces.append(
                Trace(
                    list(voltage.times[start : i + 1]),
                    list(voltage.values[start : i + 1]),
                )
            )
            start = None
    if start is not None and start < len(voltage.times) - 1:
        pieces.append(
            Trace(list(voltage.times[start:]), list(voltage.values[start:]))
        )
    return pieces


def _one_excursion_by_bands(
    voltage: Trace, envelope: Envelope
) -> tuple[bool | None, str]:
    deepest = voltage.minimum()

    for band in envelope.bands:
        if band.minimum_time in (None, CONTINUOUS):
            continue
        if band.high <= envelope.continuous_low:
            spent = voltage.time_below(band.high)
            if spent > band.minimum_time + 1e-12:
                return False, (
                    f"voltage spent {spent:.3f} s below {band.high:.2f} pu, "
                    f"beyond the {band.minimum_time:.2f} s allowed there"
                )
        elif band.low >= envelope.continuous_high:
            spent = voltage.time_above(band.low)
            if spent > band.minimum_time + 1e-12:
                return False, (
                    f"voltage spent {spent:.3f} s above {band.low:.2f} pu, "
                    f"beyond the {band.minimum_time:.2f} s allowed there"
                )

    band = envelope.band_for(deepest) if deepest < envelope.continuous_low else None
    if band is not None and band.minimum_time is None:
        return None, (
            f"deepest value {deepest:.3f} {envelope.unit} is outside any "
            f"required band"
        )

    # The same at the top: past the highest band that asks for ride-through,
    # the code no longer requires it.
    highest = voltage.maximum()
    band = (
        envelope.band_for(highest) if highest > envelope.continuous_high else None
    )
    if band is not None and band.minimum_time is None:
        return None, (
            f"highest value {highest:.3f} {envelope.unit} is outside any "
            f"required band"
        )

    return True, (
        f"disturbance stays inside the envelope "
        f"(deepest {deepest:.3f} {envelope.unit})"
    )


def _required_by_bands(
    voltage: Trace, envelope: Envelope
) -> tuple[bool | None, str]:
    pieces = excursions(voltage, envelope.continuous_low, envelope.continuous_high)
    if not pieces:
        return None, (
            "voltage never leaves the continuous operating range, so this "
            "run tests nothing"
        )

    verdicts = [_one_excursion_by_bands(piece, envelope) for piece in pieces]
    for index, (required, reason) in enumerate(verdicts, start=1):
        if required is not True:
            where = f"excursion {index} of {len(pieces)}: " if len(pieces) > 1 else ""
            return required, where + reason

    if len(pieces) == 1:
        return True, verdicts[0][1]
    return True, (
        f"{len(pieces)} separate excursions, each inside the envelope "
        f"(deepest {voltage.minimum():.3f} {envelope.unit})"
    )


def ride_through_required(
    voltage: Trace, envelope=ERCOT_VOLTAGE
) -> tuple[bool | None, str]:
    """Is the facility required to ride this disturbance through?

    Returns (required, reason). `required` is None when the code leaves it
    optional, which is not the same as a failure.
    """
    if isinstance(envelope, VoltageProfile):
        return _required_by_profile(voltage, envelope)
    return _required_by_bands(voltage, envelope)


def _excursion_spans(
    voltage: Trace, low: float, high: float
) -> list[tuple[float, float]]:
    """(start, end) of each time the voltage leaves the continuous range."""
    spans = []
    begin = None
    for i in range(len(voltage.times) - 1):
        outside = voltage.values[i] < low or voltage.values[i] > high
        if outside and begin is None:
            begin = voltage.times[i]
        elif not outside and begin is not None:
            spans.append((begin, voltage.times[i]))
            begin = None
    if begin is not None:
        spans.append((begin, voltage.times[-1]))
    return spans


def _cut_at(trace: Trace, cut: float, before: float) -> Trace:
    """`trace` up to `cut`, with its value just before `cut` held there.

    `before` is a time earlier than `cut`, used only for a trace whose first
    sample is not, so that it still keeps two samples.
    """
    times = [t for t in trace.times if t < cut]
    values = list(trace.values[: len(times)])
    if not times:
        times, values = [before], [trace.values[0]]
    return Trace(times + [cut], values + [values[-1]])


def _within_series(
    voltage: Trace, series: DipSeries, clause: str
) -> tuple[float | None, Check | None]:
    """Where a run goes past the dips `series` asks a facility to ride
    through, and the check that reports it.

    Returns the start of the first dip that takes some window past either
    limit, or None if none does, and a check, or None for a run with fewer
    than two dips that stays inside. A dip is counted in a window from its
    start, and a window includes both its ends.

    **Model statement.** The window that a dip takes past a limit is one
    that ends at that dip's start, so walking the dips in time order and
    counting back one window from each start finds the first such dip.
    """
    dips = excursions(voltage, series.below_pu, float("inf"))
    starts = [d.times[0] for d in dips]
    deep = [d.minimum() < series.deep_below_pu for d in dips]
    minutes = f"{series.window_seconds / 60:g} minutes"
    limits = (
        f"this code asks a facility to ride through up to {series.count} "
        f"dips below {series.below_pu:.2f} pu in any {minutes}, up to "
        f"{series.deep_count} of them below {series.deep_below_pu:.2f} pu"
    )
    most = most_deep = 0
    for k, begin in enumerate(starts):
        inside = [
            j for j in range(k + 1)
            if starts[j] >= begin - series.window_seconds - 1e-9
        ]
        count = len(inside)
        deep_count = sum(1 for j in inside if deep[j])
        if count > series.count or deep_count > series.deep_count:
            return begin, Check(
                "repeated dips",
                None,
                f"the dip that starts at {begin:.3f} s makes {count} dips "
                f"below {series.below_pu:.2f} pu inside {minutes}, "
                f"{deep_count} of them below {series.deep_below_pu:.2f} pu; "
                f"{limits}, so the run is graded up to {begin:.3f} s",
                clause=clause,
            )
        most = max(most, count)
        most_deep = max(most_deep, deep_count)
    if len(dips) < 2:
        return None, None
    return None, Check(
        "repeated dips",
        None,
        f"at most {most} dips below {series.below_pu:.2f} pu and at most "
        f"{most_deep} below {series.deep_below_pu:.2f} pu inside any "
        f"{minutes}; {limits}, so every dip is graded",
        clause=clause,
    )


def _back_before(
    power: Trace, level: float, after: float, by: float, next_dip: float | None
) -> float | None:
    """`Trace.reaches_and_holds`, for a dip with another one after it.

    When the next dip starts exactly as the window closes, the level is
    judged on the power just before that dip, rather than on the power at
    the instant it starts.
    """
    end = after + by
    if next_dip is None or next_dip > end:
        return power.reaches_and_holds(level, after=after, by=by)
    reached = next(
        (t for t, v in zip(power.times, power.values, strict=True)
         if after <= t < next_dip and v >= level),
        None,
    )
    if reached is None:
        return None
    before = [v for t, v in zip(power.times, power.values, strict=True)
              if t < next_dip]
    held = before[-1] if before else power.values[0]
    return reached if held >= level else None


def _recovery_after_each_dip(
    voltage: Trace,
    active_power: Trace,
    code: GridCode,
    effective_pre: float,
    pre_disturbance_power: float,
    cut: float | None = None,
) -> list[Check]:
    """The recovery checks for a code that asks for recovery after every
    dip, one per recovery point.

    Each dip's clock starts when the voltage first gets back to the
    recovery voltage. A dip whose next dip starts before its recovery time
    is up is not graded on recovery, and the check names it. A run with one
    dip gets the messages the first-dip check gives.

    `cut` is where a run that went past a code's series of dips was cut:
    the start of the dip past the limit. It counts as the dip after the
    last one left in the run.
    """
    level = code.recovery_voltage_pu
    dips = excursions(voltage, level, float("inf"))
    starts = [d.times[0] for d in dips]
    restored = [d.times[-1] if d.values[-1] >= level else None for d in dips]
    clause = code.clause("power recovery", "2.15(3)(b) and (c)")
    n = len(dips)
    tolerance = code.recovery_tolerance_of_rated * pre_disturbance_power
    checks: list[Check] = []
    for point in code.recovery:
        label = (
            "power recovery"
            if len(code.recovery) == 1
            else f"power recovery to {point.fraction:.0%}"
        )
        target = point.fraction * effective_pre - tolerance
        graded: list[tuple[int, float]] = []
        skipped: list[int] = []
        never: list[int] = []
        failed: Check | None = None
        for i in range(n):
            if restored[i] is None:
                never.append(i)
                continue
            following = starts[i + 1] if i + 1 < n else cut
            # The same 1e-9 s allowance as the recovery time itself, so
            # that a next dip starting exactly as the time is up is graded
            # rather than lost to rounding in the sum.
            if (following is not None
                    and following < restored[i] + point.seconds - 1e-9):
                skipped.append(i)
                continue
            back_at = _back_before(
                active_power, target, restored[i], point.seconds, following
            )
            where = "" if n == 1 else f"after dip {i + 1} of {n}, "
            if back_at is None:
                failed = Check(
                    label,
                    False,
                    f"{where}never returns to {point.fraction:.0%} of "
                    f"pre-disturbance power",
                    clause=clause,
                )
                break
            took = back_at - restored[i]
            if took > point.seconds + 1e-9:
                failed = Check(
                    label,
                    False,
                    f"{where}back to {point.fraction:.0%} in {took:.3f} s "
                    f"against {point.seconds:.1f} s allowed",
                    margin=point.seconds - took,
                    clause=clause,
                )
                break
            graded.append((i, took))
        if failed is not None:
            checks.append(failed)
            continue
        notes = []
        if skipped:
            numbers = ", ".join(str(i + 1) for i in skipped)
            notes.append(
                f"dip{'s' if len(skipped) > 1 else ''} {numbers} "
                f"{'are' if len(skipped) > 1 else 'is'} followed by the next "
                f"within {point.seconds:.1f} s of the voltage coming back, so "
                f"not graded on recovery"
            )
        if never:
            notes.append(
                f"the voltage never returns above {level:.2f} pu after dip "
                f"{never[0] + 1}"
            )
        if not graded:
            detail = (
                f"voltage never returns above {level:.2f} pu"
                if n == 1 or len(never) == n
                else f"no dip is followed by {point.seconds:.1f} s at or "
                f"above {level:.2f} pu; " + "; ".join(notes)
            )
            checks.append(Check(label, None, detail))
            continue
        slowest, took = max(graded, key=lambda pair: pair[1])
        if n == 1:
            detail = (
                f"back to {point.fraction:.0%} in {took:.3f} s against "
                f"{point.seconds:.1f} s allowed"
            )
        else:
            which = (
                f"the {n} dips," if len(graded) == n
                else f"the {len(graded)} dips graded, of {n},"
            )
            detail = (
                f"back to {point.fraction:.0%} after each of {which} the "
                f"slowest in {took:.3f} s, after dip {slowest + 1}, against "
                f"{point.seconds:.1f} s allowed"
            )
        if notes:
            detail += "; " + "; ".join(notes)
        checks.append(
            Check(label, True, detail, margin=point.seconds - took,
                  clause=clause)
        )
    return checks


def grade(
    voltage: Trace,
    connected: Trace,
    active_power: Trace,
    current: Trace,
    pre_disturbance_power: float,
    max_normal_current: float,
    code: GridCode | str = ERCOT,
    *,
    pre_disturbance_cooling_power: float = 0.0,
    cooling_tripped: bool = False,
    transfer_scheme: bool = False,
) -> Result:
    """Grade one run against a grid code.

    `connected` is 1.0 while the facility is connected and 0.0 once it is
    not. `active_power` and `current` are in the same units as the scalars.

    `pre_disturbance_cooling_power` and `cooling_tripped` carry ERCOT
    2.15(3)(c): if cooling load trips for voltage below 0.35 pu, the
    pre-disturbance cooling load is subtracted from the total before the
    recovery obligation is judged.

    `transfer_scheme` declares that the facility implements a load-transfer
    or control stabilization scheme under 2.15(3)(e). It is a design fact and
    is never inferred from the trace, because inferring it would let a
    facility that dropped out unintentionally be graded against the clause
    written for one that did so by design.

    For a code with a `dip_series`, a run with more dips than the code asks
    a facility to ride through is graded up to the start of the dip that
    goes past the limit. Every trace is cut there, holding its last value.
    """
    if isinstance(code, str):
        code = CODES[code]
    envelope = code.voltage
    series_check = None
    cut = None
    if code.dip_series is not None:
        cut, series_check = _within_series(
            voltage, code.dip_series,
            code.clause("repeated dips", "repeated dips"),
        )
        if cut is not None:
            first = voltage.times[0]
            voltage = _cut_at(voltage, cut, first)
            connected = _cut_at(connected, cut, first)
            active_power = _cut_at(active_power, cut, first)
            current = _cut_at(current, cut, first)
    required, reason = ride_through_required(voltage, envelope)
    result = Result(verdict=ERROR, required=required, code=code.name)

    if required is None:
        result.checks.append(
            Check("envelope", None, reason,
                  clause=code.clause("envelope", "Table A"))
        )
        result.verdict = ERROR if "tests nothing" in reason else NOT_REQUIRED
        return result

    result.checks.append(
        Check("envelope", required or None, reason,
              clause=code.clause("envelope", "Table A"))
    )
    if series_check is not None:
        result.checks.append(series_check)
    if not required:
        result.verdict = NOT_REQUIRED
        return result

    spans = _excursion_spans(
        voltage, envelope.continuous_low, envelope.continuous_high
    )
    deepest = voltage.minimum()

    # --- stay connected -------------------------------------------------
    stayed = all(v >= 0.5 for v in connected.values)
    result.checks.append(
        Check(
            "stays connected",
            stayed,
            "connected throughout" if stayed else "disconnected during the event",
            clause=code.clause("stays connected", "2.15(3)"),
        )
    )

    # --- current ceiling -------------------------------------------------
    if code.current_limit_pu is None:
        result.checks.append(
            Check(
                "current ceiling",
                None,
                "this code sets no current ceiling"
                + (
                    "; current blocking is permitted"
                    if code.current_blocking_allowed
                    else ""
                ),
            )
        )
    else:
        ceiling = code.current_limit_pu * max_normal_current
        worst = 0.0
        for t, v in zip(voltage.times, voltage.values, strict=True):
            if not envelope.is_continuous(v):
                worst = max(worst, current.at(t))
        result.checks.append(
            Check(
                "current ceiling",
                worst <= ceiling + 1e-9,
                f"peak {worst:.3f} against a ceiling of {ceiling:.3f} "
                f"({code.current_limit_pu:.2f} x normal)",
                margin=ceiling - worst,
                clause=code.clause("current ceiling", "2.15(3)(d)"),
            )
        )

    # --- how long the overcurrent persisted ------------------------------
    # 2.15(3)(d) also caps the duration. Reported, not scored: 2.15(3)(b)
    # requires a facility to keep consuming for up to 2 seconds between 0.80
    # and 0.90 pu, and a constant power load there draws above normal current
    # for as long as the sag lasts. The two clauses appear to pull against
    # each other and the rule does not say which governs.
    if code.overcurrent_max_seconds is not None:
        over = 0.0
        for i in range(len(voltage.times) - 1):
            t = voltage.times[i]
            if not envelope.is_continuous(voltage.values[i]) and (
                current.at(t) > max_normal_current + 1e-9
            ):
                over += voltage.times[i + 1] - t
        result.checks.append(
            Check(
                "overcurrent duration",
                over <= code.overcurrent_max_seconds + 1e-9,
                f"drew above normal current for {over:.3f} s against "
                f"{code.overcurrent_max_seconds:.2f} s; reported only, see "
                f"open questions",
                margin=code.overcurrent_max_seconds - over,
                counts=False,
                clause=code.clause("overcurrent duration", "2.15(3)(d)"),
            )
        )

    # --- overvoltage hold -------------------------------------------------
    if code.overvoltage_hold_seconds is not None:
        above = voltage.time_above(envelope.continuous_high)
        in_band = any(
            envelope.continuous_high < v <= 1.20 for v in voltage.values
        )
        if in_band and above < code.overvoltage_hold_seconds:
            target = pre_disturbance_power * 0.999
            held = all(
                active_power.at(t) >= target
                for t, v in zip(voltage.times, voltage.values, strict=True)
                if v > envelope.continuous_high
            )
            result.checks.append(
                Check(
                    "holds power through overvoltage",
                    held,
                    f"overvoltage lasted {above:.3f} s, under the "
                    f"{code.overvoltage_hold_seconds:.1f} s threshold, so "
                    f"pre-disturbance power must be held",
                    clause=code.clause("holds power through overvoltage",
                                       "2.15(3)(a)"),
                )
            )

    # --- cooling subtraction ---------------------------------------------
    effective_pre = pre_disturbance_power
    if (
        code.cooling_exempt_below_pu is not None
        and cooling_tripped
        and deepest < code.cooling_exempt_below_pu
    ):
        effective_pre = pre_disturbance_power - pre_disturbance_cooling_power
        result.checks.append(
            Check(
                "cooling exemption",
                None,
                f"voltage reached {deepest:.3f} pu, below "
                f"{code.cooling_exempt_below_pu:.2f} pu, and cooling tripped, "
                f"so {pre_disturbance_cooling_power:,.0f} of cooling load is "
                f"subtracted from pre-disturbance consumption",
                clause=code.clause("cooling exemption",
                                   "2.15(3) and 2.15(3)(c)"),
            )
        )

    first_low = next(
        (t for t, v in zip(voltage.times, voltage.values, strict=True)
         if v < code.recovery_voltage_pu),
        None,
    )
    recovered_at = (
        voltage.first_time_at_or_above(code.recovery_voltage_pu, after=first_low)
        if first_low is not None
        else None
    )

    # --- keep drawing power through the sag -------------------------------
    relieved = (
        transfer_scheme
        and code.transfer is not None
        and code.transfer.relieves_keep_consuming
    )
    if code.keep_consuming_above_pu is not None and first_low is not None:
        floor = code.keep_consuming_above_pu
        in_window = any(
            floor <= v < code.recovery_voltage_pu for v in voltage.values
        )
        if not in_window:
            result.checks.append(
                Check(
                    "keeps consuming",
                    None,
                    f"voltage never sits between {floor:.2f} and "
                    f"{code.recovery_voltage_pu:.2f} pu",
                    clause=code.clause("keeps consuming", "2.15(3)(b) and (c)"),
                )
            )
        elif relieved:
            result.checks.append(
                Check(
                    "keeps consuming",
                    None,
                    "relieved: the facility declares a load-transfer scheme "
                    "and this code invokes it as relief",
                    clause=code.clause("keeps consuming, relieved",
                                       "2.15(3)(c)(ii)"),
                )
            )
        else:
            starved = [
                t
                for t, v in zip(voltage.times, voltage.values, strict=True)
                if floor <= v < code.recovery_voltage_pu
                and active_power.at(t) <= 1e-9 * max(1.0, pre_disturbance_power)
            ]
            result.checks.append(
                Check(
                    "keeps consuming",
                    not starved,
                    f"draws power throughout {floor:.2f} to "
                    f"{code.recovery_voltage_pu:.2f} pu"
                    if not starved
                    else f"stops drawing power at {starved[0]:.3f} s while "
                    f"voltage is above {floor:.2f} pu",
                    clause=code.clause("keeps consuming", "2.15(3)(b) and (c)"),
                )
            )

    # --- recovery ----------------------------------------------------------
    if code.recovery_after_each_dip and first_low is not None:
        result.checks.extend(
            _recovery_after_each_dip(
                voltage, active_power, code, effective_pre,
                pre_disturbance_power, cut,
            )
        )
    elif recovered_at is None:
        # A code that also grades recovery after an over voltage says why
        # there is nothing to grade here when the run has no dip at all.
        # Every other code keeps the message it has always given.
        detail = (
            f"voltage never falls below {code.recovery_voltage_pu:.2f} pu, so "
            f"there is no dip to recover from"
            if first_low is None and code.recovery_after_swell
            else f"voltage never returns above {code.recovery_voltage_pu:.2f} pu"
        )
        result.checks.append(Check("power recovery", None, detail))
    else:
        tolerance = code.recovery_tolerance_of_rated * pre_disturbance_power
        for point in code.recovery:
            target = point.fraction * effective_pre - tolerance
            back_at = active_power.reaches_and_holds(
                target, after=recovered_at, by=point.seconds
            )
            label = (
                "power recovery"
                if len(code.recovery) == 1
                else f"power recovery to {point.fraction:.0%}"
            )
            if back_at is None:
                result.checks.append(
                    Check(
                        label,
                        False,
                        f"never returns to {point.fraction:.0%} of "
                        f"pre-disturbance power",
                        clause=code.clause("power recovery",
                                           "2.15(3)(b) and (c)"),
                    )
                )
                continue
            took = back_at - recovered_at
            result.checks.append(
                Check(
                    label,
                    took <= point.seconds + 1e-9,
                    f"back to {point.fraction:.0%} in {took:.3f} s against "
                    f"{point.seconds:.1f} s allowed",
                    margin=point.seconds - took,
                    clause=code.clause("power recovery", "2.15(3)(b) and (c)"),
                )
            )

        # --- the load-transfer route ------------------------------------
        if (
            transfer_scheme
            and code.transfer is not None
            and deepest < code.transfer.applies_below_pu
        ):
            tp = code.transfer
            target = tp.recovery_seconds
            fraction = code.recovery[0].fraction
            needed = fraction * effective_pre
            at_recovery = active_power.at(recovered_at)

            if at_recovery >= needed - 1e-9:
                # The facility never fell below the recovery fraction, so it
                # never transferred and the clause is satisfied trivially.
                started = reached = True
                detail = (
                    f"already at or above {fraction:.0%} of pre-disturbance "
                    f"power when voltage recovered, so no transfer occurred"
                )
                took = 0.0
            else:
                back_at = active_power.reaches_and_holds(
                    needed, after=recovered_at, by=target
                )
                rising_at = next(
                    (
                        t
                        for t in active_power.times
                        if t > recovered_at
                        and active_power.at(t) > at_recovery + 1e-9
                    ),
                    None,
                )
                started = (
                    rising_at is not None
                    and rising_at - recovered_at <= tp.start_seconds + 1e-9
                )
                reached = (
                    back_at is not None
                    and back_at - recovered_at <= target + 1e-9
                )
                took = (back_at - recovered_at) if back_at else float("inf")
                detail = (
                    "begins returning "
                    + (
                        f"{rising_at - recovered_at:.3f} s"
                        if rising_at
                        else "never"
                    )
                    + f" after recovery against {tp.start_seconds:.2f} s, and "
                    f"reaches {fraction:.0%} in "
                    + (f"{took:.3f} s" if back_at else "never")
                    + f" against {target:.2f} s"
                )

            result.checks.append(
                Check(
                    "transfer route",
                    started and reached,
                    detail,
                    margin=(target - took) if took != float("inf") else None,
                    counts=tp.relieves_keep_consuming,
                    clause=code.clause("transfer route", "2.15(3)(e)"),
                )
            )

    # --- recovery after an over voltage ------------------------------------
    # Only for a code that asks for it, such as the CEA 2026 draft, whose
    # proviso to regulation 151 asks for the same recovery after a high
    # voltage ride-through as after a low one. The clock starts when the
    # voltage is back at or below the top of the continuous range.
    if code.recovery_after_swell:
        first_high = next(
            (t for t, v in zip(voltage.times, voltage.values, strict=True)
             if v > envelope.continuous_high),
            None,
        )
        restored_at = (
            next(
                (t for t, v in zip(voltage.times, voltage.values, strict=True)
                 if t >= first_high and v <= envelope.continuous_high),
                None,
            )
            if first_high is not None
            else None
        )
        if first_high is not None and restored_at is None:
            result.checks.append(
                Check(
                    "power recovery after over voltage",
                    None,
                    f"voltage never returns to {envelope.continuous_high:.2f} "
                    f"pu or below",
                    clause=code.clause("power recovery after over voltage",
                                       "power recovery"),
                )
            )
        elif restored_at is not None:
            # A dip that starts before the recovery time is up interrupts
            # it, as one dip interrupts the recovery after the dip before.
            # The rise is then not graded on recovery, and the dip's own
            # recovery is. Where a run was cut at a series limit, the cut is
            # such a dip.
            next_dip = next(
                (t for t, v in zip(voltage.times, voltage.values, strict=True)
                 if t >= restored_at and v < code.recovery_voltage_pu),
                cut,
            )
            tolerance = code.recovery_tolerance_of_rated * pre_disturbance_power
            for point in code.recovery:
                target = point.fraction * effective_pre - tolerance
                if (next_dip is not None
                        and next_dip < restored_at + point.seconds - 1e-9):
                    result.checks.append(
                        Check(
                            "power recovery after over voltage",
                            None,
                            f"a dip starts within {point.seconds:.1f} s of "
                            f"the voltage coming back to "
                            f"{envelope.continuous_high:.2f} pu or below, so "
                            f"not graded on recovery",
                            clause=code.clause(
                                "power recovery after over voltage",
                                "power recovery"),
                        )
                    )
                    continue
                back_at = _back_before(
                    active_power, target, restored_at, point.seconds,
                    next_dip,
                )
                if back_at is None:
                    result.checks.append(
                        Check(
                            "power recovery after over voltage",
                            False,
                            f"never returns to {point.fraction:.0%} of "
                            f"pre-disturbance power",
                            clause=code.clause(
                                "power recovery after over voltage",
                                "power recovery"),
                        )
                    )
                    continue
                took = back_at - restored_at
                result.checks.append(
                    Check(
                        "power recovery after over voltage",
                        took <= point.seconds + 1e-9,
                        f"back to {point.fraction:.0%} in {took:.3f} s against "
                        f"{point.seconds:.1f} s allowed",
                        margin=point.seconds - took,
                        clause=code.clause("power recovery after over voltage",
                                           "power recovery"),
                    )
                )

    # --- six sags in ninety seconds ---------------------------------------
    if code.min_sags is not None and len(spans) >= 2:
        window = code.min_sags_window_seconds
        worst_count = 0
        for begin, _ in spans:
            worst_count = max(
                worst_count,
                sum(1 for s2, _ in spans if begin <= s2 <= begin + window),
            )
        if worst_count >= 2:
            survived = stayed
            result.checks.append(
                Check(
                    "survives repeated sags",
                    survived if worst_count >= code.min_sags else None,
                    f"{worst_count} excursions inside a {window:.0f} s window; "
                    f"the rule requires surviving at least {code.min_sags}"
                    + ("" if worst_count >= code.min_sags else ", so this run "
                       "does not reach the threshold"),
                    clause=code.clause("survives repeated sags", "2.15(7)"),
                )
            )

    # --- overshoot ---------------------------------------------------------
    if recovered_at is not None:
        for window, allowance in code.overshoot_limits:
            ceiling = pre_disturbance_power * (1.0 + allowance)
            peak = max(
                (
                    active_power.at(t)
                    for t in active_power.times
                    if recovered_at <= t <= recovered_at + window
                ),
                default=0.0,
            )
            window_text = (
                "after" if window == float("inf") else f"within {window:.0f} s"
            )
            result.checks.append(
                Check(
                    f"overshoot {window_text} recovery",
                    peak <= ceiling + 1e-9,
                    f"peak {peak / pre_disturbance_power:.3f} of pre-disturbance "
                    f"against {1.0 + allowance:.2f} allowed",
                    margin=ceiling - peak,
                )
            )

    failures = result.failed()
    if failures:
        result.verdict = TRIPS
        result.trip_driver = failures[0].name
    else:
        result.verdict = RIDES_THROUGH
    return result


def grade_frequency(
    frequency: Trace,
    connected: Trace,
    active_power: Trace,
    pre_disturbance_power: float,
    code: GridCode | str = ERCOT,
    *,
    transfer_scheme: bool = False,
) -> Result:
    """Grade a frequency disturbance against ERCOT Section 2.6.4.

    Separate from `grade` because the rule is separate: 2.6.4 and 2.15 are
    two sections with two tables and two sets of obligations, and a run
    exercises one or the other.

    This grades 2.6.4(3), the table; 2.6.4(5), which says a facility shall
    keep consuming current and "should" stay within 10% of its
    pre-disturbance active power; and 2.6.4(6), the frequency transfer
    route. The word "should" in (5) is why that check is reported and not
    scored: the rule does not make it mandatory.

    For another code, only the obligations that code carries are checked:
    its table, staying connected, and keeping on consuming only where
    `frequency_keep_consuming` is set.
    """
    if isinstance(code, str):
        code = CODES[code]
    envelope = code.frequency
    result = Result(verdict=ERROR, code=code.name)

    if envelope is None:
        result.checks.append(
            Check(
                "frequency envelope",
                None,
                f"{code.name} states no frequency ride-through requirement",
            )
        )
        return result

    required, reason = ride_through_required(frequency, envelope)
    result.required = required
    result.checks.append(
        Check("frequency envelope", required or None, reason,
              clause=code.clause("frequency envelope", "2.6.4(3)"))
    )
    if required is None:
        result.verdict = ERROR if "tests nothing" in reason else NOT_REQUIRED
        return result
    if not required:
        result.verdict = NOT_REQUIRED
        return result

    stayed = all(v >= 0.5 for v in connected.values)
    result.checks.append(
        Check(
            "stays connected",
            stayed,
            "connected throughout" if stayed else "disconnected during the event",
            clause=code.clause("frequency stays connected", "2.6.4(3)"),
        )
    )

    outside = [
        t
        for t, f in zip(frequency.times, frequency.values, strict=True)
        if not envelope.is_continuous(f)
    ]

    # 2.6.4(5): shall keep consuming current, and should stay within 10%.
    # Checked only for a code that carries that obligation.
    if code.frequency_keep_consuming:
        drawing = all(
            active_power.at(t) > 1e-9 * max(1.0, pre_disturbance_power)
            for t in outside
        )
        result.checks.append(
            Check(
                "keeps consuming",
                drawing,
                "draws power throughout the deviation"
                if drawing
                else "stops drawing power during a deviation requiring "
                "ride-through",
                clause=code.clause("frequency keeps consuming", "2.6.4(5)"),
            )
        )

    if code.frequency_power_band is not None and outside:
        band = code.frequency_power_band
        worst = min(
            (active_power.at(t) / pre_disturbance_power for t in outside),
            default=1.0,
        )
        result.checks.append(
            Check(
                "holds power within band",
                worst >= 1.0 - band - 1e-9,
                f"fell to {worst:.3f} of pre-disturbance power against a "
                f"{band:.0%} band; the rule says should, not shall, so this "
                f"is reported and not scored",
                margin=worst - (1.0 - band),
                counts=False,
                clause=code.clause("holds power within band", "2.6.4(5)"),
            )
        )

    # 2.6.4(6): the frequency transfer route.
    if transfer_scheme and code.frequency_transfer_seconds is not None and outside:
        back_inside = frequency.first_time_at_or_above(
            envelope.continuous_low, after=outside[0]
        )
        if back_inside is None:
            result.checks.append(
                Check(
                    "frequency transfer route",
                    None,
                    "frequency never returns to the continuous range",
                    clause=code.clause("frequency transfer route", "2.6.4(6)"),
                )
            )
        else:
            target = ERCOT_RECOVERY_FRACTION * pre_disturbance_power
            limit = code.frequency_transfer_seconds
            back_at = active_power.reaches_and_holds(
                target, after=back_inside, by=limit
            )
            took = (back_at - back_inside) if back_at else float("inf")
            result.checks.append(
                Check(
                    "frequency transfer route",
                    back_at is not None and took <= limit + 1e-9,
                    f"back to {ERCOT_RECOVERY_FRACTION:.0%} in "
                    + (f"{took:.3f} s" if back_at else "never")
                    + f" against {limit:.1f} s allowed",
                    margin=(limit - took) if back_at else None,
                    clause=code.clause("frequency transfer route", "2.6.4(6)"),
                )
            )

    failures = result.failed()
    if failures:
        result.verdict = TRIPS
        result.trip_driver = failures[0].name
    else:
        result.verdict = RIDES_THROUGH
    return result
