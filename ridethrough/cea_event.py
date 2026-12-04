"""Grade one recorded event against the CEA connectivity regulations.

`recording.py` turns a recorder file into voltage, frequency and power.
This module compares those with clause B2 of the Indian Central Electricity
Authority's connectivity regulations, as amended in 2019, and says for each
sub-clause one of four things:

    met                 the record shows the sub-clause was met
    not met             the record shows it was not
    cannot be judged    this record does not settle it
    not tested          this event did not call on the sub-clause

Every limit comes from `cea.py`, which is checked against the Gazette.
Where the regulations leave a choice open, the choice is either an input
you state or a reading written down in docs/CEA.md. Where they are silent,
the outcome is cannot be judged. Nothing here finds a root cause, signs off
compliance or simulates anything.

Clause B2 as amended applies to a station commissioned after 8 August
2019. For an older station, a storage plant or a plant below 33 kV the
report says why nothing was graded and gives no outcome.

The report also shows the plant's reactive power before, during and after
each dip and during each over voltage. That part is shown and not graded,
because the regulations give reactive power a priority and a direction but
no amount to measure it against.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import date
from pathlib import Path

from . import recording as rec
from .cea import (
    CEA_2019_NOTIFIED,
    CEA_2019_OLDER_RULES_UNTIL,
    CEA_2019_PUBLISHED,
    CEA_B1_ONLY_PLANTS,
    CEA_HVRT_TABLE,
    CEA_LVRT_CURVE,
    CEA_MIN_KV,
    CEA_OPERATING_HZ,
    CEA_POWER_RESTORED_SECONDS,
    CEA_POWER_RESTORED_SHARE,
    CEA_RATED_OUTPUT_HZ,
    PLANT_NAMES,
    SOURCE,
)
from .envelope import CONTINUOUS
from .event import (
    CANNOT_JUDGE,
    MET,
    NOT_MET,
    NOT_TESTED,
    Finding,
    Quantities,
    measure,
)
from .grade import Trace

STANDARD = "cea-2019"
NOMINAL_HZ = 50.0

# A dip runs while the lowest phase voltage is below the level the drawn
# curve ends at, and an over voltage while the highest phase is above the
# row printed "Continuous".
DIP_BELOW = CEA_LVRT_CURVE.ends_at
SWELL_ABOVE = next(row.high for row in CEA_HVRT_TABLE.rows
                   if row.minimum_time == CONTINUOUS)

# Real Power before the event has to hold steady to within this share of
# the 10% the regulations allow. Otherwise a later shortfall could be the
# same wander, or noise, and not the plant.
STEADY_SHARE = 0.5

# How long after a dip ends its reactive power is shown: the same time the
# proviso to B2(3) gives active power to come back.
AFTER_DIP_SECONDS = CEA_POWER_RESTORED_SECONDS


# ----------------------------------------------------------- reactive power

@dataclass(frozen=True)
class CeaQuantities(Quantities):
    """The quantities `event.measure` gives, with reactive power added.

    `reactive` is the positive sequence reactive power in megavars and
    `reactive_current` the positive sequence reactive current in kiloamps,
    both positive when the plant delivers reactive power to the grid.
    """

    reactive: Trace | None = None
    reactive_current: Trace | None = None


def reactive_power(recording: rec.Recording, *, voltages: Sequence[str],
                   currents: Sequence[str], sign: float = 1.0,
                   at_frequency: float | None = None) -> tuple[Trace, Trace]:
    """Positive sequence reactive power (MVAr) and reactive current (kA).

    `voltages` are the three phase-to-neutral voltage channels and
    `currents` the three line currents, both in the order A, B, C. Each
    channel is turned into one-cycle fundamental phasors, the three are
    turned into the positive sequence, and the reactive power is three
    times the imaginary part of the voltage times the conjugate of the
    current. The reactive current is that power over three times the
    positive sequence voltage. `sign` is -1 where the current transformers
    point into the plant, as for Real Power.
    """
    if len(voltages) != 3 or len(currents) != 3:
        raise ValueError("give the three voltage and the three current "
                         "channels, A, B, C")

    def sequence(names, scale):
        sets = [rec.phasors(recording, name, at_frequency=at_frequency)
                for name in names]
        sets = [rec.Phasors(p.times, tuple(v * scale(recording, name)
                                           for v in p.values),
                            p.frequency, p.samples_per_cycle)
                for p, name in zip(sets, names, strict=True)]
        return rec.positive_sequence(*sets)

    v1 = sequence(voltages, rec.volts)
    i1 = sequence(currents, rec.amps)
    megavars, kiloamps = [], []
    for v, i in zip(v1.values, i1.values, strict=True):
        part = (v * (sign * i).conjugate()).imag
        megavars.append(3.0 * part / 1e6)
        kiloamps.append(part / abs(v) / 1e3 if abs(v) > 0 else math.nan)
    return Trace(list(v1.times), megavars), Trace(list(v1.times), kiloamps)


# ------------------------------------------------------------------ inputs

@dataclass(frozen=True)
class CeaFacts:
    """What the record cannot know, stated by whoever runs the grading.

    `plant` is one of the kinds in `cea.PLANT_NAMES`. `no_current_below` is
    the phase current, as a fraction of the current before the event, under
    which the plant counts as exchanging no current. `voltage_restored` is
    the lowest phase voltage, per unit, at which the voltage counts as
    restored after a dip. `frequency_dead_band` is the dead band of the
    plant's frequency controller, in hertz either side of 50. The
    regulations give no number for the first two and only an upper limit
    for the third, so none of the three has a default.
    """

    name: str
    plant: str
    commissioned: date
    nominal_kv: float
    no_current_below: float | None = None
    voltage_restored: float | None = None
    frequency_dead_band: float | None = None
    available_power_fell: bool = False

    def __post_init__(self) -> None:
        if self.plant not in PLANT_NAMES:
            raise ValueError(f"plant is one of {sorted(PLANT_NAMES)}, "
                             f"not {self.plant!r}")
        if self.nominal_kv <= 0:
            raise ValueError("nominal_kv must be positive")
        if self.no_current_below is not None and not (
                0.0 < self.no_current_below < 1.0):
            raise ValueError("no_current_below is a fraction between 0 and 1")
        lowest = CEA_LVRT_CURVE.corners[0][1]
        if self.voltage_restored is not None and not (
                lowest < self.voltage_restored <= 1.0):
            raise ValueError(
                f"voltage_restored is per unit, above {lowest:g} and at "
                "most 1")
        widest = (CEA_RATED_OUTPUT_HZ[1] - CEA_RATED_OUTPUT_HZ[0]) / 2.0
        if self.frequency_dead_band is not None and not (
                0.0 < self.frequency_dead_band < widest - 1e-9):
            raise ValueError(
                "frequency_dead_band is in hertz, above 0 and below "
                f"{widest:g}, which is half the range B2(2) gives for rated "
                "output")


@dataclass(frozen=True)
class CeaReport:
    """The graded event. With `graded` false there are no findings and
    `why_not` says why."""

    name: str
    standard: str
    plant: str
    graded: bool
    why_not: str
    described: tuple[tuple[str, str], ...]
    stated: tuple[tuple[str, str], ...]
    measured: tuple[tuple[str, str], ...]
    findings: tuple[Finding, ...]
    cautions: tuple[str, ...]
    reactive: tuple[tuple[str, str, str, str], ...] = ()
    reactive_note: str = ""

    def count(self, outcome: str) -> int:
        return sum(1 for f in self.findings if f.outcome == outcome)

    def finding(self, clause: str) -> Finding:
        for found in self.findings:
            if found.clause == clause:
                return found
        raise KeyError(f"no finding for {clause!r}")


# ------------------------------------------------------- small trace helpers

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


def _joined(spans, gap: float) -> list[tuple[float, float]]:
    """The same stretches, with any two less than `gap` apart made one."""
    joined: list[tuple[float, float]] = []
    for start, end in spans:
        if joined and start - joined[-1][1] < gap - 1e-12:
            joined[-1] = (joined[-1][0], end)
        else:
            joined.append((start, end))
    return joined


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


def _first(times) -> float | None:
    known = [t for t in times if t is not None]
    return min(known) if known else None


def _listed(spans) -> str:
    return "; ".join(f"{s:.3f} to {e:.3f} s" for s, e in spans)


_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")


def _day(when: date) -> str:
    return f"{when.day} {_MONTHS[when.month - 1]} {when.year}"


# ------------------------------------------------------------- applicability

def why_not_graded(facts: CeaFacts) -> str:
    """Why clause B2 as amended in 2019 is not graded for this plant.
    Empty where it is."""
    reasons = []
    if facts.plant in CEA_B1_ONLY_PLANTS:
        reasons.append(
            "Clause B2 does not apply to an energy storage system, which "
            "complies only with clause B1 (Part II, paragraph B, proviso, "
            "page 7).")
    if facts.nominal_kv < CEA_MIN_KV:
        reasons.append(
            f"The regulations cover plant connected at {CEA_MIN_KV:g} kV and "
            "above (regulation 2, clauses (25) and (34), page 6). This "
            f"plant is connected at {facts.nominal_kv:g} kV.")
    if facts.commissioned <= CEA_2019_OLDER_RULES_UNTIL:
        reasons.append(
            "Clause B3 (page 8) has a station commissioned before the 2019 "
            "amendment came into force, or within six months of that, "
            "follow the regulations as they stood before. The amendment is "
            f"dated {_day(CEA_2019_NOTIFIED)} and was published in the "
            f"Gazette on {_day(CEA_2019_PUBLISHED)}, so stations "
            f"commissioned up to {_day(CEA_2019_OLDER_RULES_UNTIL)} are "
            "taken to be under the earlier requirements. This station was "
            f"commissioned on {_day(facts.commissioned)}. The earlier "
            "requirements are not graded by this version.")
    return " ".join(reasons)


# ------------------------------------------------------------------- looking

@dataclass(frozen=True)
class _Release:
    """A stretch over which the regulations let the plant disconnect.

    `early` is the first moment the plant may have been free and `late` the
    first moment it certainly was, or None where it never certainly was.
    `until` is the last moment it may still have been free and `sure_until`
    the last moment it certainly still was. `words` says what freed it.
    """

    early: float
    late: float | None
    until: float
    sure_until: float
    words: str


@dataclass(frozen=True)
class _Seen:
    """Everything worked out once and used by more than one sub-clause."""

    cycle: float
    settle: float
    end: float
    dips: tuple[tuple[float, float], ...]
    swells: tuple[tuple[float, float], ...]
    frequency: Trace | None
    excursions: tuple[tuple[float, float], ...]
    event_start: float | None
    before: float | None
    before_span: float
    before_range: tuple[float, float] | None
    current_before: float | None
    stop_gap: str | None
    stopped_at: float | None
    stop_shown_for: float
    releases: tuple[_Release, ...]


def _under(value: float, since: float) -> bool:
    """Whether a voltage is under the curve `since` seconds into a dip."""
    level = CEA_LVRT_CURVE.level(since)
    return level is not None and value < level - 1e-9


def _dip_releases(low: Trace, dips, cycle: float) -> list[_Release]:
    """For each dip, the first moment the voltage may have been under the
    curve and the first moment it certainly was.

    The first takes every dip's own clock and moves the curve one cycle
    earlier. The second takes only the clock of the latest dip, as if a new
    dip started the curve again, and moves the curve one cycle later. The
    regulations do not say which clock runs when a second dip falls inside
    the ten seconds of the first. A voltage under the curve frees the plant
    for the rest of the ten seconds the curve covers from the start of that
    dip.
    """
    found = []
    starts = [start for start, _ in dips]
    for i, start in enumerate(starts):
        stop = starts[i + 1] if i + 1 < len(starts) else float("inf")
        early = late = None
        for t, v in zip(low.times, low.values, strict=True):
            if t < start - 1e-12 or t >= stop - 1e-12 or v != v:
                continue
            clocks = [t0 for t0 in starts if t0 - 1e-12 <= t]
            if early is None and any(_under(v, t - t0 + cycle) for t0 in clocks):
                early = t
            if late is None and _under(v, t - start - cycle):
                late = t
            if early is not None and late is not None:
                break
        if early is None and late is None:
            continue
        early = late if early is None else early
        # The start of the dip is read up to one cycle late, and so is the
        # end of the ten seconds.
        until = start + CEA_LVRT_CURVE.seconds
        found.append(_Release(early, late, until + cycle, until - cycle,
                              f"the voltage under the B2(3) curve at "
                              f"{early:.3f} s"))
    return found


def _swell_releases(high: Trace, swells, cycle: float) -> list[_Release]:
    """For each over voltage, the first moment a row of the table may have
    run out, and the first moment one certainly had.

    Time above a row's lower edge counts towards that row. The first moment
    adds up all such time in the over voltage and allows one cycle less.
    The second counts only unbroken time and allows one cycle more. A row
    that has run out frees the plant to the end of that over voltage.
    """
    rows = [row for row in CEA_HVRT_TABLE.rows if row.minimum_time != CONTINUOUS]
    found = []
    for start, end in swells:
        early = late = through = None
        summed = [0.0] * len(rows)
        unbroken = [0.0] * len(rows)
        for i in range(len(high.times) - 1):
            t, v = high.times[i], high.values[i]
            if t < start - 1e-12 or t >= end - 1e-12:
                continue
            step = high.times[i + 1] - t
            for k, row in enumerate(rows):
                above = v == v and v > row.low
                if not above:
                    unbroken[k] = 0.0
                    continue
                if row.minimum_time == 0.0:
                    reached_early = reached_late = t
                else:
                    reached_early = _reached(summed[k], step, t,
                                             row.minimum_time - cycle)
                    reached_late = _reached(unbroken[k], step, t,
                                            row.minimum_time + cycle)
                summed[k] += step
                unbroken[k] += step
                if reached_early is not None and (
                        early is None or reached_early < early):
                    early, through = reached_early, row
                if reached_late is not None and (
                        late is None or reached_late < late):
                    late = reached_late
        if early is None:
            continue
        allowed = ("no time" if through.minimum_time == 0.0
                   else f"{through.minimum_time:g} s")
        found.append(_Release(
            early, late, end, end - cycle,
            f"the voltage above {through.low:.2f} pu for longer than B2(7) "
            f"asks, which is {allowed}, at {early:.3f} s"))
    return found


def _frequency_releases(outside, settle: float) -> list[_Release]:
    """For each stretch of frequency outside 47.5 to 52 Hz. The reading lags
    the frequency by up to the settling time at either end."""
    low_hz, high_hz = CEA_OPERATING_HZ
    return [_Release(start - settle, start, end + settle, end - settle,
                     f"frequency outside {low_hz:g} to {high_hz:g} Hz at "
                     f"{start:.3f} s")
            for start, end in outside]


def _reached(so_far: float, step: float, t: float, amount: float):
    """When a running total that stands at `so_far` at time t, and grows
    through the next `step` seconds, comes up to `amount`."""
    if amount <= 0.0:
        return t if so_far == 0.0 else None
    if so_far >= amount:
        return None
    if so_far + step >= amount - 1e-12:
        return t + (amount - so_far)
    return None


def _look(q: Quantities, facts: CeaFacts) -> _Seen:
    cycle = 1.0 / q.nominal_frequency
    settle = ((q.frequency_cycles or 0) + 1) * cycle
    end = q.low.times[-1]
    dips = tuple(_joined(_spans(q.low, lambda v: v == v and v < DIP_BELOW),
                         cycle))
    swells = tuple(_joined(
        _spans(q.high, lambda v: v == v and v > SWELL_ABOVE), cycle))

    low_hz, high_hz = CEA_OPERATING_HZ
    rated_low, rated_high = CEA_RATED_OUTPUT_HZ
    frequency, excursions, outside = None, (), ()
    if q.frequency is not None and q.frequency_cycles:
        frequency = _masked(q.frequency, [(s - cycle, e + settle)
                                          for s, e in (*dips, *swells)])
        excursions = tuple(_spans(
            frequency, lambda f: f == f and low_hz <= f <= high_hz
            and not rated_low <= f <= rated_high))
        outside = tuple(_spans(
            frequency, lambda f: f == f and not low_hz <= f <= high_hz))

    event_start = _first([dips[0][0] if dips else None,
                          swells[0][0] if swells else None,
                          excursions[0][0] if excursions else None,
                          outside[0][0] if outside else None])
    before = before_range = None
    before_span = 0.0
    if q.power is not None and event_start is not None:
        quiet = event_start - cycle
        before_span = max(0.0, quiet - q.power.times[0])
        if before_span >= cycle - 1e-9:
            before = _mean_between(q.power, q.power.times[0], quiet)
            early_on = [p for t, p in zip(q.power.times, q.power.values,
                                          strict=True) if t <= quiet + 1e-12]
            before_range = (min(early_on), max(early_on))

    current_before = stopped_at = None
    stop_gap = None
    if q.current_high is None:
        stop_gap = ("the record has no current channels, so it does not "
                    "show whether the plant stopped exchanging current")
    elif facts.no_current_below is None:
        stop_gap = ("no no_current_below_percent was stated, and the "
                    "regulations give no number for how little current "
                    "counts as none")
    elif event_start is not None:
        quiet = event_start - cycle
        if quiet - q.current_high.times[0] >= cycle - 1e-9:
            current_before = _mean_between(q.current_high,
                                           q.current_high.times[0], quiet)
        if not current_before:
            stop_gap = ("the record does not show the plant exchanging "
                        "current for one cycle before the event, so there "
                        "is no current to compare with")
        else:
            floor = current_before * facts.no_current_below
            none = [span for span in _spans(q.current_high, lambda v: v < floor)
                    if span[1] > event_start - cycle]
            if none and none[-1][1] >= end - 1e-9 and (
                    q.current_high.values[-1] < floor):
                stopped_at = none[-1][0]

    # How long the record shows the plant stopped with the voltage back.
    # Current blocked during a dip is not yet a plant that has disconnected.
    # A dip still going when the record ends runs to its last sample.
    stop_shown_for = 0.0
    if stopped_at is not None:
        back = max((e for _, e in dips if e > stopped_at), default=stopped_at)
        stop_shown_for = max(0.0, end - back)

    releases = sorted(
        (*_dip_releases(q.low, dips, cycle),
         *_swell_releases(q.high, swells, cycle),
         *_frequency_releases(outside, settle)),
        key=lambda r: r.early)
    return _Seen(
        cycle=cycle, settle=settle, end=end, dips=dips, swells=swells,
        frequency=frequency, excursions=excursions, event_start=event_start,
        before=before, before_span=before_span, before_range=before_range,
        current_before=current_before, stop_gap=stop_gap,
        stopped_at=stopped_at, stop_shown_for=stop_shown_for,
        releases=tuple(releases))


def _in_effect(seen: _Seen, start: float, end: float) -> list[_Release]:
    """Releases that may have been in effect at some moment from `start` to
    `end`."""
    return [r for r in seen.releases if r.early <= end and r.until >= start]


def _called(seen: _Seen, start: float, margin: float) -> bool:
    """Whether a dip, an over voltage or an excursion that began at `start`
    asked anything of the plant: not if the plant may already have been free
    to disconnect when it began."""
    return not _in_effect(seen, start - margin, start + margin)


def _free_at(seen: _Seen, moment: float) -> list[_Release]:
    """Releases certainly in effect at `moment`."""
    return [r for r in seen.releases if r.late is not None
            and r.late + seen.cycle <= moment <= r.sure_until]


def _held(seen: _Seen, start: float, margin: float, moment: float) -> bool:
    """Whether the plant was certainly still asked to stay connected at
    `moment`, inside something that began at `start`. A release that had
    ended before that began does not reach it."""
    return all(moment <= r.early - seen.cycle for r in seen.releases
               if r.until >= start - margin)


def _cut_short(seen: _Seen, windows: Sequence[tuple[float, float]],
               margin: float) -> tuple[float, float] | None:
    """The last window that the record ends more than `margin` before the
    end of, with the plant not certainly free to disconnect from the end of
    the record to the end of that window. None where there is no such
    window."""
    def free_to_end(end: float) -> bool:
        return any(r.late is not None and r.late + seen.cycle <= seen.end
                   and r.sure_until >= end - margin - 1e-9
                   for r in seen.releases)

    open_ = [w for w in windows
             if seen.end < w[1] - margin - 1e-9 and not free_to_end(w[1])]
    return open_[-1] if open_ else None


def _freed(releases) -> str:
    return "; ".join(r.words for r in releases) or "nothing in this record"


# -------------------------------------------------------- staying connected

def _stay(clause: str, title: str, rule: str, measured: str, seen: _Seen,
          windows: Sequence[tuple[float, float]], what: str, where: str,
          margin: float, still_going: bool,
          unseen: str | None = None, span: str | None = None) -> Finding:
    """Judge one sub-clause that asks the plant to remain connected.

    `windows` are the spans over which a dip, an over voltage or a
    frequency excursion asks the plant to stay, in time order. `what` names
    one of them in words and `where` says where a stop inside one falls.
    `unseen` says why the record is blind at the moment of the stop, where
    it is. `span` names the time a window lasts where it can outrun the
    record with nothing still going, as the curve's ten seconds can.
    """
    stop = seen.stopped_at

    def uncalled(spans) -> Finding:
        start = spans[0][0]
        why = _in_effect(seen, start - margin, start + margin)
        return Finding(clause, title, NOT_TESTED, measured, rule,
                       f"The plant was already free to disconnect when the "
                       f"{what} began: {_freed(why)}.")

    asked = [w for w in windows if _called(seen, w[0], margin)]
    if seen.stop_gap is not None or stop is None:
        if not asked:
            return uncalled(windows)
        if seen.stop_gap is not None:
            return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                           f"Not judged because {seen.stop_gap}.")
        if still_going:
            return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                           f"The record ends with the {what} still going, "
                           "so it does not show how it ended.")
        short = _cut_short(seen, asked, margin) if span else None
        if short is not None:
            return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                           f"The record ends at {seen.end:.3f} s, "
                           f"{short[1] - seen.end:.3f} s before the end of "
                           f"the {span} from the start of the {what} at "
                           f"{short[0]:.3f} s. The plant was still "
                           "exchanging current at the end of the record, "
                           "but the record does not show the rest of that "
                           "time.")
        return Finding(clause, title, MET, measured, rule,
                       "The plant was still exchanging current at the end "
                       "of the record.")

    measured = f"{measured} Current stopped at {stop:.3f} s."
    # Only what began before the plant stopped can have called on it.
    began = [w for w in windows if w[0] - margin < stop]
    if not began:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       f"The plant had stopped before the {what} began at "
                       f"{windows[0][0]:.3f} s.")
    asked = [w for w in began if _called(seen, w[0], margin)]
    if not asked:
        return uncalled(began)
    free = _free_at(seen, stop)
    if free:
        return Finding(clause, title, MET, measured, rule,
                       "The plant stayed connected for as long as it was "
                       "asked to. When it stopped it was free to "
                       f"disconnect: {_freed(free)}.")
    if unseen is not None:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule, unseen)
    inside = [w for w in asked if w[0] + margin <= stop <= w[1] - margin]
    if any(_held(seen, w[0], margin, stop) for w in inside):
        needed = CEA_POWER_RESTORED_SECONDS + seen.cycle
        if seen.stop_shown_for < needed - 1e-9:
            return Finding(
                clause, title, CANNOT_JUDGE, measured, rule,
                f"Current was absent from then to the end of the record, "
                f"which shows {seen.stop_shown_for:.3f} s of that with the "
                f"voltage back at or above {DIP_BELOW:.2f} pu. That is too "
                "little to tell a plant that has disconnected from one "
                "that blocked its current and would have come back. This "
                f"version asks for {CEA_POWER_RESTORED_SECONDS:g} second and "
                "one cycle, the time the proviso to B2(3) gives for active "
                "power.")
        return Finding(clause, title, NOT_MET, measured, rule,
                       f"The plant stopped exchanging current {where}, "
                       "while the regulations still asked it to remain "
                       "connected.")
    if all(stop > w[1] + margin for w in asked):
        return Finding(clause, title, MET, measured, rule,
                       f"The plant stayed connected through the {what}. It "
                       "stopped after the time this sub-clause covers.")
    if inside:
        near = [r for r in seen.releases if r.until >= inside[0][0] - margin
                and r.early - seen.cycle < stop]
        if any(r.sure_until < stop for r in near):
            why = ("The plant stopped after it had been free to disconnect "
                   f"({_freed(near)}) and that had ended. The regulations "
                   "do not say how long after that a plant may still trip.")
        else:
            why = ("The plant stopped close to the moment it became free to "
                   f"disconnect ({_freed(near)}). The record cannot place "
                   "the two in order, or the regulations do not say which "
                   "applies.")
    else:
        why = (f"The plant stopped within {1000.0 * margin:.0f} ms of the "
               f"start or the end of the {what}, which is closer than the "
               "readings can place it.")
    return Finding(clause, title, CANNOT_JUDGE, measured, rule, why)


def _b23(q: Quantities, seen: _Seen) -> Finding:
    clause, title = "B2(3)", "Remain connected through a voltage dip"
    (_, lowest), (knee, _), (ramp, middle), (last, highest) = (
        CEA_LVRT_CURVE.corners)
    rule = (f"B2(3) (page 7): remain connected when the voltage at the "
            "interconnection point, on any or all phases, dips up to the "
            f"level of the curve, which is {lowest:.2f} pu for "
            f"{1000 * knee:g} ms, rising to {middle:.2f} pu at "
            f"{1000 * ramp:g} ms and {highest:.2f} pu at {1000 * last:g} ms.")
    if not seen.dips:
        return Finding(clause, title, NOT_TESTED,
                       f"The lowest phase voltage stayed at or above "
                       f"{DIP_BELOW:.2f} pu. Lowest reading: "
                       f"{q.low.minimum():.3f} pu.", rule,
                       "No voltage dip in this record.")
    measured = (f"Lowest phase voltage below {DIP_BELOW:.2f} pu from "
                f"{_listed(seen.dips)}. Lowest reading: "
                f"{q.low.minimum():.3f} pu.")
    if seen.dips[0][0] <= q.low.times[0] + 1e-12:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       "The record starts with the voltage already below "
                       f"{DIP_BELOW:.2f} pu, so the start of the dip is not "
                       "in it and the curve cannot be placed.")
    windows = [(start, start + CEA_LVRT_CURVE.seconds)
               for start, _ in seen.dips]
    going = (seen.dips[-1][1] >= seen.end - 1e-9
             and q.low.values[-1] < DIP_BELOW)
    covers = f"{CEA_LVRT_CURVE.seconds:g} seconds"
    return _stay(clause, title, rule, measured, seen, windows,
                 "voltage dip", f"inside the {covers} the curve covers from "
                 "the start of a voltage dip", seen.cycle, going,
                 span=f"{covers} the curve covers")


def _b27(q: Quantities, seen: _Seen) -> Finding:
    clause, title = "B2(7)", "Remain connected through an over voltage"
    timed = "; ".join(
        f"{row.minimum_time:g} s above {row.low:.2f} pu"
        for row in reversed(CEA_HVRT_TABLE.rows)
        if row.minimum_time not in (CONTINUOUS, 0.0))
    top = next(row for row in CEA_HVRT_TABLE.rows if row.minimum_time == 0.0)
    rule = ("B2(7) (page 8): remain connected when the voltage at the "
            "interconnection point, on any or all phases, rises above the "
            f"values in the table for the time given: {timed}; a trip at "
            f"once above {top.low:.2f} pu.")
    if not seen.swells:
        return Finding(clause, title, NOT_TESTED,
                       f"The highest phase voltage stayed at or below "
                       f"{SWELL_ABOVE:.2f} pu. Highest reading: "
                       f"{q.high.maximum():.3f} pu.", rule,
                       "No over voltage in this record.")
    measured = (f"Highest phase voltage above {SWELL_ABOVE:.2f} pu from "
                f"{_listed(seen.swells)}. Highest reading: "
                f"{q.high.maximum():.3f} pu.")
    if seen.swells[0][0] <= q.high.times[0] + 1e-12:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule,
                       "The record starts with the voltage already above "
                       f"{SWELL_ABOVE:.2f} pu, so the start of the over "
                       "voltage is not in it and its time cannot be counted.")
    going = (seen.swells[-1][1] >= seen.end - 1e-9
             and q.high.values[-1] > SWELL_ABOVE)
    return _stay(clause, title, rule, measured, seen, seen.swells,
                 "over voltage", "during an over voltage", seen.cycle, going)


def _b22(q: Quantities, seen: _Seen) -> Finding:
    clause, title = "B2(2)", "Operate from 47.5 to 52 Hz"
    low_hz, high_hz = CEA_OPERATING_HZ
    rated_low, rated_high = CEA_RATED_OUTPUT_HZ
    rule = (f"B2(2) (page 7): the generating unit shall be capable of "
            f"operating in the frequency range {low_hz:g} to {high_hz:g} Hz "
            f"and deliver rated output from {rated_low:g} to {rated_high:g} "
            "Hz.")
    if seen.frequency is None:
        return Finding(clause, title, CANNOT_JUDGE,
                       "Frequency could not be measured from this record.",
                       rule, "Not judged without a frequency reading.")
    read = [f for f in seen.frequency.values if f == f]
    if not read:
        return Finding(clause, title, CANNOT_JUDGE,
                       "Every frequency reading falls inside a voltage dip "
                       "or an over voltage, where it is not relied on.", rule,
                       "Not judged without a frequency reading.")
    span = f"Frequency read {min(read):.3f} to {max(read):.3f} Hz outside "
    span += "voltage dips and over voltages."
    if not seen.excursions:
        return Finding(clause, title, NOT_TESTED, span, rule,
                       f"This sub-clause is tested only when frequency is "
                       f"inside {low_hz:g} to {high_hz:g} Hz and outside "
                       f"{rated_low:g} to {rated_high:g} Hz, which it never "
                       "was in this record.")
    measured = (f"{span} It was outside {rated_low:g} to {rated_high:g} Hz, "
                f"and inside {low_hz:g} to {high_hz:g} Hz, from "
                f"{_listed(seen.excursions)}.")
    final = seen.frequency.values[-1]
    going = seen.excursions[-1][1] >= seen.end - 1e-9 and (
        final != final or (low_hz <= final <= high_hz
                           and not rated_low <= final <= rated_high))
    unseen = None
    if seen.stopped_at is not None:
        at = max(i for i, t in enumerate(seen.frequency.times)
                 if t <= seen.stopped_at + 1e-12) if (
                     seen.stopped_at >= seen.frequency.times[0]) else 0
        if seen.frequency.values[at] != seen.frequency.values[at]:
            unseen = ("The plant stopped inside a voltage dip or an over "
                      "voltage, or just after one, where the frequency "
                      "reading is not relied on.")
    return _stay(clause, title, rule, measured, seen, seen.excursions,
                 "frequency excursion", "during a frequency excursion",
                 seen.settle, going, unseen)


# ------------------------------------------------------------- active power

def _controller(q: Quantities, facts: CeaFacts, seen: _Seen, start: float,
                end: float) -> str | None:
    """Why Real Power short of its level between `start` and `end` may be
    the frequency controller's doing. None where the record rules that out.

    B2(2) lets the control system regulate output on frequency and B2(4)
    sets only an upper limit for the dead band, so the dead band is stated.
    """
    if facts.frequency_dead_band is None:
        return ("No frequency_dead_band_hz was stated. B2(2) lets the "
                "control system regulate output when frequency moves, and "
                "the regulations give only an upper limit for the dead band.")
    read = [] if seen.frequency is None else [
        f for t, f in zip(seen.frequency.times, seen.frequency.values,
                          strict=True)
        if start - 1e-12 <= t <= end + 1e-12 and f == f]
    if not read:
        return ("Frequency was not measured in the second after the voltage "
                "was restored, so the frequency controller cannot be ruled "
                "out.")
    furthest = max(read, key=lambda f: abs(f - q.nominal_frequency))
    if abs(furthest - q.nominal_frequency) > facts.frequency_dead_band + 1e-9:
        return (f"Frequency read {furthest:.3f} Hz in the second after the "
                "voltage was restored, further from 50 Hz than the stated "
                f"dead band of {facts.frequency_dead_band:g} Hz, so the "
                "frequency controller may have been holding output back.")
    return None


def _pre_fault(q: Quantities, seen: _Seen, dip_start: float, low_start: float):
    """The pre-fault level for one dip: (level, words) or (None, why not).

    It is the average Real Power from the end of the dip or over voltage
    before this one, or from the start of the record, to one cycle before
    this dip. It has to hold for one cycle at least and be steady to within
    half of the 10% the proviso allows either side.
    """
    share = CEA_POWER_RESTORED_SHARE
    quiet = min(dip_start, low_start) - seen.cycle
    since = max([q.power.times[0]] + [end + seen.cycle
                                      for _, end in (*seen.dips, *seen.swells)
                                      if end <= dip_start + 1e-12])
    if quiet - since < seen.cycle - 1e-9:
        return None, (f"The record holds less than one cycle of Real Power "
                      f"before the dip at {dip_start:.3f} s, after the start "
                      "of the record or the end of the disturbance before "
                      "it, so there is no pre-fault level to compare with.")
    values = [v for t, v in zip(q.power.times, q.power.values, strict=True)
              if since - 1e-12 <= t <= quiet + 1e-12 and v == v]
    level = sum(values) / len(values)
    if level <= 0:
        return None, (f"The plant was delivering no Real Power before the "
                      f"dip at {dip_start:.3f} s.")
    lowest, highest = min(values), max(values)
    if (highest - lowest) / 2.0 > STEADY_SHARE * (1.0 - share) * level:
        return None, (f"Real Power before the dip at {dip_start:.3f} s moved "
                      f"between {lowest:.1f} and {highest:.1f} MW, which is "
                      f"not steady to within half of {100 * (1 - share):g}%, "
                      "so it gives no pre-fault level to compare with.")
    return level, (f"Real Power before the dip at {dip_start:.3f} s: "
                   f"{level:.1f} MW, averaged over {quiet - since:.3f} s.")


def _proviso(q: Quantities, facts: CeaFacts, seen: _Seen) -> Finding:
    clause, title = "B2(3) proviso", "Active power restored after a voltage dip"
    share, within = CEA_POWER_RESTORED_SHARE, CEA_POWER_RESTORED_SECONDS
    rule = (f"B2(3), proviso (page 7): active power restored to at least "
            f"{100 * share:g}% of the pre-fault level within {within:g} sec "
            "of restoration of voltage.")

    def cannot(measured: str, note: str) -> Finding:
        return Finding(clause, title, CANNOT_JUDGE, measured, rule, note)

    if not seen.dips:
        return Finding(clause, title, NOT_TESTED, "No voltage dip.", rule,
                       "No voltage dip in this record.")
    if q.power is None:
        return cannot("No Real Power.", "The record has no current channels, "
                                        "so no Real Power.")
    if facts.voltage_restored is None:
        return cannot("Voltage dip found.",
                      "No voltage_restored_pu was stated, and the "
                      "regulations give no number for restoration of "
                      "voltage.")
    restored = facts.voltage_restored
    lows = _joined(_spans(q.low, lambda v: v == v and v < restored),
                   seen.cycle)
    paired = []
    for a, b in lows:
        dip = next(((s, e) for s, e in seen.dips
                    if a - 1e-9 <= s <= b + 1e-9 or s - 1e-9 <= a <= e + 1e-9),
                   None)
        if dip is not None:
            paired.append((a, b, dip[0]))
    verdicts = []
    for i, (a, back, dip_start) in enumerate(paired):
        level, said = _pre_fault(q, seen, dip_start, a)
        if level is None:
            verdicts.append((CANNOT_JUDGE, f"Voltage dip at {dip_start:.3f} s.",
                             said))
            continue
        target = share * level
        if back >= seen.end - 1e-9 and q.low.values[-1] < restored:
            verdicts.append((CANNOT_JUDGE, (
                f"{said} The record ends with the voltage still below "
                f"{restored:.2f} pu."), ""))
            continue
        deadline = back + within
        words = (f"{said} Voltage back at or above {restored:.2f} pu at "
                 f"{back:.3f} s.")
        if i + 1 < len(paired) and paired[i + 1][0] < deadline + seen.cycle:
            verdicts.append((CANNOT_JUDGE, words, (
                "The voltage fell again inside the second, so that second "
                "is not judged.")))
            continue
        reach = next((t for t, p in zip(q.power.times, q.power.values,
                                        strict=True)
                      if t >= back - 1e-12 and p >= target - 1e-9), None)
        if reach is not None and reach <= deadline - seen.cycle:
            verdicts.append((MET, (
                f"{words} Real Power was at or above {100 * share:g}% of that "
                f"level ({target:.1f} MW) at {reach:.3f} s, "
                f"{reach - back:.3f} s later."), ""))
            continue
        if reach is not None and reach <= deadline + seen.cycle:
            verdicts.append((CANNOT_JUDGE, (
                f"{words} Real Power reached {100 * share:g}% of that level "
                f"({target:.1f} MW) at {reach:.3f} s, {reach - back:.3f} s "
                "later."), (
                f"That is within one cycle of the {within:g} second allowed, "
                "which is closer than the readings can place it.")))
            continue
        if seen.end < deadline + seen.cycle:
            verdicts.append((CANNOT_JUDGE, words, (
                f"The record ends {seen.end - back:.3f} s after that, before "
                f"the {within:g} second is over.")))
            continue
        at = max(k for k, t in enumerate(q.power.times)
                 if t <= deadline + 1e-12)
        short = (f"{words} Real Power did not reach {100 * share:g}% of that "
                 f"level ({target:.1f} MW) in the second after. It read "
                 f"{q.power.values[at]:.1f} MW at {q.power.times[at]:.3f} s.")
        excuse = _excuse(q, facts, seen, dip_start, back, deadline)
        verdicts.append((NOT_MET if excuse is None else CANNOT_JUDGE, short,
                         excuse or ""))
    if not verdicts:
        return Finding(clause, title, NOT_TESTED,
                       f"The lowest phase voltage stayed at or above "
                       f"{restored:.2f} pu.", rule,
                       f"The voltage did not fall below the stated "
                       f"{restored:.2f} pu, so there is no restoration to "
                       "time.")
    for outcome in (NOT_MET, CANNOT_JUDGE, MET):
        for found, words, note in verdicts:
            if found == outcome:
                if outcome == NOT_MET:
                    note = ("Real Power was not back within the time the "
                            "proviso gives.")
                elif outcome == MET:
                    note = ("Real Power was back in time after every dip in "
                            "this record.")
                return Finding(clause, title, outcome, words, rule, note)
    raise AssertionError("no verdict")


def _excuse(q: Quantities, facts: CeaFacts, seen: _Seen, dip_start: float,
            back: float, deadline: float) -> str | None:
    """Why a shortfall in the second after `back` is not held against the
    plant. None where nothing in the record or the stated facts excuses it.

    Only a release that may have been in effect from the start of this dip
    to the end of the second counts. A plant that has stopped is not
    following its frequency controller.
    """
    if facts.available_power_fell:
        return ("It was stated that the wind or the sunlight fell during "
                "the event, so the pre-fault level may not have been "
                "available.")
    free = _in_effect(seen, dip_start - seen.cycle, deadline)
    if free:
        return ("The plant was or may have been free to disconnect by "
                f"then: {_freed(free)}. A plant free to disconnect is not "
                "asked to restore active power.")
    if seen.stopped_at is not None and seen.stopped_at < dip_start + seen.cycle:
        if seen.stopped_at <= dip_start - seen.cycle:
            return (f"The plant had stopped at {seen.stopped_at:.3f} s, before "
                    f"the dip began at {dip_start:.3f} s, so there was no "
                    "active power for the proviso to ask it to restore.")
        return (f"The plant stopped at {seen.stopped_at:.3f} s, within one "
                "cycle of the start of the dip, so the record cannot tell "
                "whether it was still delivering power when the dip began.")
    if seen.stopped_at is not None and seen.stopped_at <= deadline:
        return None
    return _controller(q, facts, seen, back, deadline)


# -------------------------------------------------------------------- grading

def _check(q: Quantities) -> None:
    if abs(q.nominal_frequency - NOMINAL_HZ) > 1e-9:
        raise ValueError(
            f"the regulations are written for a {NOMINAL_HZ:g} Hz system and "
            f"this record states {q.nominal_frequency:g} Hz")
    if (q.current_low is None) != (q.current_high is None):
        raise ValueError("give both current_low and current_high, or neither")
    if q.frequency is not None and not q.frequency_cycles:
        raise ValueError("frequency_cycles says how the frequency was measured")


# ---------------------------------------------------- reactive power shown

REACTIVE_RULES = (
    "The proviso to B2(3) gives the supply of reactive power first priority "
    "during a dip, and the clarification of 6 January 2023 asks for "
    "reactive power to be absorbed, in proportion to the voltage rise, in "
    "HVRT mode. Neither gives an amount, so none of this is graded. No K "
    "factor is shown, because that needs the plant's rated current, which "
    "the event file does not state.")


def _shown(value: float, places: int) -> float:
    """The value as printed, with a minus zero made a plain zero."""
    rounded = round(value, places)
    return 0.0 if rounded == 0 else rounded


def _reactive(q: Quantities, seen: _Seen) -> tuple[tuple, str]:
    """Rows of reactive power for each dip and over voltage, and a note.

    Each row is (what, when, measured, change from before). Every stretch
    is averaged and has to last one cycle at least. Before a dip or an over
    voltage means from the end of the one before it, or the start of the
    record, to one cycle before it starts. During means from one cycle
    after it starts to one cycle before it ends. After a dip means from one
    cycle after it ends, for AFTER_DIP_SECONDS, stopping one cycle before
    the next dip or over voltage or at the end of the record.
    """
    megavars = getattr(q, "reactive", None)
    kiloamps = getattr(q, "reactive_current", None)
    if megavars is None or kiloamps is None:
        return (), ("Not shown: the record has no current channels, so it "
                    "gives no reactive power.")
    events = sorted([(s, e, "dip") for s, e in seen.dips]
                    + [(s, e, "over voltage") for s, e in seen.swells])
    if not events:
        return (), ("Not shown: the record has no dip and no over voltage, "
                    "so there is no reactive power response to show.")
    cycle, first, last = seen.cycle, megavars.times[0], megavars.times[-1]

    def stretch(a: float, b: float):
        if b - a < cycle - 1e-9:
            return None
        volts = None if q.sequence is None else _mean_between(q.sequence, a, b)
        return (a, b, _mean_between(megavars, a, b),
                _mean_between(kiloamps, a, b), volts)

    def measured(got) -> str:
        _, _, mvar, ka, volts = got
        mvar, ka = _shown(mvar, 1), _shown(ka, 3)
        word = ("delivering" if mvar > 0 else "absorbing" if mvar < 0
                else "about none")
        at = "" if volts is None else f" at {volts:.3f} pu"
        return f"{mvar:+.1f} MVAr, {ka:+.3f} kA{at}, {word}"

    def change(got, base) -> str:
        if base is None:
            return "no stretch of one cycle before it to compare with"
        words = (f"{_shown(got[2] - base[2], 1):+.1f} MVAr, "
                 f"{_shown(got[3] - base[3], 3):+.3f} kA")
        if got[4] is not None and base[4] is not None:
            words += f", voltage {_shown(got[4] - base[4], 3):+.3f} pu"
        return words

    def when(got) -> str:
        return f"{got[0]:.3f} to {got[1]:.3f} s"

    rows = []
    for start, end, kind in events:
        name = f"the {kind} at {start:.3f} s"
        since = max([first] + [e + cycle for s, e, _ in events
                               if e <= start + 1e-12 and s < start])
        base = stretch(since, start - cycle)
        if base is not None:
            rows.append((f"Before {name}", when(base), measured(base), ""))
        during = stretch(start + cycle, end - cycle)
        if during is None:
            rows.append((f"During {name}", f"{start:.3f} to {end:.3f} s",
                         "too short to show: under three cycles", ""))
        else:
            rows.append((f"During {name}", when(during), measured(during),
                         change(during, base)))
        if kind != "dip":
            continue
        if end >= last - 1e-12:
            rows.append((f"After {name}", "", "the record ends during the dip",
                         ""))
            continue
        later = [s for s, _, _ in events if s >= end - 1e-12]
        stop = min([end + AFTER_DIP_SECONDS, last]
                   + [s - cycle for s in later])
        after = stretch(end + cycle, stop)
        if after is None:
            rows.append((f"After {name}", "",
                         "under one cycle before the next dip or over "
                         "voltage or the end of the record", ""))
        else:
            rows.append((f"After {name}", when(after), measured(after),
                         change(after, base)))
    note = ("Positive sequence values, each averaged over the stretch shown. "
            "Positive means the plant delivers reactive power to the grid, "
            f"negative that it absorbs it. {REACTIVE_RULES}")
    return tuple(rows), note


def grade_cea_event(q: Quantities, facts: CeaFacts) -> CeaReport:
    """Grade measured quantities against CEA clause B2 as amended in 2019."""
    _check(q)
    plant = (f"{PLANT_NAMES[facts.plant].capitalize()}, {facts.nominal_kv:g} kV, "
             f"commissioned {_day(facts.commissioned)}")
    stated = [("Plant", PLANT_NAMES[facts.plant]),
              ("Commissioned", _day(facts.commissioned)),
              ("Nominal voltage", f"{facts.nominal_kv:g} kV")]
    if q.frequency_cycles:
        stated.append(("Frequency measured over", f"{q.frequency_cycles} cycles"))
    stated.append(("No current means below",
                   "not stated" if facts.no_current_below is None else
                   f"{100.0 * facts.no_current_below:.1f}% of the current "
                   "before the event"))
    stated.append(("Voltage counts as restored at",
                   "not stated" if facts.voltage_restored is None else
                   f"{facts.voltage_restored:.2f} pu on the lowest phase"))
    stated.append(("Frequency controller dead band",
                   "not stated" if facts.frequency_dead_band is None else
                   f"{facts.frequency_dead_band:g} Hz either side of 50 Hz"))
    stated.append(("Wind or sunlight fell during the event",
                   "yes" if facts.available_power_fell else "no"))

    why_not = why_not_graded(facts)
    if why_not:
        return CeaReport(
            name=facts.name, standard=SOURCE, plant=plant, graded=False,
            why_not=why_not, described=q.described, stated=tuple(stated),
            measured=(), findings=(), cautions=(
                "Nothing was graded, so this report says nothing about how "
                "the plant behaved.",))

    seen = _look(q, facts)
    findings = (_b22(q, seen), _b23(q, seen), _proviso(q, facts, seen),
                _b27(q, seen))
    reactive, reactive_note = _reactive(q, seen)
    measured = [("Lowest phase voltage", f"{q.low.minimum():.3f} pu"),
                ("Highest phase voltage", f"{q.high.maximum():.3f} pu"),
                ("Voltage dips", _listed(seen.dips) or "none"),
                ("Over voltages", _listed(seen.swells) or "none")]
    if seen.before is not None:
        measured.append(("Real Power before the event",
                         f"{seen.before:.1f} MW, averaged over "
                         f"{seen.before_span:.3f} s"))
    if q.power is not None:
        measured.append(("Real Power at the end of the record",
                         f"{q.power.values[-1]:.1f} MW"))
    if seen.stopped_at is not None:
        measured.append(("Current stopped at", f"{seen.stopped_at:.3f} s"))
    if seen.frequency is not None:
        read = [f for f in seen.frequency.values if f == f]
        if read:
            measured.append(("Frequency outside dips and over voltages",
                             f"{min(read):.3f} to {max(read):.3f} Hz"))
    measured.append(("Free to disconnect",
                     "; ".join(r.words for r in seen.releases) or "at no time"))
    cautions = (
        f"A time within one cycle ({1000.0 * seen.cycle:.1f} ms) of its limit "
        "is reported as cannot be judged, because a duration read from "
        "one-cycle RMS values can be out by that much.",
        "The curve in B2(3) is a drawing with only its corner values "
        "printed, and is read as straight lines between them. docs/CEA.md "
        "lists every such reading.",
        "Voltage readings swing when frequency is away from nominal. "
        "docs/RECORDINGS.md says by how much.",
        "Errors added by the voltage and current transformers are in the "
        "record and are not corrected.",
        "This is evidence from one record. It is not a compliance "
        "determination, a root cause analysis or a simulation study.",
    )
    return CeaReport(
        name=facts.name, standard=SOURCE, plant=plant, graded=True, why_not="",
        described=q.described, stated=tuple(stated), measured=tuple(measured),
        findings=findings, cautions=cautions, reactive=reactive,
        reactive_note=reactive_note)


# ---------------------------------------------------------------- event files

_KEYS = {
    "standard", "name", "plant", "commissioned", "nominal_kv", "basis",
    "record", "voltages", "frequency_cycles", "currents", "current_sign",
    "no_current_below_percent", "voltage_restored_pu",
    "frequency_dead_band_hz", "available_power_fell", "at_frequency",
}
_NEEDED = ("standard", "name", "plant", "commissioned", "nominal_kv", "basis",
           "record", "voltages", "frequency_cycles")


def is_cea_event(raw) -> bool:
    """Whether a parsed event description asks for this grading."""
    return isinstance(raw, dict) and raw.get("standard") == STANDARD


def load_cea_event(path) -> tuple[Quantities, CeaFacts]:
    """Read an event description in JSON, and the record it points at.

    The file states what the record cannot know. `standard` ("cea-2019"),
    `name`, `plant`, `commissioned`, `nominal_kv`, `basis`, `record`,
    `voltages` and `frequency_cycles` are required. docs/CEA.md lists every
    key. A path in `record` is taken from the folder the file is in.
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
    if raw["standard"] != STANDARD:
        raise ValueError(f'standard is "{STANDARD}", not {raw["standard"]!r}')
    try:
        commissioned = date.fromisoformat(raw["commissioned"])
    except (TypeError, ValueError) as exc:
        raise ValueError("commissioned is a date written as YYYY-MM-DD, not "
                         f"{raw['commissioned']!r}") from exc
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
    reactive = current = None
    if raw.get("currents"):
        reactive, current = reactive_power(
            recording, voltages=raw["voltages"], currents=raw["currents"],
            sign=float(raw.get("current_sign", 1.0)),
            at_frequency=raw.get("at_frequency"))
    quantities = CeaQuantities(
        **{f.name: getattr(quantities, f.name) for f in fields(quantities)},
        reactive=reactive, reactive_current=current)
    restored = raw.get("voltage_restored_pu")
    below = raw.get("no_current_below_percent")
    facts = CeaFacts(
        name=raw["name"], plant=raw["plant"], commissioned=commissioned,
        nominal_kv=float(raw["nominal_kv"]),
        no_current_below=None if below is None else float(below) / 100.0,
        voltage_restored=None if restored is None else float(restored),
        frequency_dead_band=raw.get("frequency_dead_band_hz"),
        available_power_fell=bool(raw.get("available_power_fell", False)))
    return quantities, facts


__all__ = [
    "STANDARD", "CeaFacts", "CeaQuantities", "CeaReport", "grade_cea_event",
    "is_cea_event", "load_cea_event", "reactive_power", "why_not_graded",
]
