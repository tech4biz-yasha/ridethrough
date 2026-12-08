"""Grade one recorded event against NERC PRC-029-2.

`recording.py` turns a recorder file into voltage, frequency and power.
This module compares those with the standard, clause by clause, and says
for each one of four things:

    met                 the record shows the clause was met
    not met             the record shows it was not
    cannot be judged    this record does not settle it
    not tested          this event did not call on the clause

Every limit comes from `prc029.py`, which is checked against the standard.
Where the standard leaves a choice open, the choice is either an input you
state or a reading written down in docs/EVENTS.md. Nothing here finds a
root cause, signs off compliance or simulates anything.
"""

from __future__ import annotations

import bisect
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from . import recording as rec
from .envelope import CONTINUOUS, NOT_REQUIRED
from .grade import Trace
from .prc029 import (
    CONTINUOUS_REGION,
    MANDATORY,
    PERMISSIVE,
    PRC029_FREQUENCY_WINDOW_SECONDS,
    PRC029_MAX_DEVIATIONS,
    PRC029_PHASE_JUMP_DEGREES,
    PRC029_PRIORITY_BELOW_PU,
    PRC029_RECOVERY_SECONDS,
    PRC029_RESTART_CYCLES,
    PRC029_ROCOF_HZ_PER_SECOND,
    PRC029_ROCOF_MIN_PERIOD_SECONDS,
    PRC029_TABLE_1_WIND,
    PRC029_TABLE_2_OTHER,
    PRC029_TABLE_3_FREQUENCY,
    PRC029_VHZ_HIGH_PU,
    PRC029_VHZ_HIGH_SECONDS,
    PRC029_VHZ_PU,
    PRC029_VHZ_SECONDS,
    PRC029_VOLTAGE_WINDOW_SECONDS,
    SOURCE,
    Table,
)

MET = "met"
NOT_MET = "not met"
CANNOT_JUDGE = "cannot be judged"
NOT_TESTED = "not tested"
OUTCOMES = (MET, NOT_MET, CANNOT_JUDGE, NOT_TESTED)
YES, NO = "yes", "no"

# Real Power before the event has to hold steady to within this share of
# the stated tolerance. Otherwise a later dip of the full tolerance could
# be the same wander, or noise, and not the plant.
STEADY_SHARE = 0.5

TABLES = {"wind": PRC029_TABLE_1_WIND, "other": PRC029_TABLE_2_OTHER}

FAULT_CLEARING = "fault clearing"
HARDWARE_LIMITATION = "hardware limitation"
NON_FAULT_SWITCHING = "non-fault switching"
EXCEPTIONS = (FAULT_CLEARING, HARDWARE_LIMITATION, NON_FAULT_SWITCHING)


# ------------------------------------------------------------------ inputs

@dataclass(frozen=True)
class Quantities:
    """What one record measured, in the units the standard uses.

    `low` and `high` are the lowest and highest phase voltages and
    `sequence` is the positive sequence voltage, all per unit. `frequency`
    is in hertz and `angle` in degrees, both from the positive sequence
    voltage. `power` is in megawatts, positive when the plant delivers.
    `current_low` and `current_high` are the lowest and highest phase
    currents in kiloamps.
    """

    low: Trace
    high: Trace
    nominal_frequency: float
    sequence: Trace | None = None
    frequency: Trace | None = None
    frequency_cycles: int | None = None
    angle: Trace | None = None
    power: Trace | None = None
    current_low: Trace | None = None
    current_high: Trace | None = None
    described: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Facts:
    """What the record cannot know, stated by whoever runs the grading.

    `table` is Table 1 or Table 2 of the standard. `power_tolerance` is how
    close to its level before the event Real Power has to come to count as
    restored, as a fraction. `no_current_below` is the phase current, as a
    fraction of the current before the event, under which the plant counts
    as exchanging no current. `frequency_dead_band` is the dead band of the
    plant's primary frequency controller, in hertz either side of nominal.
    The standard gives none of the three numbers, so none has a default.
    """

    name: str
    table: Table
    rocof_period: float | None = None
    angle_period: float | None = None
    power_tolerance: float | None = None
    no_current_below: float | None = None
    frequency_dead_band: float | None = None
    available_power_fell: bool = False
    restoration_seconds: float = PRC029_RECOVERY_SECONDS
    post_event_level_mw: float | None = None
    exceptions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in self.exceptions:
            if name not in EXCEPTIONS:
                raise ValueError(f"unknown exception {name!r}; the standard "
                                 f"has {list(EXCEPTIONS)}")
        if self.rocof_period is not None and (
                self.rocof_period < PRC029_ROCOF_MIN_PERIOD_SECONDS - 1e-12):
            raise ValueError(
                "the rate of change of frequency is averaged over at least "
                f"{PRC029_ROCOF_MIN_PERIOD_SECONDS} second (footnote 9)")
        for label, value in (("power_tolerance", self.power_tolerance),
                             ("no_current_below", self.no_current_below)):
            if value is not None and not 0.0 < value < 1.0:
                raise ValueError(f"{label} is a fraction between 0 and 1")
        if self.frequency_dead_band is not None:
            steady = next(row for row in PRC029_TABLE_3_FREQUENCY.rows
                          if row.minimum_time == CONTINUOUS)
            most = (steady.high - steady.low) / 2.0
            if not 0.0 < self.frequency_dead_band < most - 1e-9:
                raise ValueError(
                    "frequency_dead_band is in hertz, above 0 and below "
                    f"{most:g}, which is how far from nominal Table 3 lets a "
                    "plant run continuously")
        if self.restoration_seconds <= 0:
            raise ValueError("restoration_seconds must be positive")


# ----------------------------------------------------------------- findings

@dataclass(frozen=True)
class Finding:
    """One clause, judged."""

    clause: str
    title: str
    outcome: str
    measured: str
    rule: str
    note: str = ""


@dataclass(frozen=True)
class Condition:
    """One of the four conditions in R1 under which ride-through is not
    required. `applies` is yes, no, or cannot be judged."""

    name: str
    applies: str
    measured: str
    rule: str
    note: str = ""


@dataclass(frozen=True)
class Limit:
    """Time spent in one row of a table, against what the row allows.

    `measured` is the most time found in the row inside any one counting
    window, and `beyond` is all the time the voltage spent past the row's
    threshold, in this row or a deeper one. `early` is the first moment the
    allowance could have run out, given that a measured duration can be out
    by the margin, and `late` is the first moment it certainly had. `side`
    is "high" for a row above the one printed "Continuous" and "low" for a
    row below it.

    `released` holds each stretch over which voltage is in the row and the
    row's allowance could have run out, and `surely_released` each stretch
    over which voltage is in the row and the allowance certainly had.
    Attachment 1, item 7 frees a plant only "at that voltage", so each
    stretch ends where voltage leaves the row or the time counted in the
    window falls back under the allowance. `early` and `late` are where the
    first of each begins.
    """

    row: str
    region: str | None
    side: str
    measured: float
    beyond: float
    allowed: float
    window: float
    early: float | None
    late: float | None
    released: tuple[tuple[float, float], ...] = ()
    surely_released: tuple[tuple[float, float], ...] = ()

    @property
    def state(self) -> str:
        if self.early is None:
            return "inside"
        return "left" if self.late is not None else "close"


@dataclass(frozen=True)
class Report:
    """The graded event."""

    name: str
    standard: str
    table: str
    described: tuple[tuple[str, str], ...]
    stated: tuple[tuple[str, str], ...]
    measured: tuple[tuple[str, str], ...]
    voltage_rows: tuple[Limit, ...]
    frequency_rows: tuple[Limit, ...]
    findings: tuple[Finding, ...]
    conditions: tuple[Condition, ...]
    cautions: tuple[str, ...]

    def count(self, outcome: str) -> int:
        return sum(1 for f in self.findings if f.outcome == outcome)

    def finding(self, clause: str) -> Finding:
        for found in self.findings:
            if found.clause == clause:
                return found
        raise KeyError(f"no finding for {clause!r}")


# ------------------------------------------------------- small trace helpers

def _at(trace: Trace, t: float) -> float:
    """The held value at time t."""
    return trace.values[max(bisect.bisect_right(trace.times, t + 1e-12) - 1, 0)]


def _spans(trace: Trace, test) -> list[tuple[float, float]]:
    """Each stretch over which the held value passes `test`."""
    found, began = [], None
    for i in range(len(trace.times) - 1):
        if test(trace.values[i]):
            if began is None:
                began = trace.times[i]
        elif began is not None:
            found.append((began, trace.times[i]))
            began = None
    if began is not None:
        found.append((began, trace.times[-1]))
    return found


def _total(spans: Sequence[tuple[float, float]], until: float) -> float:
    return sum(max(0.0, min(end, until) - start) for start, end in spans)


def _in_window(spans, window: float, t: float) -> float:
    """Time inside the spans during the `window` seconds up to t."""
    earlier = _total(spans, t - window) if math.isfinite(window) else 0.0
    return _total(spans, t) - earlier


def _corners(spans, window: float) -> list[float]:
    points = {p for span in spans for p in span}
    if math.isfinite(window):
        points |= {p + window for p in points}
    return sorted(points)


def _most_in_window(spans, window: float) -> float:
    """The most time inside the spans in any one window."""
    return max((_in_window(spans, window, p) for p in _corners(spans, window)),
               default=0.0)


def _when_reached(spans, window: float, amount: float) -> float | None:
    """The first moment the time in a window comes up to `amount`."""
    if not spans:
        return None
    if amount <= 0.0:
        return spans[0][0]
    corners = _corners(spans, window)
    last, before = corners[0], 0.0
    for corner in corners[1:]:
        now = _in_window(spans, window, corner)
        if before < amount <= now:
            return last + (amount - before) / (now - before) * (corner - last)
        last, before = corner, now
    return None


def _reached(spans, window: float, amount: float) -> tuple[tuple[float, float], ...]:
    """Each stretch over which the time in a window is `amount` or more.

    The time in a window changes in straight lines between the corners, so
    each stretch starts and ends where a line crosses `amount`. A stretch
    still open after the last corner ends at infinity.
    """
    if not spans:
        return ()
    corners = _corners(spans, window)
    times = [_in_window(spans, window, corner) for corner in corners]
    found, began = [], None
    for c0, c1, v0, v1 in zip(corners, corners[1:], times, times[1:],
                              strict=False):
        if began is None and v0 < amount <= v1:
            began = c0 + (amount - v0) / (v1 - v0) * (c1 - c0)
        elif began is None and amount <= v0:
            began = c0
        if began is not None and v1 < amount:
            found.append((began, c0 + (v0 - amount) / (v0 - v1) * (c1 - c0)))
            began = None
    if began is not None:
        found.append((began, math.inf))
    return tuple(found)


def _within(stretches, spans) -> tuple[tuple[float, float], ...]:
    """The parts of `stretches` that fall inside `spans`."""
    found = []
    for a, b in stretches:
        for start, end in spans:
            low, high = max(a, start), min(b, end)
            if low < high:
                found.append((low, high))
    return tuple(sorted(found))


def _merged(stretches) -> tuple[tuple[float, float], ...]:
    """The same stretches sorted, with any that overlap or touch made one."""
    merged: list[tuple[float, float]] = []
    for start, end in sorted(stretches):
        if merged and start <= merged[-1][1] + 1e-12:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return tuple(merged)


def _mean_between(trace: Trace, start: float, end: float) -> float | None:
    values = [v for t, v in zip(trace.times, trace.values, strict=True)
              if start - 1e-12 <= t <= end + 1e-12 and v == v]
    return sum(values) / len(values) if values else None


def _masked(trace: Trace, stretches) -> Trace:
    """The same trace with not-a-number inside each stretch."""
    values = [float("nan") if any(a - 1e-12 <= t <= b + 1e-12
                                  for a, b in stretches) else v
              for t, v in zip(trace.times, trace.values, strict=True)]
    return Trace(list(trace.times), values)


def _seen(trace: Trace) -> list[float]:
    return [v for v in trace.values if v == v]


def _joined(spans, gap: float) -> list[tuple[float, float]]:
    """The same stretches, with any two less than `gap` apart made one."""
    joined: list[tuple[float, float]] = []
    for start, end in spans:
        if joined and start - joined[-1][1] < gap - 1e-12:
            joined[-1] = (joined[-1][0], end)
        else:
            joined.append((start, end))
    return joined


def _seconds(value: float) -> str:
    return f"{value:.3f} s"


def _percent(value: float) -> str:
    return f"{100.0 * value:.1f}%"


def _sized(size: float, when: float, unit: str, places: int) -> str:
    """A size and the moment it was seen, leaving the moment out for nothing."""
    words = f"{size:.{places}f} {unit}"
    return words if float(f"{size:.{places}f}") == 0.0 else (
        f"{words}, at {when:.3f} s")


# ---------------------------------------------------------------- the tables

def row_limits(low: Trace, high: Trace, table: Table, *, window: float,
               margin: float) -> tuple[Limit, ...]:
    """Time in each row of a table that carries a time, as a Limit.

    Rows above the row printed "Continuous" are counted on `high` and rows
    below it on `low`. A row that allows more time than the window is
    counted over the whole record.
    """
    base = next(i for i, row in enumerate(table.rows)
                if row.minimum_time == CONTINUOUS)
    found = []
    for i, row in enumerate(table.rows):
        if i == base:
            continue
        side, trace = ("high", high) if i < base else ("low", low)
        spans = _spans(trace, lambda v, row=row: v == v and row.contains(v))
        if side == "high":
            past = _spans(trace, lambda v, row=row: v == v and (
                v >= row.low if row.inclusive_low else v > row.low))
        else:
            past = _spans(trace, lambda v, row=row: v == v and (
                v <= row.high if row.inclusive_high else v < row.high))
        beyond = _total(past, math.inf)
        if row.minimum_time is NOT_REQUIRED:
            # The plant is free for as long as voltage is in this row.
            first = spans[0][0] if spans else None
            found.append(Limit(row.printed, row.region, side,
                               _total(spans, math.inf), beyond, 0.0, 0.0,
                               first, first, tuple(spans), tuple(spans)))
            continue
        allowed = row.minimum_time
        span = window if allowed <= window else math.inf
        found.append(Limit(
            row.printed, row.region, side, _most_in_window(spans, span), beyond,
            allowed, span, _when_reached(spans, span, allowed - margin),
            _when_reached(spans, span, allowed + margin),
            _within(_reached(spans, span, allowed - margin), spans),
            _within(_reached(spans, span, allowed + margin), spans)))
    return tuple(found)


def _closest(rows: Sequence[Limit]) -> Limit:
    """The row that used the largest share of its allowance."""
    def share(row: Limit) -> float:
        if row.allowed:
            return row.measured / row.allowed
        return math.inf if row.measured else 0.0
    return max(rows, key=share)


def _first(times) -> float | None:
    known = [t for t in times if t is not None]
    return min(known) if known else None


# ------------------------------------------------------------------ measuring

def measure(recording: rec.Recording, *, voltages: Sequence[str],
            nominal_kv: float, basis: str, frequency_cycles: int,
            currents: Sequence[str] | None = None, current_sign: float = 1.0,
            at_frequency: float | None = None) -> Quantities:
    """Work out from one record everything the grading uses.

    `voltages` are the three phase-to-neutral voltage channels in the order
    A, B, C and `currents` the three line currents in the same order. With
    no currents, the clauses about Real Power and current cannot be judged.
    """
    low, high = rec.voltage_per_unit(
        recording, channels=voltages, nominal_kv=nominal_kv, basis=basis,
        at_frequency=at_frequency)
    sets = [rec.phasors(recording, name, at_frequency=at_frequency)
            for name in voltages]
    turning = rec.positive_sequence(*sets)
    if len({rec.volts(recording, name) for name in voltages}) != 1:
        raise ValueError("the three voltage channels are not in one unit")
    base = nominal_kv * 1e3 / math.sqrt(3.0) / rec.volts(recording, voltages[0])
    sequence = rec.per_unit(rec.rms(turning), base)
    try:
        frequency = rec.frequency(turning, cycles=frequency_cycles)
    except ValueError:
        frequency = None
    power = current_low = current_high = None
    if currents:
        power = rec.real_power(recording, voltages=voltages, currents=currents,
                               sign=current_sign)
        each = []
        for name in currents:
            kiloamps = rec.amps(recording, name) / 1e3
            size = rec.rms(rec.phasors(recording, name, at_frequency=at_frequency))
            each.append(Trace(list(size.times), [v * kiloamps for v in size.values]))
        current_low, current_high = rec.lowest(each), rec.highest(each)
    described = [("Record", recording.name + (f", {recording.device}"
                                              if recording.device else ""))]
    if recording.start is not None:
        described.append(("First sample", recording.start.isoformat(sep=" ")))
    if recording.sample_rate is not None:
        rate = f"{recording.sample_rate:g} samples a second"
    else:
        rate = (f"an average of {rec.average_rate(recording.times):g} samples a "
                "second, with uneven steps")
    described.append(("Length", f"{recording.duration:.3f} s at {rate}"))
    return Quantities(
        low=low, high=high, sequence=sequence, frequency=frequency,
        frequency_cycles=frequency_cycles, angle=rec.angle_degrees(turning),
        power=power, current_low=current_low, current_high=current_high,
        nominal_frequency=recording.nominal_frequency,
        described=tuple(described))


# -------------------------------------------------------------------- grading

@dataclass(frozen=True)
class _Seen:
    """Everything worked out once and used by more than one clause."""

    cycle: float
    end: float
    deviations: tuple[tuple[float, float], ...]
    still_outside: bool
    voltage_rows: tuple[Limit, ...]
    frequency: Trace | None
    frequency_rows: tuple[Limit, ...]
    excursions: tuple[tuple[float, float], ...]
    rocof: float | None
    rocof_when: float | None
    rocof_over_at: float | None
    event_start: float | None
    level: float | None
    before: float | None
    before_span: float
    before_range: tuple[float, float] | None
    at_end: float | None
    current_before: float | None
    stopped_at: float | None
    blocked: tuple[tuple[float, float], ...]
    # Each stretch over which ride-through could have stopped being
    # required, and each over which it certainly had. An end of infinity
    # means the stretch lasts to the end of the record.
    release_possible: tuple[tuple[float, float], ...] = ()
    release_certain: tuple[tuple[float, float], ...] = ()
    release_through: tuple[str, ...] = ()


def _restored(power: float, level: float, tolerance: float) -> bool:
    """Whether power is back to its level, on the side the level is on."""
    toward = 1.0 if level >= 0 else -1.0
    return power * toward >= abs(level) * (1.0 - tolerance) - 1e-12


def _look(q: Quantities, facts: Facts) -> _Seen:
    cycle = 1.0 / q.nominal_frequency
    end = q.low.times[-1]
    table = facts.table
    # A one-cycle reading cannot separate two stretches less than one cycle
    # apart, and a phase angle change can split one deviation that way.
    deviations = tuple(_joined(rec.deviations(q.low, q.high, table), cycle))
    still_outside = (table.region(q.low.values[-1]) != CONTINUOUS_REGION
                     or table.region(q.high.values[-1]) != CONTINUOUS_REGION)
    voltage_rows = row_limits(q.low, q.high, table, margin=cycle,
                              window=PRC029_VOLTAGE_WINDOW_SECONDS)

    frequency, frequency_rows, excursions = None, (), ()
    rocof = rocof_when = rocof_over_at = None
    if q.frequency is not None and q.frequency_cycles:
        settle = (q.frequency_cycles + 1) * cycle
        frequency = _masked(q.frequency, [(s - cycle, e + settle)
                                          for s, e in deviations])
        frequency_rows = row_limits(frequency, frequency,
                                    PRC029_TABLE_3_FREQUENCY, margin=settle,
                                    window=PRC029_FREQUENCY_WINDOW_SECONDS)
        steady = PRC029_TABLE_3_FREQUENCY
        excursions = tuple(_spans(
            frequency,
            lambda f: f == f and steady.minimum_time(f) != CONTINUOUS))
        if facts.rocof_period is not None:
            try:
                rate = rec.rate_of_change(q.frequency, period=facts.rocof_period)
            except ValueError:
                rate = None
            if rate is not None:
                rate = _masked(rate, [(s - cycle, e + settle + facts.rocof_period)
                                      for s, e in deviations])
                pairs = [(abs(v), t) for t, v in zip(rate.times, rate.values,
                                                     strict=True) if v == v]
                if pairs:
                    rocof, rocof_when = max(pairs, key=lambda pair: pair[0])
                    rocof_over_at = _first(
                        t for size, t in pairs
                        if size > PRC029_ROCOF_HZ_PER_SECOND + 1e-9)

    event_start = _first([deviations[0][0] if deviations else None,
                          excursions[0][0] if excursions else None])
    before = current_before = at_end = level = before_range = None
    before_span = 0.0
    if q.power is not None:
        # The last value. In a measured record that is already the average
        # over the final cycle.
        at_end = q.power.values[-1]
        if event_start is not None:
            quiet = event_start - cycle
            before_span = max(0.0, quiet - q.power.times[0])
            if before_span >= cycle - 1e-9:
                before = _mean_between(q.power, q.power.times[0], quiet)
                early_on = [p for t, p in zip(q.power.times, q.power.values,
                                              strict=True) if t <= quiet + 1e-12]
                before_range = (min(early_on), max(early_on))
        level = before
        if before is not None and facts.post_event_level_mw is not None:
            level = facts.post_event_level_mw
    stopped_at, blocked = None, ()
    if q.current_high is not None and event_start is not None:
        quiet = event_start - cycle
        if quiet - q.current_high.times[0] >= cycle - 1e-9:
            current_before = _mean_between(q.current_high,
                                           q.current_high.times[0], quiet)
        if current_before and facts.no_current_below is not None:
            floor = current_before * facts.no_current_below
            blocked = tuple(
                span for span in _spans(q.current_high, lambda v: v < floor)
                if span[1] > event_start - cycle)
            if blocked and blocked[-1][1] >= end - 1e-9 and (
                    q.current_high.values[-1] < floor):
                stopped_at = blocked[-1][0]
    # When ride-through was not required, if ever: while voltage is in a
    # row of Table 1 or 2 whose time inside the window being counted is
    # past its allowance, or in the row that carries no time (items 7, 8
    # and 11); while more than four deviations start inside one 10 second
    # period (item 9); while frequency is in a row of Table 3 whose time
    # inside the 10 minutes being counted is past its allowance, or in a
    # row that carries no time (Attachment 2, notes 4 and 5, and item 6);
    # and from when volts per hertz ran past the R1 allowance.
    possible = [s for row in voltage_rows for s in row.released]
    certain = [s for row in voltage_rows for s in row.surely_released]
    through = [f"row {row.row} pu" for row in voltage_rows
               if row.state != "inside"]
    starts = [start for start, _ in deviations]
    crowded = [(starts[i + PRC029_MAX_DEVIATIONS],
                starts[i] + PRC029_VOLTAGE_WINDOW_SECONDS)
               for i in range(len(starts) - PRC029_MAX_DEVIATIONS)
               if starts[i + PRC029_MAX_DEVIATIONS] - starts[i]
               <= PRC029_VOLTAGE_WINDOW_SECONDS]
    if crowded:
        possible += crowded
        certain += crowded
        through.append(f"more than {PRC029_MAX_DEVIATIONS} deviations in "
                       f"{PRC029_VOLTAGE_WINDOW_SECONDS:g} seconds")
    if any(row.state != "inside" for row in frequency_rows):
        possible += [s for row in frequency_rows for s in row.released]
        certain += [s for row in frequency_rows for s in row.surely_released]
        through.append("frequency outside its must Ride-through zone "
                       "(Attachment 1, item 6)")
    if q.frequency is not None:
        ran_out = _volts_per_hertz(q)[2]
        if ran_out is not None:
            possible.append((ran_out, math.inf))
            certain.append((ran_out, math.inf))
            through.append("volts per hertz past the R1 allowance")
    return _Seen(cycle, end, deviations, still_outside, voltage_rows, frequency,
                 frequency_rows, excursions, rocof, rocof_when, rocof_over_at,
                 event_start, level, before, before_span, before_range, at_end,
                 current_before, stopped_at, blocked, _merged(possible),
                 _merged(certain), tuple(through))


def _power_gap(q: Quantities, facts: Facts, seen: _Seen) -> str | None:
    """Why Real Power cannot be compared with its level before the event."""
    if q.power is None:
        return "the record has no current channels, so no Real Power"
    if seen.before is None:
        return ("the record holds less than one cycle of Real Power before "
                "the event, so there is no level to compare with")
    if facts.power_tolerance is None:
        return ("no power_tolerance was stated, and the standard gives no "
                "number for how close counts as restored")
    if seen.level == 0 or seen.before == 0:
        return "the plant was delivering no Real Power before the event"
    lowest, highest = seen.before_range
    if (highest - lowest) / 2.0 > STEADY_SHARE * facts.power_tolerance * abs(
            seen.before):
        return (f"Real Power before the event moved between {lowest:.1f} and "
                f"{highest:.1f} MW, which is not steady to within half the "
                "stated tolerance, so it gives no level to compare with")
    return None


def _share(seen: _Seen, power: float) -> str:
    return f"{_percent(power / seen.level)} of {seen.level:.1f} MW"


def _controller(q: Quantities, facts: Facts, seen: _Seen, start: float,
                end: float, where: str) -> str | None:
    """Why Real Power short of its level between `start` and `end` may be
    the primary frequency controller's doing. None where the record rules
    that out.

    Footnotes 5 and 8 except Real Power during a frequency excursion and
    the standard does not say where one starts, so the dead band is stated.
    A plant that has stopped is not following its frequency controller.
    """
    if seen.stopped_at is not None:
        return None
    if facts.frequency_dead_band is None:
        return ("No frequency_dead_band was stated. Footnotes 5 and 8 leave "
                "Real Power to the primary frequency controller during a "
                "frequency excursion, and the standard gives no number for "
                "where one starts.")
    read = [] if seen.frequency is None else [
        f for t, f in zip(seen.frequency.times, seen.frequency.values,
                          strict=True)
        if start - 1e-12 <= t <= end + 1e-12 and f == f]
    if not read:
        return (f"Frequency was not measured {where}, so a frequency "
                "excursion cannot be ruled out (footnotes 5 and 8).")
    furthest = max(read, key=lambda f: abs(f - q.nominal_frequency))
    if abs(furthest - q.nominal_frequency) > facts.frequency_dead_band + 1e-9:
        return (f"Frequency read {furthest:.3f} Hz {where}, further from "
                f"nominal than the stated dead band of "
                f"{facts.frequency_dead_band:g} Hz. Footnotes 5 and 8 leave "
                "Real Power to the primary frequency controller during a "
                "frequency excursion.")
    return None


_EITHER_FIRST = (f"Below {PRC029_PRIORITY_BELOW_PU:g} pu, R2.1.3 has a plant "
                 "that cannot deliver both Real and Reactive Power put one "
                 "of them first. The record does not show the plant's limits.")


def _either_first(q: Quantities, seen: _Seen, t: float) -> float | None:
    """The lowest phase voltage at t, where it is under the level below
    which R2.1.3 has a plant choose between Real and Reactive Power.

    None at or above that level, and None for a plant that has stopped,
    which is not choosing between the two.
    """
    if seen.stopped_at is not None:
        return None
    voltage = _at(q.low, t)
    return voltage if voltage < PRC029_PRIORITY_BELOW_PU else None


def _claim(q: Quantities, facts: Facts, *, hardware_only: bool) -> str | None:
    """A condition the owner claims that this record cannot rule out."""
    if HARDWARE_LIMITATION in facts.exceptions:
        return ("You stated an accepted hardware limitation under R4, which "
                "this record cannot confirm.")
    if hardware_only:
        return None
    if FAULT_CLEARING in facts.exceptions:
        return ("You stated that the plant had to disconnect to clear a "
                "fault, which this record cannot confirm.")
    if NON_FAULT_SWITCHING in facts.exceptions:
        jump = _largest_jump(q, facts)
        if jump is None:
            return ("You stated a non-fault switching event, and no "
                    "angle_period was stated, so the phase angle change was "
                    "not measured.")
        if jump[0] > PRC029_PHASE_JUMP_DEGREES:
            return (f"You stated a non-fault switching event, and the record "
                    f"shows a positive sequence phase angle change of "
                    f"{jump[0]:.1f} degrees, more than "
                    f"{PRC029_PHASE_JUMP_DEGREES:g}. Whether a non-fault "
                    "switching event caused it needs the transmission "
                    "entity's documentation (M1).")
    return None


def _with_claims(found: Finding, q: Quantities, facts: Facts) -> Finding:
    """Turn not met into cannot be judged where a claimed condition stands.

    R1 handles its own conditions. A plant those conditions freed to
    disconnect is not asked to hold or restore Real Power or to restart, so
    they reach R2.1.1, R2.3.1 and R2.5. R2 and R3 each except a documented
    hardware limitation under R4, so that one reaches R3 as well.
    """
    if found.outcome != NOT_MET or found.clause not in (
            "R2.1.1", "R2.3.1", "R2.5", "R3"):
        return found
    claim = _claim(q, facts, hardware_only=found.clause == "R3")
    if claim is None:
        return found
    note = f"{found.note} On the record alone this would be not met. {claim}"
    return replace(found, outcome=CANNOT_JUDGE, note=note.strip())


def _judge_stop(stopped_at: float | None,
                possible: Sequence[tuple[float, float]],
                certain: Sequence[tuple[float, float]],
                margin: float) -> tuple[str, str]:
    """A plant that did not keep operating, against when it was allowed to stop.

    `possible` holds each stretch over which ride-through could have stopped
    being required and `certain` each over which it certainly had, sorted.
    The stop itself is read give or take `margin`. It is met only if the
    whole of that lies inside a certain stretch, and not met only if none
    of it touches a possible one.
    """
    if not possible:
        return NOT_MET, ("Ride-through was required for the whole record, and "
                         "the plant, or part of it, did not keep operating.")
    if stopped_at is None:
        return CANNOT_JUDGE, (
            f"Ride-through stopped being required at about {possible[0][0]:.3f} "
            "s. The record does not show one moment at which the plant "
            "stopped, so the two cannot be put in order.")
    low, high = stopped_at - margin, stopped_at + margin
    for start, end in certain:
        if start < low and high < end:
            return MET, (f"The plant stopped exchanging current at "
                         f"{stopped_at:.3f} s, after ride-through stopped "
                         f"being required at {start:.3f} s.")
    if not any(start <= high and low <= end for start, end in possible):
        over = [(start, end) for start, end in possible if end < low]
        if not over:
            return NOT_MET, (
                f"The plant stopped exchanging current at {stopped_at:.3f} s, "
                f"before ride-through stopped being required at "
                f"{possible[0][0]:.3f} s.")
        start, end = over[-1]
        return NOT_MET, (
            f"The plant stopped exchanging current at {stopped_at:.3f} s. "
            f"Ride-through stopped being required at {start:.3f} s and was "
            f"required again from {end:.3f} s, before the plant stopped.")
    if any(start < low <= end < math.inf for start, end in possible):
        return CANNOT_JUDGE, (
            f"The plant stopped exchanging current at {stopped_at:.3f} s, too "
            "close to the moment ride-through was required again to put the "
            "two in order.")
    return CANNOT_JUDGE, (
        f"The plant stopped exchanging current at {stopped_at:.3f} s, too close "
        "to the moment ride-through stopped being required to put the two in "
        "order.")


def _volts_per_hertz(q: Quantities) -> tuple[float, float, float | None, float]:
    """Longest unbroken time above each volts per hertz level, the first
    moment either allowance ran out, and the highest value seen."""
    ratio = Trace(list(q.frequency.times),
                  [_at(q.high, t) / (f / q.nominal_frequency) if f > 0
                   else float("nan")
                   for t, f in zip(q.frequency.times, q.frequency.values,
                                   strict=True)])
    longest, ran_out = [], []
    for level, allowed in ((PRC029_VHZ_PU, PRC029_VHZ_SECONDS),
                           (PRC029_VHZ_HIGH_PU, PRC029_VHZ_HIGH_SECONDS)):
        spans = _spans(ratio, lambda v, level=level: v > level)
        longest.append(max((b - a for a, b in spans), default=0.0))
        ran_out.append(_first(a + allowed for a, b in spans if b - a > allowed))
    return longest[0], longest[1], _first(ran_out), max(_seen(ratio),
                                                        default=float("nan"))


def _largest_jump(q: Quantities, facts: Facts) -> tuple[float, float] | None:
    if q.angle is None or facts.angle_period is None:
        return None
    try:
        jump = rec.angle_jump(q.angle, period=facts.angle_period)
    except ValueError:
        return None
    sizes = [(abs(v), t) for t, v in zip(jump.times, jump.values, strict=True)]
    return max(sizes, key=lambda pair: pair[0])


def _conditions(q: Quantities, facts: Facts) -> tuple[Condition, ...]:
    """The four conditions in R1, in the order the standard lists them."""
    found = []
    for name, rule in (
            (FAULT_CLEARING, "R1, first condition (page 2): the plant needed "
                             "to electrically disconnect in order to clear a "
                             "fault."),
            (HARDWARE_LIMITATION, "R1, second condition (page 2): voltage went "
                                  "outside an accepted hardware limitation "
                                  "under R4.")):
        claimed = name in facts.exceptions
        found.append(Condition(
            name, CANNOT_JUDGE if claimed else NO,
            "Claimed." if claimed else "Not claimed.", rule,
            "A recorder file cannot confirm this." if claimed else ""))

    rule = ("R1, third condition (page 2): a positive sequence voltage phase "
            f"angle change of more than {PRC029_PHASE_JUMP_DEGREES:g} "
            "electrical degrees, initiated by a non-fault switching event.")
    claimed = ("Claimed. " if NON_FAULT_SWITCHING in facts.exceptions
               else "Not claimed. ")
    jump = _largest_jump(q, facts)
    if jump is None:
        found.append(Condition(
            NON_FAULT_SWITCHING, CANNOT_JUDGE, claimed + "Not measured.", rule,
            "State angle_period to have the change measured."))
    elif jump[0] > PRC029_PHASE_JUMP_DEGREES:
        found.append(Condition(
            NON_FAULT_SWITCHING, CANNOT_JUDGE,
            f"{claimed}Largest change {_sized(jump[0], jump[1], 'degrees', 1)}, "
            f"taken over {_seconds(facts.angle_period)}.", rule,
            "The size is above the threshold. What started the change is not "
            "in the record, and the condition covers only a non-fault "
            "switching event."))
    else:
        found.append(Condition(
            NON_FAULT_SWITCHING, NO,
            f"{claimed}Largest change {_sized(jump[0], jump[1], 'degrees', 1)}, "
            f"taken over {_seconds(facts.angle_period)}.", rule,
            "The size is not above the threshold."))

    rule = (f"R1, fourth condition (page 2): volts per hertz above "
            f"{PRC029_VHZ_PU:g} per unit for longer than "
            f"{PRC029_VHZ_SECONDS:g} seconds, or above {PRC029_VHZ_HIGH_PU:g} "
            f"per unit for longer than {PRC029_VHZ_HIGH_SECONDS:g} seconds.")
    if q.frequency is None:
        found.append(Condition("volts per hertz", CANNOT_JUDGE, "Not measured.",
                               rule, "The record is too short to measure "
                                     "frequency."))
    else:
        first, second, ran_out, top = _volts_per_hertz(q)
        found.append(Condition(
            "volts per hertz", NO if ran_out is None else YES,
            f"Highest {top:.3f} per unit. Longest unbroken time above "
            f"{PRC029_VHZ_PU:g}: {_seconds(first)}. Above "
            f"{PRC029_VHZ_HIGH_PU:g}: {_seconds(second)}.", rule,
            "" if ran_out is None else
            f"The allowance ran out at {ran_out:.3f} s."))
    return tuple(found)


def _ended_by(seen: _Seen) -> str:
    if not seen.release_through:
        return ""
    return " What ended the requirement: " + ", ".join(seen.release_through) + "."


def _released(q: Quantities, facts: Facts, seen: _Seen) -> tuple[str, str] | None:
    """For a clause about Real Power after the event: what to report when
    Real Power is not back and the plant had been allowed to stop.

    None means the clause is judged in the ordinary way.
    """
    if not seen.release_possible or _restored(seen.at_end, seen.level,
                                              facts.power_tolerance):
        return None
    outcome, words = _judge_stop(seen.stopped_at, seen.release_possible,
                                 seen.release_certain, seen.cycle)
    if outcome == NOT_MET:
        return None
    return (NOT_TESTED if outcome == MET else CANNOT_JUDGE,
            words + _ended_by(seen))


def _r1(q: Quantities, facts: Facts, seen: _Seen) -> Finding:
    rule = ("R1 (page 2): ride through inside the must Ride-through zone of "
            "Attachment 1, except under four conditions.")
    clause, title = "R1", "Voltage ride-through"
    if not seen.deviations:
        return Finding(clause, title, NOT_TESTED,
                       "Voltage stayed in the continuous operation region.", rule)
    worst = _closest(seen.voltage_rows)
    count = len(seen.deviations)
    zone = (f"{count} deviation{'' if count == 1 else 's'}. Row that used most "
            f"of its time: {worst.row} pu, {_seconds(worst.measured)} against "
            f"{_seconds(worst.allowed)}.")
    if seen.still_outside:
        return Finding(clause, title, CANNOT_JUDGE, zone, rule,
                       "The record ends while voltage is still outside the "
                       "continuous operation region.")
    gap = _power_gap(q, facts, seen)
    if gap:
        return Finding(clause, title, CANNOT_JUDGE, zone, rule,
                       f"Whether the plant kept operating is not known: {gap}.")
    measured = (f"{zone} Real Power at the end of the record: "
                f"{_share(seen, seen.at_end)}.")
    if _restored(seen.at_end, seen.level, facts.power_tolerance):
        return Finding(clause, title, MET, measured, rule,
                       "The plant kept operating: Real Power is back to its "
                       "level from before the event.")
    back = seen.deviations[-1][1]
    if seen.end < back + facts.restoration_seconds + seen.cycle:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       "Real Power is not back yet, and the record ends before "
                       "the time R2.5 allows for it has passed.")
    outcome, words = _judge_stop(seen.stopped_at, seen.release_possible,
                                 seen.release_certain, seen.cycle)
    if outcome == MET:
        return Finding(clause, title, MET, measured, rule,
                       words + _ended_by(seen))
    controller = _controller(q, facts, seen, back, seen.end, "after the event")
    if controller:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       "Real Power is not back. " + controller)
    voltage = _either_first(q, seen, seen.end)
    if voltage is not None:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       f"Real Power is not back, but the lowest phase voltage "
                       f"at the end of the record is {voltage:.3f} pu. "
                       + _EITHER_FIRST)
    if facts.available_power_fell:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       "Real Power is not back, and you stated that available "
                       "Real Power fell during the event.")
    for name, claim in ((FAULT_CLEARING, "the plant had to disconnect to "
                                         "clear a fault"),
                        (HARDWARE_LIMITATION, "an accepted hardware limitation "
                                              "under R4 applies")):
        if name in facts.exceptions:
            return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                           f"Real Power is not back. You stated that {claim}, "
                           "which this record cannot confirm.")
    note = ""
    if NON_FAULT_SWITCHING in facts.exceptions:
        jump = _largest_jump(q, facts)
        if jump is None:
            return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                           "Real Power is not back. You stated a non-fault "
                           "switching event, and no angle_period was stated, "
                           "so the phase angle change was not measured.")
        if jump[0] > PRC029_PHASE_JUMP_DEGREES:
            return Finding(
                clause, title, CANNOT_JUDGE, measured, rule,
                f"Real Power is not back. The record shows a positive sequence "
                f"phase angle change of {jump[0]:.1f} degrees, more than "
                f"{PRC029_PHASE_JUMP_DEGREES:g}. Whether a non-fault switching "
                "event caused it needs the transmission entity's documentation "
                "(M1).")
        note = (f" You stated a non-fault switching event, but the largest "
                f"phase angle change in the record is {jump[0]:.1f} degrees, "
                f"which is not more than {PRC029_PHASE_JUMP_DEGREES:g}.")

    return Finding(clause, title, outcome, measured, rule,
                   words + _ended_by(seen) + note)


def _r211(q: Quantities, facts: Facts, seen: _Seen) -> Finding:
    clause, title = "R2.1.1", "Real Power while voltage is normal"
    rule = ("R2.1.1 (page 3): while voltage is in the continuous operation "
            "region, keep delivering the pre-disturbance Real Power or the "
            "available Real Power, whichever is less.")
    if not seen.deviations:
        return Finding(clause, title, NOT_TESTED,
                       "Voltage stayed in the continuous operation region.", rule,
                       "This tool takes a disturbance to start where voltage "
                       "leaves that region, so there is no before and after.")
    gap = _power_gap(q, facts, seen)
    if gap:
        return Finding(clause, title, CANNOT_JUDGE, "Not compared.", rule,
                       gap[0].upper() + gap[1:] + ".")
    released = _released(q, facts, seen)
    if released:
        return Finding(clause, title, released[0],
                       f"Real Power at the end of the record: "
                       f"{_share(seen, seen.at_end)}.", rule, released[1])
    grace = facts.restoration_seconds + seen.cycle
    closed = [(s - seen.cycle, e + grace) for s, e in seen.deviations]
    toward = 1.0 if seen.level >= 0 else -1.0
    kept = [(p * toward, t) for t, p in zip(q.power.times, q.power.values,
                                            strict=True)
            if t > seen.deviations[0][0]
            and not any(a <= t <= b for a, b in closed)]
    if not kept:
        return Finding(clause, title, CANNOT_JUDGE, "No samples to compare.", rule,
                       "After each deviation the record ends before the time "
                       "R2.5 allows for Real Power to come back.")
    lowest, when = min(kept)
    measured = (f"Lowest Real Power after the time allowed to restore it: "
                f"{_share(seen, lowest * toward)}, at {when:.3f} s.")
    if _restored(lowest * toward, seen.level, facts.power_tolerance):
        return Finding(clause, title, MET, measured, rule)
    firm = [(p, t) for p, t in kept if _either_first(q, seen, t) is None]
    if not firm or _restored(min(firm)[0] * toward, seen.level,
                             facts.power_tolerance):
        return Finding(clause, title, CANNOT_JUDGE,
                       f"{measured} The lowest phase voltage then was "
                       f"{_at(q.low, when):.3f} pu.", rule,
                       "Real Power fell short only while the lowest phase "
                       f"voltage was under {PRC029_PRIORITY_BELOW_PU:g} pu. "
                       + _EITHER_FIRST)
    if len(firm) < len(kept):
        lowest, when = min(firm)
        measured = (f"Lowest Real Power after the time allowed to restore it, "
                    f"with the lowest phase voltage at "
                    f"{PRC029_PRIORITY_BELOW_PU:g} pu or more: "
                    f"{_share(seen, lowest * toward)}, at {when:.3f} s.")
    controller = _controller(q, facts, seen, when - seen.cycle,
                             when + seen.cycle, "at that moment")
    if controller:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule, controller)
    if facts.available_power_fell:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       "You stated that available Real Power fell.")
    return Finding(clause, title, NOT_MET, measured, rule)


def _r2_current(q: Quantities, facts: Facts, seen: _Seen) -> Finding:
    clause, title = "R2.1.2, R2.1.3, R2.2", "Reactive Power and current"
    rule = ("R2.1.2, R2.1.3 and R2.2 (page 3): Reactive Power up to its limit, "
            "priority between Real and Reactive Power, and current up to the "
            "maximum capability in the mandatory operation region.")
    if not seen.deviations:
        return Finding(clause, title, NOT_TESTED,
                       "Voltage stayed in the continuous operation region.", rule)
    note = ("These need the plant's Reactive Power limit, controller settings "
            "and current capability, which are not in a recorder file.")
    if q.current_high is None:
        return Finding(clause, title, CANNOT_JUDGE, "No current channels.", rule,
                       note)
    table = facts.table
    held = _spans(q.low, lambda v: table.region(v) == MANDATORY) + _spans(
        q.high, lambda v: table.region(v) == MANDATORY)
    inside = [(lo, hi) for t, lo, hi in zip(q.current_low.times,
                                            q.current_low.values,
                                            q.current_high.values, strict=True)
              if any(a + seen.cycle <= t < b for a, b in held)]
    if not inside:
        return Finding(clause, title, CANNOT_JUDGE,
                       "Voltage was not in the mandatory operation region for "
                       "a full cycle.", rule, note)
    measured = (f"Phase current in the mandatory operation region: "
                f"{min(lo for lo, _ in inside):.3f} to "
                f"{max(hi for _, hi in inside):.3f} kA.")
    if seen.current_before:
        measured += f" Before the event: {seen.current_before:.3f} kA."
    if facts.no_current_below is not None and seen.current_before:
        floor = seen.current_before * facts.no_current_below
        none = sum(1 for _, hi in inside if hi < floor)
        if none:
            step = q.current_high.times[1] - q.current_high.times[0]
            measured += (f" No current on any phase for {_seconds(none * step)} "
                         "of that time.")
    return Finding(clause, title, CANNOT_JUDGE, measured, rule, note)


def _r231(q: Quantities, facts: Facts, seen: _Seen) -> Finding:
    clause, title = "R2.3.1", "Restart after current blocking"
    rule = (f"R2.3.1 (page 4): after current blocking, restart current "
            f"exchange within {PRC029_RESTART_CYCLES} cycles of positive "
            "sequence voltage returning to a continuous or mandatory "
            "operation region.")
    table = facts.table
    permissive = _spans(q.low, lambda v: table.region(v) == PERMISSIVE)
    if not permissive:
        return Finding(clause, title, NOT_TESTED,
                       "Voltage did not enter the permissive operation region.",
                       rule)
    if q.current_high is None or q.sequence is None:
        return Finding(clause, title, CANNOT_JUDGE, "No current channels.", rule)
    if seen.current_before is None or facts.no_current_below is None:
        return Finding(clause, title, CANNOT_JUDGE, "Not compared.", rule,
                       "No no_current_below was stated, or the record holds "
                       "less than one cycle of current before the event. The "
                       "standard gives no number for what counts as no current.")
    allowed = PRC029_RESTART_CYCLES * seen.cycle
    floor = seen.current_before * facts.no_current_below
    order = (NOT_MET, CANNOT_JUDGE, MET)
    worst = None
    for start, end in seen.blocked:
        during = [span for span in permissive if span[0] < end and span[1] > start]
        if not during:
            continue
        began = max((s for s, _ in seen.deviations if s <= during[0][0] + 1e-9),
                    default=during[0][0])
        if start < began - seen.cycle:
            result = (CANNOT_JUDGE,
                      f"Current was already under the stated floor at "
                      f"{start:.3f} s, before this voltage deviation started "
                      f"at {began:.3f} s.",
                      "R2 is about what the plant does during a voltage "
                      "excursion. What stopped the current before this one is "
                      "not in the record.")
            if worst is None or order.index(result[0]) < order.index(worst[0]):
                worst = result
            continue
        back = next(
            (t for t, v, lo in zip(q.sequence.times, q.sequence.values,
                                   q.low.values, strict=True)
             if t >= during[0][0] and table.region(lo) != PERMISSIVE
             and table.region(v) in (MANDATORY, CONTINUOUS_REGION)), None)
        if back is None:
            result = (CANNOT_JUDGE,
                      "Voltage did not come back within the record.", "")
        elif end >= seen.end - 1e-9 and q.current_high.values[-1] < floor:
            waited = seen.end - back
            result = (NOT_MET if waited > allowed + seen.cycle else CANNOT_JUDGE,
                      f"Voltage came back at {back:.3f} s. Current had not "
                      f"restarted {waited * q.nominal_frequency:.1f} cycles "
                      "later, when the record ends.", "")
        elif end <= back:
            result = (MET, f"Current restarted at {end:.3f} s, before voltage "
                           f"came back at {back:.3f} s.", "")
        else:
            delay = end - back
            if delay <= allowed - seen.cycle:
                outcome, note = MET, ""
            elif delay > allowed + seen.cycle:
                outcome, note = NOT_MET, ""
            else:
                outcome, note = CANNOT_JUDGE, "Within one cycle of the limit."
            result = (outcome,
                      f"Voltage came back at {back:.3f} s and current restarted "
                      f"at {end:.3f} s, {delay * q.nominal_frequency:.1f} cycles "
                      "later.", note)
        if worst is None or order.index(result[0]) < order.index(worst[0]):
            worst = result
    if worst is None:
        return Finding(clause, title, NOT_TESTED,
                       "Current did not fall below the stated floor while "
                       "voltage was in the permissive operation region.", rule)
    return Finding(clause, title, worst[0], worst[1], rule, worst[2])


def _r24(q: Quantities, facts: Facts, seen: _Seen) -> Finding:
    clause, title = "R2.4", "High voltage on recovery"
    rule = ("R2.4 (page 4): the plant shall not itself cause voltage to exceed "
            "the high voltage thresholds and time durations as voltage "
            "recovers.")
    table = facts.table
    base = next(row for row in table.rows if row.minimum_time == CONTINUOUS)
    sagged = _spans(q.low, lambda v: v < base.low)
    if not sagged:
        return Finding(clause, title, NOT_TESTED,
                       "Voltage did not fall below the continuous operation "
                       "region.", rule)
    recovered = sagged[0][1]
    later = [(t, v) for t, v in zip(q.high.times, q.high.values, strict=True)
             if t >= recovered]
    if recovered >= seen.end - 1e-9 or len(later) < 2:
        return Finding(clause, title, CANNOT_JUDGE,
                       "Voltage had not recovered when the record ends.", rule)
    after = Trace([t for t, _ in later], [v for _, v in later])
    rows = [row for row in row_limits(after, after, table, margin=seen.cycle,
                                      window=PRC029_VOLTAGE_WINDOW_SECONDS)
            if row.side == "high"]
    measured = (f"Highest voltage after recovery: "
                f"{max(v for _, v in later):.3f} pu.")
    crossed = [row for row in rows if row.state != "inside"]
    if not crossed:
        return Finding(clause, title, MET, measured, rule,
                       "Voltage did not stay above a high voltage threshold "
                       "for longer than its time.")
    row = crossed[0]
    return Finding(
        clause, title, CANNOT_JUDGE,
        f"{measured} Row {row.row} pu: {_seconds(row.measured)} against "
        f"{_seconds(row.allowed)}.", rule,
        "Voltage went past a high voltage row's time, or came within one "
        "cycle of it. Whether the plant caused that is not in the record.")


def _one_return(q: Quantities, facts: Facts, seen: _Seen, back: float,
                until: float) -> tuple[str, str, str]:
    """Real Power after voltage returned at `back`, read up to `until`."""
    allowed = facts.restoration_seconds
    close = back + allowed
    tolerance = facts.power_tolerance
    reached = next((t for t, p in zip(q.power.times, q.power.values, strict=True)
                    if back <= t <= until and _restored(p, seen.level, tolerance)),
                   None)
    took = None if reached is None else reached - back
    start = f"Voltage returned at {back:.3f} s."
    decisive = close
    if took is not None and took <= allowed - seen.cycle:
        checked = decisive = min(close, until)
        measured = (f"{start} Real Power reached {_percent(1 - tolerance)} of "
                    f"its level {_seconds(took)} later")
        if _restored(_at(q.power, checked), seen.level, tolerance):
            return MET, measured + ".", ""
        outcome = NOT_MET
        measured += (f", then stood at {_share(seen, _at(q.power, checked))} "
                     f"{_seconds(checked - back)} after the return.")
        note = "Real Power reached its level and did not stay there."
    elif took is not None and took <= allowed + seen.cycle:
        return CANNOT_JUDGE, (f"{start} Real Power reached its level "
                              f"{_seconds(took)} later."), (
            "Within one cycle of the limit.")
    elif took is None and until < close + seen.cycle:
        return CANNOT_JUDGE, (f"{start} Real Power at the end of the record: "
                              f"{_share(seen, seen.at_end)}."), (
            "The record ends before the time allowed has passed.")
    else:
        late = "did not reach its level" if took is None else (
            f"reached its level {_seconds(took)} later")
        outcome, note = NOT_MET, ""
        measured = (f"{start} Real Power {late}. {_seconds(allowed)} after the "
                    f"return it stood at {_share(seen, _at(q.power, close))}.")
    controller = _controller(q, facts, seen, back, close + seen.cycle,
                             "during the recovery")
    if controller:
        return CANNOT_JUDGE, measured, controller
    if facts.available_power_fell:
        return CANNOT_JUDGE, measured, (
            "You stated that available Real Power fell.")
    voltage = _either_first(q, seen, decisive)
    if voltage is not None:
        return CANNOT_JUDGE, measured, (
            f"{_seconds(decisive - back)} after the return the lowest phase "
            f"voltage was {voltage:.3f} pu. " + _EITHER_FIRST)
    return outcome, measured, note


def _r25(q: Quantities, facts: Facts, seen: _Seen) -> Finding:
    clause, title = "R2.5", "Real Power restored"
    rule = (f"R2.5 (page 4): restore Real Power to the pre-disturbance or "
            f"available level, whichever is lesser, within "
            f"{PRC029_RECOVERY_SECONDS:g} second of voltage returning to the "
            "continuous operation region.")
    if not seen.deviations:
        return Finding(clause, title, NOT_TESTED,
                       "Voltage stayed in the continuous operation region.", rule)
    if seen.still_outside:
        return Finding(clause, title, CANNOT_JUDGE,
                       "Voltage had not returned when the record ends.", rule)
    gap = _power_gap(q, facts, seen)
    if gap:
        return Finding(clause, title, CANNOT_JUDGE, "Not compared.", rule,
                       gap[0].upper() + gap[1:] + ".")
    released = _released(q, facts, seen)
    if released:
        return Finding(clause, title, released[0],
                       f"Real Power at the end of the record: "
                       f"{_share(seen, seen.at_end)}.", rule, released[1])
    allowed = facts.restoration_seconds
    order = (NOT_MET, CANNOT_JUDGE, MET)
    worst = None
    for i, (_, back) in enumerate(seen.deviations):
        last = i == len(seen.deviations) - 1
        until = seen.end if last else seen.deviations[i + 1][0]
        if not last and until < back + allowed + seen.cycle:
            continue
        result = _one_return(q, facts, seen, back, until)
        if worst is None or order.index(result[0]) < order.index(worst[0]):
            worst = result
    note = worst[2]
    if allowed != PRC029_RECOVERY_SECONDS:
        note = (note + f" You stated {allowed:g} s as the restoration time "
                       "required of this plant.").strip()
    return Finding(clause, title, worst[0], worst[1], rule, note)


def _r3(q: Quantities, facts: Facts, seen: _Seen) -> Finding:
    clause, title = "R3", "Frequency ride-through"
    rule = (f"R3 (pages 4 and 5): ride through a frequency excursion that "
            f"stays inside the must Ride-through zone of Attachment 2 with a "
            f"rate of change of {PRC029_ROCOF_HZ_PER_SECOND:g} Hz/second or "
            "less.")
    if seen.frequency is None or not _seen(seen.frequency):
        return Finding(clause, title, CANNOT_JUDGE, "Frequency not measured.",
                       rule, "The record is too short, or all of it lies "
                             "inside the stretches left out around a fault.")
    values = _seen(seen.frequency)
    measured = (f"Frequency from {min(values):.3f} to {max(values):.3f} Hz, "
                "leaving out the fault and its clearing.")
    if seen.rocof is not None:
        measured += (" Fastest rate of change "
                     + _sized(seen.rocof, seen.rocof_when, "Hz/second", 2) + ".")
    if not seen.excursions:
        return Finding(clause, title, NOT_TESTED, measured, rule,
                       "Frequency stayed in its continuous range.")
    if seen.rocof is None:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       "No rocof_period was stated, or the record is too short "
                       "for it, so the rate of change was not measured.")
    if q.current_high is None or seen.current_before is None or (
            facts.no_current_below is None):
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       "Whether the plant kept exchanging current is not "
                       "known: the record has no current channels or less "
                       "than one cycle of them before the event, or no "
                       "no_current_below was stated.")
    if seen.stopped_at is not None:
        if seen.deviations:
            return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                           f"The plant stopped exchanging current at "
                           f"{seen.stopped_at:.3f} s. The record also holds a "
                           "voltage deviation, and which of the two the plant "
                           "stopped for is not in the record.")
        began = seen.excursions[0][0]
        margin = (q.frequency_cycles + 1) * seen.cycle
        if seen.stopped_at + margin < began:
            reading = ""
            if seen.stopped_at >= seen.frequency.times[0]:
                then = _at(seen.frequency, seen.stopped_at)
                if then == then:
                    reading = f" Frequency read {then:.3f} Hz at that moment."
            return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                           f"The plant stopped exchanging current at "
                           f"{seen.stopped_at:.3f} s, before frequency left its "
                           f"continuous range at {began:.3f} s.{reading} "
                           "Whether it stopped for the frequency event is not "
                           "in the record.")
        # Frequency frees the plant only while it is in a row of Table 3
        # whose time has run out, or in a row that carries no time
        # (Attachment 2, note 4). A rate of change past the limit frees it
        # from that moment to the end of the record.
        possible = [s for row in seen.frequency_rows for s in row.released]
        certain = [s for row in seen.frequency_rows
                   for s in row.surely_released]
        if seen.rocof_over_at is not None:
            possible.append((seen.rocof_over_at, math.inf))
            certain.append((seen.rocof_over_at, math.inf))
        outcome, words = _judge_stop(seen.stopped_at, _merged(possible),
                                     _merged(certain), margin)
        return Finding(clause, title, outcome, measured, rule, words)
    gap = _power_gap(q, facts, seen)
    if gap:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       "The plant was still exchanging current. Whether all "
                       f"of it kept operating is not known: {gap}.")
    if not _restored(seen.at_end, seen.level, facts.power_tolerance):
        return Finding(clause, title, CANNOT_JUDGE,
                       f"{measured} Real Power at the end of the record: "
                       f"{_share(seen, seen.at_end)}.", rule,
                       "The plant was still exchanging current. Real Power is "
                       "away from its level, which during a frequency "
                       "excursion can be the frequency controller acting "
                       "(footnote 5).")
    return Finding(clause, title, MET, measured, rule,
                   "The plant was still exchanging current at the end of the "
                   "record, with Real Power at its level.")


def _check(q: Quantities) -> None:
    if q.sequence is not None and list(q.sequence.times) != list(q.low.times):
        raise ValueError("sequence is not on the same time base as low")
    if (q.current_low is None) != (q.current_high is None):
        raise ValueError("give both current_low and current_high, or neither")
    if q.current_low is not None and list(q.current_low.times) != list(
            q.current_high.times):
        raise ValueError("the two current traces are not on the same time base")
    if q.frequency is not None and not q.frequency_cycles:
        raise ValueError("frequency_cycles says how the frequency was measured")


def grade_event(q: Quantities, facts: Facts) -> Report:
    """Grade measured quantities against PRC-029-2."""
    _check(q)
    seen = _look(q, facts)
    findings = [_r1(q, facts, seen), _r211(q, facts, seen),
                _r2_current(q, facts, seen), _r231(q, facts, seen),
                _r24(q, facts, seen), _r25(q, facts, seen), _r3(q, facts, seen)]
    findings = [_with_claims(found, q, facts) for found in findings]
    findings.append(Finding(
        "R4", "Hardware limitation exemptions", NOT_TESTED, "Not graded.",
        "R4 (page 5): the process for documenting a hardware limitation.",
        "A document process. A recorder file has nothing to say about it."))

    stated = [("Table", facts.table.name)]
    if q.frequency_cycles:
        stated.append(("Frequency measured over", f"{q.frequency_cycles} cycles"))
    for label, value in (("Rate of change averaged over", facts.rocof_period),
                         ("Phase angle change taken over", facts.angle_period)):
        stated.append((label, "not stated" if value is None else _seconds(value)))
    stated.append(("Real Power counts as restored within",
                   "not stated" if facts.power_tolerance is None else
                   f"{_percent(facts.power_tolerance)} of its level before "
                   "the event"))
    stated.append(("No current means below",
                   "not stated" if facts.no_current_below is None else
                   f"{_percent(facts.no_current_below)} of the current before "
                   "the event"))
    stated.append(("Frequency controller dead band",
                   "not stated" if facts.frequency_dead_band is None else
                   f"{facts.frequency_dead_band:g} Hz either side of nominal"))
    if facts.restoration_seconds != PRC029_RECOVERY_SECONDS:
        stated.append(("Restoration time required of this plant",
                       f"{facts.restoration_seconds:g} s"))
    if facts.post_event_level_mw is not None:
        stated.append(("Real Power level required after the event",
                       f"{facts.post_event_level_mw:g} MW"))
    stated.append(("Available Real Power fell during the event",
                   "yes" if facts.available_power_fell else "no"))
    stated.append(("Conditions claimed", ", ".join(facts.exceptions) or "none"))

    measured = [("Lowest phase voltage", f"{q.low.minimum():.3f} pu"),
                ("Highest phase voltage", f"{q.high.maximum():.3f} pu"),
                ("Deviations", "; ".join(f"{s:.3f} to {e:.3f} s"
                                         for s, e in seen.deviations) or "none")]
    if seen.before is not None:
        measured.append(("Real Power before the event",
                         f"{seen.before:.1f} MW, averaged over "
                         f"{_seconds(seen.before_span)}"))
    if seen.at_end is not None:
        measured.append(("Real Power at the end of the record",
                         f"{seen.at_end:.1f} MW"))
    if seen.stopped_at is not None:
        measured.append(("Current stopped at", f"{seen.stopped_at:.3f} s"))
    if seen.frequency is not None and _seen(seen.frequency):
        values = _seen(seen.frequency)
        measured.append(("Frequency outside fault periods",
                         f"{min(values):.3f} to {max(values):.3f} Hz"))
    if seen.rocof is not None:
        measured.append(("Fastest rate of change of frequency",
                         f"{seen.rocof:.2f} Hz/second"))

    cautions = (
        f"A time within one cycle ({1000.0 * seen.cycle:.1f} ms) of its limit "
        "is reported as cannot be judged, because a duration read from "
        "one-cycle RMS values can be out by that much.",
        "Voltage readings swing when frequency is away from nominal. "
        "docs/RECORDINGS.md says by how much.",
        "Errors added by the voltage and current transformers are in the "
        "record and are not corrected.",
        "This is evidence from one record. It is not a compliance "
        "determination, a root cause analysis or a simulation study.",
    )
    return Report(name=facts.name, standard=SOURCE, table=facts.table.name,
                  described=q.described, stated=tuple(stated),
                  measured=tuple(measured), voltage_rows=seen.voltage_rows,
                  frequency_rows=seen.frequency_rows, findings=tuple(findings),
                  conditions=_conditions(q, facts), cautions=cautions)


# ---------------------------------------------------------------- event files

_KEYS = {
    "name", "table", "nominal_kv", "basis", "record", "voltages", "currents",
    "current_sign", "frequency_cycles", "rocof_period_seconds",
    "angle_period_seconds", "power_tolerance_percent",
    "no_current_below_percent", "frequency_dead_band_hz",
    "available_power_fell", "restoration_seconds", "post_event_level_mw",
    "exceptions", "at_frequency",
}
_NEEDED = ("name", "table", "nominal_kv", "basis", "record", "voltages",
           "frequency_cycles")


def _fraction(raw: dict, key: str) -> float | None:
    return None if raw.get(key) is None else float(raw[key]) / 100.0


def load_event(path) -> tuple[Quantities, Facts]:
    """Read an event description in JSON, and the record it points at.

    The file states what the record cannot know. `name`, `table` ("wind"
    for Table 1, "other" for Table 2), `nominal_kv`, `basis`, `record`,
    `voltages` and `frequency_cycles` are required. docs/EVENTS.md lists
    every key. A path in `record` is taken from the folder the file is in.
    """
    path = Path(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path} does not hold a JSON object")
    unknown = sorted(set(raw) - _KEYS)
    if unknown:
        raise ValueError(f"{path} has keys this tool does not know: {unknown}")
    missing = [key for key in _NEEDED if key not in raw]
    if missing:
        raise ValueError(f"{path} is missing {missing}")
    if raw["table"] not in TABLES:
        raise ValueError(f'table is "wind" for Table 1 or "other" for Table 2, '
                         f"not {raw['table']!r}")
    source = raw["record"]
    if "comtrade" in source:
        recording = rec.read_comtrade(path.parent / source["comtrade"])
    elif "csv" in source:
        columns = source.get("columns") or [*raw["voltages"],
                                            *raw.get("currents", [])]
        recording = rec.read_csv(
            path.parent / source["csv"], time=source["time"], channels=columns,
            nominal_frequency=float(source["nominal_frequency"]),
            units=source.get("units"),
            time_scale=float(source.get("time_scale", 1.0)))
    else:
        raise ValueError('record needs "comtrade" or "csv"')
    quantities = measure(
        recording, voltages=raw["voltages"], nominal_kv=float(raw["nominal_kv"]),
        basis=raw["basis"], frequency_cycles=int(raw["frequency_cycles"]),
        currents=raw.get("currents"),
        current_sign=float(raw.get("current_sign", 1.0)),
        at_frequency=raw.get("at_frequency"))
    facts = Facts(
        name=raw["name"], table=TABLES[raw["table"]],
        rocof_period=raw.get("rocof_period_seconds"),
        angle_period=raw.get("angle_period_seconds"),
        power_tolerance=_fraction(raw, "power_tolerance_percent"),
        no_current_below=_fraction(raw, "no_current_below_percent"),
        frequency_dead_band=raw.get("frequency_dead_band_hz"),
        available_power_fell=bool(raw.get("available_power_fell", False)),
        restoration_seconds=float(raw.get("restoration_seconds",
                                          PRC029_RECOVERY_SECONDS)),
        post_event_level_mw=raw.get("post_event_level_mw"),
        exceptions=tuple(raw.get("exceptions", ())))
    return quantities, facts
