"""One recorded event graded against PRC-029-2, each case with a known answer.

Most cases build the measured quantities by hand, on a 5 ms grid, so every
time in them is exact. The last group goes through a recorder file.
"""

import json
import math
import random
from dataclasses import replace

import pytest

from ridethrough import event as ev
from ridethrough import recording as rec
from ridethrough.event import CANNOT_JUDGE, MET, NO, NOT_MET, NOT_TESTED, YES
from ridethrough.grade import Trace
from ridethrough.prc029 import (
    PRC029_TABLE_1_WIND,
    PRC029_TABLE_2_OTHER,
    PRC029_TABLE_3_FREQUENCY,
)

STEP = 0.005
CYCLE = 1.0 / 60.0
T2 = PRC029_TABLE_2_OTHER


def held(levels, end):
    """A trace on the 5 ms grid that holds each (time, value) until the next."""
    times = [i * STEP for i in range(int(round(end / STEP)) + 1)]
    values = []
    for t in times:
        value = levels[0][1]
        for when, level in levels:
            if when <= t + 1e-9:
                value = level
        values.append(value)
    return Trace(times, values)


def sloped(points, end):
    """A trace on the 5 ms grid drawn straight between (time, value) points."""
    times = [i * STEP for i in range(int(round(end / STEP)) + 1)]
    values = []
    for t in times:
        value = points[-1][1]
        for (t0, v0), (t1, v1) in zip(points, points[1:], strict=False):
            if t0 <= t <= t1:
                value = v0 + (v1 - v0) * (t - t0) / (t1 - t0)
                break
        values.append(value if t >= points[0][0] else points[0][1])
    return Trace(times, values)


def measured(*, voltage, end, power=None, current=None, frequency=None,
             high=None, sequence=None, angle=None):
    """Quantities for a balanced event unless `high` or `sequence` says not."""
    low = held(voltage, end)
    amps = None if current is None else held(current, end)
    return ev.Quantities(
        low=low, high=held(high, end) if high else low,
        sequence=held(sequence, end) if sequence else low,
        frequency=frequency if isinstance(frequency, Trace) else held(
            frequency or [(0.0, 60.0)], end),
        frequency_cycles=6, nominal_frequency=60.0,
        angle=None if angle is None else held(angle, end),
        power=None if power is None else held(power, end),
        current_low=amps, current_high=amps)


def stated(**changes):
    settings = dict(name="made up", table=T2, rocof_period=0.1,
                    power_tolerance=0.05, no_current_below=0.05,
                    frequency_dead_band=0.036)
    settings.update(changes)
    return ev.Facts(**settings)


def graded(facts=None, **quantities):
    return ev.grade_event(measured(**quantities), facts or stated())


SAG = [(0.0, 1.0), (1.0, 0.45), (1.2, 1.0)]
HELD = [(0.0, 100.0), (1.0, 45.0), (1.2, 100.0)]
FLOWING = [(0.0, 0.25)]


def sag(power=HELD, current=FLOWING, end=4.0, facts=None, **more):
    return graded(facts, voltage=SAG, end=end, power=power, current=current,
                  **more)


# ------------------------------------------------------- counting in a window

def test_most_time_in_any_window():
    spans = [(1.0, 2.0), (5.0, 6.0)]
    assert ev._most_in_window(spans, 10.0) == pytest.approx(2.0)
    assert ev._most_in_window(spans, 3.0) == pytest.approx(1.0)
    assert ev._most_in_window(spans, 4.5) == pytest.approx(1.5)
    assert ev._most_in_window(spans, math.inf) == pytest.approx(2.0)
    assert ev._most_in_window([], 10.0) == 0.0


def test_when_the_time_in_a_window_comes_up_to_an_amount():
    spans = [(1.0, 2.0), (5.0, 6.0)]
    assert ev._when_reached(spans, 10.0, 0.25) == pytest.approx(1.25)
    assert ev._when_reached(spans, 10.0, 1.5) == pytest.approx(5.5)
    assert ev._when_reached(spans, 3.0, 1.5) is None
    assert ev._when_reached(spans, 10.0, 2.5) is None
    assert ev._when_reached(spans, 10.0, 0.0) == 1.0
    assert ev._when_reached(spans, 10.0, -0.1) == 1.0
    assert ev._when_reached([], 10.0, 0.1) is None


def rows(low, high=None, table=T2, margin=CYCLE, window=10.0):
    found = ev.row_limits(low, high or low, table, margin=margin, window=window)
    return {row.row: row for row in found}


def test_time_is_counted_band_by_band_and_the_time_past_each_edge_is_kept():
    # 0.60 pu for 2.9 s, then 0.80 pu for 3.2 s: the example in PRC-029-2.md.
    low = held([(0.0, 1.0), (1.0, 0.6), (3.9, 0.8), (7.1, 1.0)], 9.0)
    found = rows(low)
    assert found["< 0.70"].measured == pytest.approx(2.9)
    assert found["< 0.70"].allowed == 3.0
    assert found["< 0.70"].state == "inside"
    assert found["< 0.90"].measured == pytest.approx(3.2)
    assert found["< 0.90"].allowed == 6.0
    assert found["< 0.90"].state == "inside"
    # All the time below 0.90 pu is 6.1 s, which is more than the 6.00 s of
    # the row. Counted band by band, no row has run out.
    assert found["< 0.90"].beyond == pytest.approx(6.1)
    assert found["< 0.70"].beyond == pytest.approx(2.9)
    assert all(row.early is None for row in found.values())


def test_a_row_is_added_up_over_ten_seconds_and_no_further():
    twice = [(0.0, 1.0), (1.0, 0.4), (1.7, 1.0), (9.0, 0.4), (9.7, 1.0)]
    close = rows(held(twice, 12.0))["< 0.50"]
    assert close.measured == pytest.approx(1.4)
    assert close.state == "left"
    # 1.2 s is allowed. The second sag has run for 0.5 s when the two reach it.
    assert close.early == pytest.approx(9.5 - CYCLE)
    assert close.late == pytest.approx(9.5 + CYCLE)
    apart = [(0.0, 1.0), (1.0, 0.4), (1.7, 1.0), (12.0, 0.4), (12.7, 1.0)]
    far = rows(held(apart, 15.0))["< 0.50"]
    assert far.measured == pytest.approx(0.7)
    assert far.state == "inside"


def test_the_1800_second_row_is_counted_over_the_whole_record():
    high = held([(0.0, 1.0), (1.0, 1.07), (11.0, 1.0), (26.0, 1.07),
                 (36.0, 1.0)], 40.0)
    row = rows(held([(0.0, 1.0)], 40.0), high)["> 1.05"]
    assert row.allowed == 1800.0
    assert math.isinf(row.window)
    assert row.measured == pytest.approx(20.0)
    assert row.side == "high"


def test_any_time_above_1_20_ends_the_requirement_at_once():
    high = held([(0.0, 1.0), (2.0, 1.25), (2.01, 1.0)], 4.0)
    row = rows(held([(0.0, 1.0)], 4.0), high)["> 1.20"]
    assert row.state == "left"
    assert row.early == row.late == pytest.approx(2.0)
    assert row.allowed == 0.0
    assert row.measured == pytest.approx(0.01)


def test_the_stretches_with_enough_time_in_a_window():
    # 1 to 5 s in a 10 s window: the time reaches 3 s at 4 s, holds 4 s
    # from 5 s to 11 s, and falls back under 3 s after 12 s.
    assert ev._reached([(1.0, 5.0)], 10.0, 3.0) == ((4.0, 12.0),)
    assert ev._reached([(1.0, 5.0)], 10.0, 4.0) == ((5.0, 11.0),)
    assert ev._reached([(1.0, 5.0)], 10.0, 4.5) == ()
    assert ev._reached([(1.0, 5.0)], math.inf, 3.0) == ((4.0, math.inf),)
    assert ev._reached([(1.0, 3.0), (13.0, 15.0)], 10.0, 1.5) == (
        (2.5, 11.5), (14.5, 23.5))
    assert ev._reached([], 10.0, 1.0) == ()


def test_parts_of_stretches_inside_spans():
    assert ev._within([(4.0, 12.0)], [(1.0, 5.0)]) == ((4.0, 5.0),)
    assert ev._within([(2.5, 11.5), (14.5, 23.5)], [(1.0, 3.0), (13.0, 15.0)]) == (
        (2.5, 3.0), (14.5, 15.0))
    assert ev._within([(4.0, 12.0)], [(5.0, 6.0), (12.0, 13.0)]) == ((5.0, 6.0),)
    # Touching at one moment is not a stretch.
    assert ev._within([(4.0, 12.0)], [(1.0, 4.0), (12.0, 13.0)]) == ()
    assert ev._within([(4.0, math.inf)], [(1.0, 5.0), (7.0, 8.0)]) == (
        (4.0, 5.0), (7.0, 8.0))


def test_stretches_are_joined_where_they_overlap_or_touch():
    assert ev._merged([(5.0, 6.0), (1.0, 2.0), (2.0, 3.0), (2.5, 4.0)]) == (
        (1.0, 4.0), (5.0, 6.0))
    assert ev._merged([(1.0, math.inf), (3.0, 4.0)]) == ((1.0, math.inf),)
    assert ev._merged([]) == ()


def test_a_row_frees_the_plant_only_while_voltage_is_in_it():
    # Item 7: "At any given voltage value". The 0.60 pu sag runs out of its
    # 3.00 s at 4.0 s and ends at 5.0 s, so the row frees the plant from
    # 4.0 s, give or take a cycle, until voltage leaves the row at 5.0 s.
    row = rows(held(LONG, 20.0))["< 0.70"]
    assert len(row.released) == len(row.surely_released) == 1
    assert row.released[0] == pytest.approx((4.0 - CYCLE, 5.0))
    assert row.surely_released[0] == pytest.approx((4.0 + CYCLE, 5.0))
    assert row.released[0][0] == pytest.approx(row.early)
    assert row.surely_released[0][0] == pytest.approx(row.late)
    assert rows(held(LONG, 20.0))["< 0.90"].released == ()


def test_a_second_sag_in_the_same_row_inside_ten_seconds_is_free_at_once():
    # 0.60 pu for 3.5 s, then again 4 s later. Item 8 adds the two up, so
    # the second sag starts with the row already past its 3.00 s.
    twice = [(0.0, 1.0), (1.0, 0.6), (4.5, 1.0), (8.5, 0.6), (9.5, 1.0)]
    row = rows(held(twice, 20.0))["< 0.70"]
    assert len(row.surely_released) == 2
    assert row.surely_released[0] == pytest.approx((4.0 + CYCLE, 4.5))
    assert row.surely_released[1] == pytest.approx((8.5, 9.5))


def test_time_above_1_20_frees_the_plant_only_while_it_lasts():
    high = held([(0.0, 1.0), (2.0, 1.25), (2.05, 1.0)], 20.0)
    row = rows(held([(0.0, 1.0)], 20.0), high)["> 1.20"]
    assert row.released == row.surely_released
    assert len(row.released) == 1
    assert row.released[0] == pytest.approx((2.0, 2.05))


def test_a_time_within_one_cycle_of_its_allowance_is_close():
    nearly = rows(held([(0.0, 1.0), (1.0, 0.4), (2.195, 1.0)], 4.0))["< 0.50"]
    assert nearly.measured == pytest.approx(1.195)
    assert nearly.state == "close"
    assert nearly.early == pytest.approx(1.0 + 1.2 - CYCLE)
    assert nearly.late is None
    under = rows(held([(0.0, 1.0), (1.0, 0.4), (2.18, 1.0)], 4.0))["< 0.50"]
    assert under.state == "inside"
    over = rows(held([(0.0, 1.0), (1.0, 0.4), (2.22, 1.0)], 4.0))["< 0.50"]
    assert over.state == "left"
    assert over.late == pytest.approx(1.0 + 1.2 + CYCLE)


def test_the_two_voltage_tables_differ_at_exactly_1_10():
    high = held([(0.0, 1.0), (1.0, 1.10), (1.5, 1.0)], 3.0)
    low = held([(0.0, 1.0)], 3.0)
    wind = rows(low, high, PRC029_TABLE_1_WIND)
    other = rows(low, high, PRC029_TABLE_2_OTHER)
    assert wind["≥ 1.10"].measured == pytest.approx(0.5)
    assert wind["> 1.05"].measured == 0.0
    assert other["> 1.10"].measured == 0.0
    assert other["> 1.05"].measured == pytest.approx(0.5)


def test_low_rows_use_the_lowest_phase_and_high_rows_the_highest():
    low = held([(0.0, 1.0), (1.0, 0.6), (1.5, 1.0)], 3.0)
    high = held([(0.0, 1.0), (1.0, 1.15), (1.5, 1.0)], 3.0)
    found = rows(low, high)
    assert found["< 0.70"].measured == pytest.approx(0.5)
    assert found["> 1.10"].measured == pytest.approx(0.5)
    assert found["< 0.90"].measured == 0.0
    assert {row.side for row in found.values()} == {"low", "high"}


def test_frequency_rows():
    frequency = held([(0.0, 60.0), (1.0, 58.5), (3.0, 60.0), (4.0, 56.9),
                      (4.5, 60.0)], 6.0)
    found = rows(frequency, table=PRC029_TABLE_3_FREQUENCY, window=600.0)
    assert found["< 58.8"].measured == pytest.approx(2.0)
    assert found["< 58.8"].allowed == 299.0
    assert found["< 58.8"].state == "inside"
    assert found["< 57.0"].state == "left"
    assert found["< 57.0"].early == pytest.approx(4.0)
    assert found["> 61.2"].measured == 0.0


# --------------------------------------------------------------------- R1

def test_a_plant_that_keeps_operating_meets_r1():
    report = sag()
    r1 = report.finding("R1")
    assert r1.outcome == MET
    assert "1 deviation." in r1.measured
    assert "< 0.50 pu, 0.200 s against 1.200 s" in r1.measured
    assert "100.0% of 100.0 MW" in r1.measured


def test_a_plant_that_stops_inside_the_zone_does_not_meet_r1():
    report = sag(power=[(0.0, 100.0), (1.0, 45.0), (1.08, 0.0)],
                 current=[(0.0, 0.25), (1.08, 0.0)])
    r1 = report.finding("R1")
    assert r1.outcome == NOT_MET
    assert "required for the whole record" in r1.note
    assert dict(report.measured)["Current stopped at"] == "1.080 s"


def test_a_plant_that_comes_back_short_does_not_meet_r1():
    r1 = sag(power=[(0.0, 100.0), (1.0, 45.0), (1.2, 60.0)]).finding("R1")
    assert r1.outcome == NOT_MET
    assert "60.0% of 100.0 MW" in r1.measured


def test_r1_waits_for_the_time_allowed_to_restore_power():
    short = sag(power=[(0.0, 100.0), (1.0, 45.0), (1.2, 60.0)], end=2.0)
    assert short.finding("R1").outcome == CANNOT_JUDGE
    assert "ends before" in short.finding("R1").note
    # Voltage is back at 1.2 s, so the second allowed is up at 2.2 s, and one
    # cycle more has to pass before the record is long enough.
    nearly = sag(power=[(0.0, 100.0), (1.0, 45.0), (1.2, 60.0)], end=2.21)
    assert nearly.finding("R1").outcome == CANNOT_JUDGE
    enough = sag(power=[(0.0, 100.0), (1.0, 45.0), (1.2, 60.0)], end=2.22)
    assert enough.finding("R1").outcome == NOT_MET


def test_r1_cannot_be_judged_while_voltage_is_still_out():
    report = graded(voltage=[(0.0, 1.0), (1.0, 0.45)], end=1.5, power=HELD,
                    current=FLOWING)
    assert report.finding("R1").outcome == CANNOT_JUDGE
    assert "still outside" in report.finding("R1").note
    assert report.finding("R2.5").outcome == CANNOT_JUDGE


@pytest.mark.parametrize("changes, words", [
    (dict(power=None, current=None), "no current channels"),
    (dict(facts=stated(power_tolerance=None)), "no power_tolerance was stated"),
    (dict(power=[(0.0, 0.0)]), "delivering no Real Power before the event"),
])
def test_r1_says_why_power_cannot_be_compared(changes, words):
    r1 = sag(**changes).finding("R1")
    assert r1.outcome == CANNOT_JUDGE
    assert words in r1.note


def test_r1_needs_a_cycle_of_power_before_the_event():
    early = [(0.0, 1.0), (0.02, 0.45), (0.2, 1.0)]
    report = graded(voltage=early, end=3.0, current=FLOWING,
                    power=[(0.0, 100.0), (0.02, 45.0), (0.2, 100.0)])
    assert report.finding("R1").outcome == CANNOT_JUDGE
    assert "less than one cycle" in report.finding("R1").note


def test_power_that_was_not_steady_before_the_event_gives_no_level():
    # 3 MW either side of 100 MW is more than half of the 5% tolerance.
    wandering = [(0.0, 97.0), (0.3, 103.0), (0.6, 100.0), (1.0, 45.0), (1.2, 60.0)]
    report = sag(power=wandering)
    for clause in ("R1", "R2.1.1", "R2.5"):
        found = report.finding(clause)
        assert found.outcome == CANNOT_JUDGE
        assert "moved between 97.0 and 103.0 MW" in found.note
        assert "not steady to within half the stated tolerance" in found.note
    # 2 MW either side is within half the tolerance, and the plant is judged.
    calm = [(0.0, 98.0), (0.3, 102.0), (0.6, 100.0), (1.0, 45.0), (1.2, 60.0)]
    judged = sag(power=calm)
    assert judged.finding("R1").outcome == NOT_MET
    assert "60.0% of 100.0 MW" in judged.finding("R1").measured
    # A wider tolerance takes the wider wander.
    wider = sag(power=wandering, facts=stated(power_tolerance=0.15))
    assert wider.finding("R1").outcome == NOT_MET


def test_power_that_comes_back_in_the_last_sample_of_the_record_counts():
    # Real Power returns 1.02 s after voltage does, as the record ends. That
    # is late for R2.5, and the plant did keep operating.
    late = [(0.0, 100.0), (1.0, 45.0), (2.22, 100.0)]
    report = sag(power=late, end=2.22)
    assert report.finding("R1").outcome == MET
    assert report.finding("R2.5").outcome == NOT_MET


SHORT = [(0.0, 100.0), (1.0, 45.0), (1.2, 60.0)]


@pytest.mark.parametrize("facts, words", [
    (stated(available_power_fell=True), "available Real Power fell"),
    (stated(exceptions=(ev.FAULT_CLEARING,)), "disconnect to clear a fault"),
    (stated(exceptions=(ev.HARDWARE_LIMITATION,)), "hardware limitation"),
])
def test_what_the_owner_states_keeps_r1_from_a_verdict(facts, words):
    r1 = sag(power=SHORT, facts=facts).finding("R1")
    assert r1.outcome == CANNOT_JUDGE
    assert words in r1.note


def test_a_claimed_switching_event_needs_a_jump_above_25_degrees():
    claim = dict(exceptions=(ev.NON_FAULT_SWITCHING,), angle_period=0.05)
    big = sag(power=SHORT, facts=stated(**claim),
              angle=[(0.0, 0.0), (1.0, 30.0)])
    assert big.finding("R1").outcome == CANNOT_JUDGE
    assert "30.0 degrees" in big.finding("R1").note
    small = sag(power=SHORT, facts=stated(**claim),
                angle=[(0.0, 0.0), (1.0, 10.0)])
    assert small.finding("R1").outcome == NOT_MET
    assert "10.0 degrees" in small.finding("R1").note
    unmeasured = sag(power=SHORT,
                     facts=stated(exceptions=(ev.NON_FAULT_SWITCHING,)))
    assert unmeasured.finding("R1").outcome == CANNOT_JUDGE
    assert "angle_period" in unmeasured.finding("R1").note


@pytest.mark.parametrize("claim, words", [
    (ev.FAULT_CLEARING, "disconnect to clear a fault"),
    (ev.HARDWARE_LIMITATION, "hardware limitation under R4"),
])
def test_a_claimed_condition_reaches_the_r2_clauses(claim, words):
    facts = stated(exceptions=(claim,))
    plain, claimed = sag(power=SHORT), sag(power=SHORT, facts=facts)
    for clause in ("R2.1.1", "R2.5"):
        assert plain.finding(clause).outcome == NOT_MET
        found = claimed.finding(clause)
        assert found.outcome == CANNOT_JUDGE
        assert "On the record alone this would be not met" in found.note
        assert words in found.note
    assert blocking(None).finding("R2.3.1").outcome == NOT_MET
    stuck = blocking(None, facts=facts).finding("R2.3.1")
    assert stuck.outcome == CANNOT_JUDGE
    assert "On the record alone this would be not met" in stuck.note
    assert words in stuck.note


def test_a_claimed_switching_event_reaches_r2_only_above_25_degrees():
    claim = dict(exceptions=(ev.NON_FAULT_SWITCHING,), angle_period=0.05)
    big = sag(power=SHORT, facts=stated(**claim),
              angle=[(0.0, 0.0), (1.0, 30.0)]).finding("R2.5")
    assert big.outcome == CANNOT_JUDGE
    assert "30.0 degrees" in big.note
    small = sag(power=SHORT, facts=stated(**claim),
                angle=[(0.0, 0.0), (1.0, 10.0)])
    assert small.finding("R2.5").outcome == NOT_MET
    assert small.finding("R2.1.1").outcome == NOT_MET
    unmeasured = sag(power=SHORT, facts=stated(
        exceptions=(ev.NON_FAULT_SWITCHING,))).finding("R2.5")
    assert unmeasured.outcome == CANNOT_JUDGE
    assert "angle_period" in unmeasured.note


def test_a_claim_does_not_change_a_clause_that_was_met():
    report = sag(facts=stated(exceptions=ev.EXCEPTIONS, angle_period=0.05),
                 angle=[(0.0, 0.0), (1.0, 30.0)])
    for clause in ("R1", "R2.1.1", "R2.5"):
        found = report.finding(clause)
        assert found.outcome == MET
        assert "On the record alone" not in found.note


LOW_RETURN = [(0.0, 1.0), (1.0, 0.45), (1.2, 0.93)]


def test_real_power_short_below_0_95_pu_is_not_held_against_the_plant():
    # Voltage comes back to 0.93 pu, which is in the continuous operation
    # region, and Real Power stays at 60 MW with current still flowing.
    report = graded(voltage=LOW_RETURN, end=4.0, power=SHORT, current=FLOWING)
    for clause in ("R1", "R2.1.1", "R2.5"):
        found = report.finding(clause)
        assert found.outcome == CANNOT_JUDGE
        assert "R2.1.3" in found.note
        assert "0.930 pu" in found.measured + found.note
    # At exactly 0.95 pu that part of R2.1.3 no longer applies.
    edge = graded(voltage=[(0.0, 1.0), (1.0, 0.45), (1.2, 0.95)], end=4.0,
                  power=SHORT, current=FLOWING)
    for clause in ("R1", "R2.1.1", "R2.5"):
        assert edge.finding(clause).outcome == NOT_MET
    # A plant that kept its Real Power is met at 0.93 pu as at 1.00.
    kept = graded(voltage=LOW_RETURN, end=4.0, power=HELD, current=FLOWING)
    for clause in ("R1", "R2.1.1", "R2.5"):
        assert kept.finding(clause).outcome == MET


def test_a_plant_that_stopped_is_not_choosing_between_real_and_reactive_power():
    report = graded(voltage=LOW_RETURN, end=4.0,
                    power=[(0.0, 100.0), (1.0, 45.0), (1.08, 0.0)],
                    current=[(0.0, 0.25), (1.08, 0.0)])
    for clause in ("R1", "R2.1.1", "R2.5"):
        found = report.finding(clause)
        assert found.outcome == NOT_MET
        assert "R2.1.3" not in found.note


def test_r211_holds_the_plant_only_to_the_time_at_0_95_pu_or_more():
    voltage = [(0.0, 1.0), (1.0, 0.45), (1.2, 0.93), (4.0, 1.0)]
    low_only = graded(voltage=voltage, end=7.0, current=FLOWING, power=[
        (0.0, 100.0), (1.0, 45.0), (1.2, 100.0), (3.0, 60.0), (4.0, 100.0)])
    r211 = low_only.finding("R2.1.1")
    assert r211.outcome == CANNOT_JUDGE
    assert "60.0% of 100.0 MW, at 3.000 s" in r211.measured
    assert "lowest phase voltage then was 0.930 pu" in r211.measured
    assert "only while the lowest phase voltage was under 0.95 pu" in r211.note
    both = graded(voltage=voltage, end=7.0, current=FLOWING, power=[
        (0.0, 100.0), (1.0, 45.0), (1.2, 100.0), (3.0, 60.0), (5.0, 100.0)])
    r211 = both.finding("R2.1.1")
    assert r211.outcome == NOT_MET
    assert "with the lowest phase voltage at 0.95 pu or more" in r211.measured
    assert "60.0% of 100.0 MW, at 4.000 s" in r211.measured


def test_r25_looks_at_the_voltage_when_the_time_is_up():
    # Back to 0.93 pu, then to 1.00 pu half a second later. When the second
    # is up voltage is at 1.00 pu, so a shortfall then is not met.
    voltage = [(0.0, 1.0), (1.0, 0.45), (1.2, 0.93), (1.7, 1.0)]
    report = graded(voltage=voltage, end=4.0, power=SHORT, current=FLOWING)
    assert report.finding("R2.5").outcome == NOT_MET
    # Power that came back and fell away again while voltage sat at 0.93 pu.
    fell = graded(voltage=LOW_RETURN, end=4.0, current=FLOWING, power=[
        (0.0, 100.0), (1.0, 45.0), (1.2, 100.0), (1.6, 60.0), (3.0, 100.0)])
    r25 = fell.finding("R2.5")
    assert r25.outcome == CANNOT_JUDGE
    assert "1.000 s after the return the lowest phase voltage was 0.930 pu" in (
        r25.note)


LONG = [(0.0, 1.0), (1.0, 0.6), (5.0, 1.0)]


def long_sag(stop=None, power=None, end=8.0):
    """0.60 pu for 4.0 s. Table 2 asks for 3.00 s there, so ride-through
    stops being required at 4.0 s on the clock."""
    current = FLOWING if stop is None else [(0.0, 0.25), (stop, 0.0)]
    power = power or [(0.0, 100.0), (1.0, 60.0), (stop, 0.0)]
    return graded(voltage=LONG, end=end, power=power, current=current)


def test_a_plant_that_stops_after_the_requirement_ends_meets_r1():
    report = long_sag(stop=4.5)
    r1 = report.finding("R1")
    assert r1.outcome == MET
    assert "stopped exchanging current at 4.500 s" in r1.note
    assert f"at {4.0 + CYCLE:.3f} s" in r1.note
    assert "row < 0.70 pu" in r1.note
    # Nothing is asked of Real Power once the plant was allowed to stop.
    assert report.finding("R2.5").outcome == NOT_TESTED
    assert report.finding("R2.1.1").outcome == NOT_TESTED


def test_a_plant_that_stops_before_the_requirement_ends_does_not():
    report = long_sag(stop=2.0)
    assert report.finding("R1").outcome == NOT_MET
    assert f"at {4.0 - CYCLE:.3f} s" in report.finding("R1").note
    assert report.finding("R2.5").outcome == NOT_MET
    assert report.finding("R2.1.1").outcome == NOT_MET


@pytest.mark.parametrize("stop", [3.975, 3.99, 4.0, 4.03])
def test_a_stop_too_close_to_the_end_of_the_requirement_cannot_be_judged(stop):
    report = long_sag(stop=stop)
    assert report.finding("R1").outcome == CANNOT_JUDGE
    assert "too close" in report.finding("R1").note
    assert report.finding("R2.5").outcome == CANNOT_JUDGE
    assert report.finding("R2.1.1").outcome == CANNOT_JUDGE


def test_the_stop_and_the_end_of_the_requirement_each_carry_one_cycle():
    # The requirement ends at 4.0 s, give or take a cycle, and the stop is
    # read give or take a cycle, so the band that cannot be judged runs from
    # two cycles before 4.0 s to two cycles after it.
    assert long_sag(stop=3.96).finding("R1").outcome == NOT_MET
    assert long_sag(stop=3.97).finding("R1").outcome == CANNOT_JUDGE
    assert long_sag(stop=4.03).finding("R1").outcome == CANNOT_JUDGE
    assert long_sag(stop=4.04).finding("R1").outcome == MET


def test_a_partial_loss_after_the_requirement_ends_cannot_be_judged():
    report = long_sag(power=[(0.0, 100.0), (1.0, 60.0), (4.5, 40.0)])
    r1 = report.finding("R1")
    assert r1.outcome == CANNOT_JUDGE
    assert "does not show one moment" in r1.note


def stopping(voltage, stop, end=20.0):
    """Full power until `stop`, then no current to the end of the record."""
    return graded(voltage=voltage, end=end,
                  power=[(0.0, 100.0), (stop, 0.0)],
                  current=[(0.0, 0.25), (stop, 0.0)])


def test_a_stop_in_a_later_sag_is_not_excused_by_an_earlier_one():
    # The 4 s sag frees the plant from 4.0 s until voltage leaves the row
    # at 5.0 s. The plant rides through it, then stops in a small sag at
    # 30 s that it had to ride through.
    later = LONG + [(30.0, 0.85), (30.5, 1.0)]
    report = stopping(later, 30.1, end=40.0)
    r1 = report.finding("R1")
    assert r1.outcome == NOT_MET
    assert "stopped exchanging current at 30.100 s" in r1.note
    assert "required again from 5.000 s" in r1.note
    assert report.finding("R2.1.1").outcome == NOT_MET
    assert report.finding("R2.5").outcome == NOT_MET
    # The same small sag and stop with no earlier sag.
    alone = stopping([(0.0, 1.0), (30.0, 0.85), (30.5, 1.0)], 30.1, end=40.0)
    assert alone.finding("R1").outcome == NOT_MET
    assert "whole record" in alone.finding("R1").note


@pytest.mark.parametrize("stop", [8.0, 15.0])
def test_a_stop_once_voltage_is_back_to_normal_is_not_met(stop):
    # Item 11 puts the continuous operation region in the must Ride-through
    # zone, and item 7 frees a plant only at the voltage that ran out of
    # time. Back at 1.0 pu, the plant has to stay, inside the 10 seconds or
    # after them.
    r1 = stopping(LONG, stop).finding("R1")
    assert r1.outcome == NOT_MET
    assert f"stopped being required at {4.0 - CYCLE:.3f} s" in r1.note
    assert "required again from 5.000 s" in r1.note


def test_a_stop_as_voltage_leaves_the_row_carries_one_cycle():
    # Free for certain from 4.017 s until voltage leaves the row at 5.0 s.
    # The stop is read give or take a cycle.
    assert stopping(LONG, 4.98).finding("R1").outcome == MET
    assert stopping(LONG, 4.98).finding("R2.5").outcome == NOT_TESTED
    for stop in (4.985, 5.0, 5.015):
        r1 = stopping(LONG, stop).finding("R1")
        assert r1.outcome == CANNOT_JUDGE
        assert "required again to put the two in order" in r1.note
    assert stopping(LONG, 5.02).finding("R1").outcome == NOT_MET


def test_a_second_sag_in_the_same_row_frees_the_plant_from_its_start():
    twice = [(0.0, 1.0), (1.0, 0.6), (4.5, 1.0), (8.5, 0.6), (9.5, 1.0)]
    assert stopping(twice, 8.55).finding("R1").outcome == MET
    # Between the two sags voltage is back to normal.
    assert stopping(twice, 6.0).finding("R1").outcome == NOT_MET


def test_five_deviations_free_the_plant_until_the_first_leaves_the_window():
    # Item 9 counts deviations, not a voltage value, so the plant is free
    # while five still start within the 10 seconds up to that moment.
    dips = [(0.0, 1.0)]
    for k in range(5):
        dips += [(1.0 + k, 0.8), (1.1 + k, 1.0)]
    assert stopping(dips, 6.0).finding("R1").outcome == MET
    # The first started at 1.0 s, so from 11.0 s only four are in any 10
    # seconds ending then.
    assert stopping(dips, 11.0).finding("R1").outcome == CANNOT_JUDGE
    late = stopping(dips, 12.0).finding("R1")
    assert late.outcome == NOT_MET
    assert "required again from 11.000 s" in late.note


def test_a_swell_above_1_20_frees_the_plant_only_while_it_lasts():
    swell = [(0.0, 1.0), (2.0, 1.25), (2.05, 1.0)]
    assert stopping(swell, 2.025).finding("R1").outcome == MET
    assert stopping(swell, 2.045).finding("R1").outcome == CANNOT_JUDGE
    after = stopping(swell, 2.5).finding("R1")
    assert after.outcome == NOT_MET
    assert "required again from 2.050 s" in after.note


def test_more_than_four_deviations_in_ten_seconds_ends_the_requirement():
    dips = [(0.0, 1.0)]
    for k in range(5):
        dips += [(1.0 + k, 0.8), (1.1 + k, 1.0)]
    after = graded(voltage=dips, end=9.0,
                   power=[(0.0, 100.0), (5.5, 0.0)],
                   current=[(0.0, 0.25), (5.5, 0.0)])
    assert len(dict(after.measured)["Deviations"].split(";")) == 5
    assert after.finding("R1").outcome == MET
    assert "more than 4 deviations in 10 seconds" in after.finding("R1").note
    assert "at 5.000 s" in after.finding("R1").note
    before = graded(voltage=dips, end=9.0,
                    power=[(0.0, 100.0), (2.5, 0.0)],
                    current=[(0.0, 0.25), (2.5, 0.0)])
    assert before.finding("R1").outcome == NOT_MET
    four = graded(voltage=dips[:9], end=9.0,
                  power=[(0.0, 100.0), (5.5, 0.0)],
                  current=[(0.0, 0.25), (5.5, 0.0)])
    assert four.finding("R1").outcome == NOT_MET
    assert "whole record" in four.finding("R1").note


def test_two_stretches_less_than_a_cycle_apart_are_one_deviation():
    assert ev._joined([(1.0, 1.2), (1.21, 1.4), (1.5, 1.6)], CYCLE) == [
        (1.0, 1.4), (1.5, 1.6)]
    exactly = [(1.0, 1.2), (1.2 + CYCLE, 1.4)]
    assert ev._joined(exactly, CYCLE) == exactly
    assert ev._joined([], CYCLE) == []
    # Back in range for two samples, 10 ms, and out again.
    split = [(0.0, 1.0), (1.0, 0.45), (1.1, 1.0), (1.11, 0.45), (1.2, 1.0)]
    report = graded(voltage=split, end=4.0, power=HELD, current=FLOWING)
    assert dict(report.measured)["Deviations"] == "1.000 to 1.200 s"
    assert "1 deviation." in report.finding("R1").measured
    # Four samples, 20 ms, is more than a cycle.
    apart = [(0.0, 1.0), (1.0, 0.45), (1.1, 1.0), (1.12, 0.45), (1.2, 1.0)]
    report = graded(voltage=apart, end=4.0, power=HELD, current=FLOWING)
    assert "2 deviations." in report.finding("R1").measured


def test_frequency_outside_its_zone_ends_the_voltage_requirement():
    report = graded(
        voltage=[(0.0, 1.0), (1.0, 0.8), (1.2, 1.0)], end=8.0,
        frequency=[(0.0, 60.0), (3.0, 56.5)],
        power=[(0.0, 100.0), (4.0, 0.0)], current=[(0.0, 0.25), (4.0, 0.0)])
    r1 = report.finding("R1")
    assert r1.outcome == MET
    assert "Attachment 1, item 6" in r1.note


def test_frequency_back_in_its_zone_brings_back_the_voltage_requirement():
    # Frequency sits under 57.0 Hz, where the plant may trip, from 3 to 5 s.
    # Item 6 lifts Tables 1 and 2 only while it is there.
    stopping = dict(voltage=[(0.0, 1.0), (1.0, 0.8), (1.2, 1.0)], end=8.0,
                    frequency=[(0.0, 60.0), (3.0, 56.5), (5.0, 60.0)])
    inside = graded(power=[(0.0, 100.0), (4.0, 0.0)],
                    current=[(0.0, 0.25), (4.0, 0.0)], **stopping)
    assert inside.finding("R1").outcome == MET
    after = graded(power=[(0.0, 100.0), (7.0, 0.0)],
                   current=[(0.0, 0.25), (7.0, 0.0)], **stopping)
    r1 = after.finding("R1")
    assert r1.outcome == NOT_MET
    assert "required again from 5.000 s" in r1.note


def test_volts_per_hertz_still_frees_the_plant_to_the_end_of_the_record():
    # Volts per hertz runs past its allowance at 47 s and is back under 1.1
    # at 52 s. A stop at 54 s is still taken as allowed.
    report = graded(voltage=[(0.0, 1.0), (1.0, 0.8), (1.2, 1.0)],
                    high=[(0.0, 1.0), (1.0, 0.8), (1.2, 1.0), (2.0, 1.08),
                          (52.0, 1.0)],
                    frequency=[(0.0, 60.0), (2.0, 58.5), (52.0, 60.0)],
                    end=56.0, power=[(0.0, 100.0), (54.0, 0.0)],
                    current=[(0.0, 0.25), (54.0, 0.0)])
    assert report.finding("R1").outcome == MET


def test_volts_per_hertz_past_its_allowance_ends_the_requirement():
    # 1.08 pu at 58.5 Hz is 1.108 volts per hertz, held for 50 s.
    slow = dict(voltage=[(0.0, 1.0), (1.0, 0.8), (1.2, 1.0)],
                high=[(0.0, 1.0), (1.0, 0.8), (1.2, 1.0), (2.0, 1.08),
                      (52.0, 1.0)],
                frequency=[(0.0, 60.0), (2.0, 58.5), (52.0, 60.0)], end=56.0)
    report = graded(power=[(0.0, 100.0), (50.0, 0.0)],
                    current=[(0.0, 0.25), (50.0, 0.0)], **slow)
    assert report.finding("R1").outcome == MET
    assert "volts per hertz past the R1 allowance" in report.finding("R1").note
    assert "at 47.000 s" in report.finding("R1").note
    condition = {c.name: c for c in report.conditions}["volts per hertz"]
    assert condition.applies == YES
    assert "Highest 1.108 per unit" in condition.measured
    assert "above 1.1: 50.000 s" in condition.measured
    sooner = graded(power=[(0.0, 100.0), (30.0, 0.0)],
                    current=[(0.0, 0.25), (30.0, 0.0)], **slow)
    assert sooner.finding("R1").outcome == NOT_MET


def test_a_quiet_record_tests_nothing():
    report = graded(voltage=[(0.0, 1.0)], end=3.0, power=[(0.0, 100.0)],
                    current=FLOWING)
    assert {f.outcome for f in report.findings} == {NOT_TESTED}
    assert report.count(NOT_TESTED) == 8
    assert dict(report.measured)["Deviations"] == "none"


def test_a_stop_with_voltage_and_frequency_in_range_is_not_reported():
    report = graded(voltage=[(0.0, 1.0)], end=3.0,
                    power=[(0.0, 100.0), (1.0, 0.0)],
                    current=[(0.0, 0.25), (1.0, 0.0)])
    assert {found.outcome for found in report.findings} == {NOT_TESTED}
    assert "Current stopped at" not in dict(report.measured)


# -------------------------------------------------------------- R2.1.1, R2.5

@pytest.mark.parametrize("back_after, outcome", [
    (0.5, MET), (0.98, MET), (0.99, CANNOT_JUDGE), (1.005, CANNOT_JUDGE),
    (1.015, CANNOT_JUDGE), (1.02, NOT_MET), (1.5, NOT_MET)])
def test_real_power_has_one_second_to_come_back(back_after, outcome):
    power = [(0.0, 100.0), (1.0, 45.0), (1.2 + back_after, 100.0)]
    r25 = sag(power=power).finding("R2.5")
    assert r25.outcome == outcome
    assert "Voltage returned at 1.200 s" in r25.measured
    assert f"{back_after:.3f} s later" in r25.measured


def test_power_that_never_comes_back():
    r25 = sag(power=SHORT).finding("R2.5")
    assert r25.outcome == NOT_MET
    assert "did not reach its level" in r25.measured
    assert "stood at 60.0% of 100.0 MW" in r25.measured


def test_r25_waits_for_the_record_to_cover_the_second():
    assert sag(power=SHORT, end=2.2).finding("R2.5").outcome == CANNOT_JUDGE
    assert sag(power=SHORT, end=2.25).finding("R2.5").outcome == NOT_MET


def test_power_that_comes_back_and_does_not_stay_is_not_restored():
    power = [(0.0, 100.0), (1.0, 45.0), (1.3, 100.0), (1.8, 50.0)]
    r25 = sag(power=power).finding("R2.5")
    assert r25.outcome == NOT_MET
    assert "0.100 s later, then stood at 50.0% of 100.0 MW" in r25.measured
    assert "did not stay there" in r25.note


def test_a_stated_restoration_time_replaces_the_second():
    power = [(0.0, 100.0), (1.0, 45.0), (2.7, 100.0)]
    assert sag(power=power).finding("R2.5").outcome == NOT_MET
    slower = sag(power=power, facts=stated(restoration_seconds=2.0))
    assert slower.finding("R2.5").outcome == MET
    assert "You stated 2 s" in slower.finding("R2.5").note
    assert slower.finding("R2.1.1").outcome == MET


def test_a_stated_lower_level_after_the_event_is_the_level_to_reach():
    power = [(0.0, 100.0), (1.0, 45.0), (1.4, 70.0)]
    assert sag(power=power).finding("R2.5").outcome == NOT_MET
    lower = sag(power=power, facts=stated(post_event_level_mw=70.0))
    assert lower.finding("R2.5").outcome == MET
    assert lower.finding("R1").outcome == MET
    assert "of 70.0 MW" in lower.finding("R1").measured


STOPPED = dict(power=[(0.0, 100.0), (1.0, 45.0), (1.08, 0.0)],
               current=[(0.0, 0.25), (1.08, 0.0)])
POWER_CLAUSES = ("R1", "R2.1.1", "R2.5")


def test_a_frequency_excursion_during_recovery_is_excepted():
    moved = [(0.0, 60.0), (1.5, 58.5)]
    report = sag(power=SHORT, frequency=moved)
    for clause, where in (("R1", "after the event"),
                          ("R2.1.1", "at that moment"),
                          ("R2.5", "during the recovery")):
        found = report.finding(clause)
        assert found.outcome == CANNOT_JUDGE
        assert f"Frequency read 58.500 Hz {where}" in found.note
        assert "Footnotes 5 and 8" in found.note


def test_real_power_is_left_to_the_frequency_controller_outside_its_dead_band():
    # 60.10 Hz is inside the range Table 3 allows continuously and outside
    # a dead band of 0.036 Hz. A plant on droop lowers Real Power there.
    high = [(0.0, 60.0), (1.5, 60.1)]
    report = sag(power=SHORT, frequency=high)
    for clause in POWER_CLAUSES:
        found = report.finding(clause)
        assert found.outcome == CANNOT_JUDGE
        assert "60.100 Hz" in found.note
        assert "stated dead band of 0.036 Hz" in found.note
    assert report.finding("R3").outcome == NOT_TESTED
    low = sag(power=SHORT, frequency=[(0.0, 60.0), (1.5, 59.9)])
    for clause in POWER_CLAUSES:
        assert low.finding(clause).outcome == CANNOT_JUDGE
        assert "59.900 Hz" in low.finding(clause).note
    # Inside the dead band the shortfall stands.
    near = sag(power=SHORT, frequency=[(0.0, 60.0), (1.5, 60.03)])
    # A wider stated dead band takes 60.10 Hz in.
    wide = sag(power=SHORT, frequency=high,
               facts=stated(frequency_dead_band=0.2))
    for clause in POWER_CLAUSES:
        assert near.finding(clause).outcome == NOT_MET
        assert wide.finding(clause).outcome == NOT_MET


def test_without_a_stated_dead_band_a_shortfall_is_not_judged():
    unstated = stated(frequency_dead_band=None)
    report = sag(power=SHORT, facts=unstated)
    for clause in POWER_CLAUSES:
        found = report.finding(clause)
        assert found.outcome == CANNOT_JUDGE
        assert "No frequency_dead_band was stated" in found.note
    kept = sag(facts=unstated)
    for clause in POWER_CLAUSES:
        assert kept.finding(clause).outcome == MET


def test_a_plant_that_stopped_is_not_following_its_frequency_controller():
    for more in (dict(facts=stated(frequency_dead_band=None)),
                 dict(frequency=[(0.0, 60.0), (1.5, 60.1)])):
        report = sag(**STOPPED, **more)
        for clause in POWER_CLAUSES:
            found = report.finding(clause)
            assert found.outcome == NOT_MET
            assert "frequency" not in found.note.lower()


def test_a_shortfall_with_no_frequency_measured_is_not_judged():
    quantities = replace(measured(voltage=SAG, end=4.0, power=SHORT,
                                  current=FLOWING),
                         frequency=None, frequency_cycles=None)
    r1 = ev.grade_event(quantities, stated()).finding("R1")
    assert r1.outcome == CANNOT_JUDGE
    assert "Frequency was not measured after the event" in r1.note


def test_available_power_falling_keeps_r25_from_a_verdict():
    report = sag(power=SHORT, facts=stated(available_power_fell=True))
    assert report.finding("R2.5").outcome == CANNOT_JUDGE
    assert report.finding("R2.1.1").outcome == CANNOT_JUDGE


def test_only_a_return_with_a_clear_second_after_it_is_judged():
    twice = [(0.0, 1.0), (1.0, 0.45), (1.2, 1.0), (1.7, 0.45), (1.9, 1.0)]
    power = [(0.0, 100.0), (1.0, 45.0), (1.2, 60.0), (1.7, 45.0), (1.9, 100.0)]
    r25 = graded(voltage=twice, end=5.0, power=power,
                 current=FLOWING).finding("R2.5")
    assert r25.outcome == MET
    assert "Voltage returned at 1.900 s" in r25.measured


def test_real_power_has_to_hold_once_it_is_back():
    dipped = [(0.0, 100.0), (1.0, 45.0), (1.3, 100.0), (3.0, 50.0), (3.5, 100.0)]
    report = sag(power=dipped, end=5.0)
    assert report.finding("R2.5").outcome == MET
    assert report.finding("R1").outcome == MET
    r211 = report.finding("R2.1.1")
    assert r211.outcome == NOT_MET
    assert "50.0% of 100.0 MW, at 3.000 s" in r211.measured
    assert sag(end=5.0).finding("R2.1.1").outcome == MET


def test_r211_needs_samples_after_the_second_allowed():
    report = sag(end=2.2)
    assert report.finding("R2.1.1").outcome == CANNOT_JUDGE
    assert report.finding("R2.5").outcome == MET


def test_a_plant_that_was_absorbing_power_is_judged_on_that_side():
    charging = [(0.0, -50.0), (1.0, -20.0), (1.2, -50.0)]
    assert sag(power=charging).finding("R2.5").outcome == MET
    weak = [(0.0, -50.0), (1.0, -20.0), (1.2, -30.0)]
    report = sag(power=weak)
    assert report.finding("R2.5").outcome == NOT_MET
    assert "60.0% of -50.0 MW" in report.finding("R1").measured


# ------------------------------------------------- R2.1.2, R2.1.3, R2.2, R2.3.1

def test_the_current_clauses_show_current_and_give_no_verdict():
    finding = sag(current=[(0.0, 0.25), (1.0, 0.5), (1.2, 0.25)]).finding(
        "R2.1.2, R2.1.3, R2.2")
    assert finding.outcome == CANNOT_JUDGE
    assert "0.500 to 0.500 kA" in finding.measured
    assert "Before the event: 0.250 kA" in finding.measured
    assert "not in a recorder file" in finding.note
    stopped = sag(current=[(0.0, 0.25), (1.08, 0.0), (1.2, 0.25)]).finding(
        "R2.1.2, R2.1.3, R2.2")
    assert stopped.outcome == CANNOT_JUDGE
    assert "No current on any phase for 0.120 s of that time" in stopped.measured
    assert sag(current=None, power=None).finding(
        "R2.1.2, R2.1.3, R2.2").measured == "No current channels."


DEEP = [(0.0, 1.0), (1.0, 0.05), (1.15, 1.0)]


def blocking(restart_after, end=4.0, **more):
    """Voltage in the permissive region for 0.15 s. Current is blocked from
    the start of it until `restart_after` seconds after voltage is back."""
    current = [(0.0, 0.25), (1.0, 0.0)]
    power = [(0.0, 100.0), (1.0, 0.0)]
    if restart_after is not None:
        current.append((1.15 + restart_after, 0.25))
        power.append((1.15 + restart_after, 100.0))
    return graded(voltage=DEEP, end=end, power=power, current=current, **more)


@pytest.mark.parametrize("cycles, outcome", [
    (3.0, MET), (3.9, MET), (4.5, CANNOT_JUDGE), (5.7, CANNOT_JUDGE),
    (6.3, NOT_MET), (9.0, NOT_MET)])
def test_current_has_five_cycles_to_restart(cycles, outcome):
    delay = round(cycles * CYCLE / STEP) * STEP
    r231 = blocking(delay).finding("R2.3.1")
    assert r231.outcome == outcome
    assert "Voltage came back at 1.150 s" in r231.measured
    assert f"{delay * 60.0:.1f} cycles later" in r231.measured


def test_current_that_never_restarts():
    assert blocking(None).finding("R2.3.1").outcome == NOT_MET
    soon = blocking(None, end=1.2).finding("R2.3.1")
    assert soon.outcome == CANNOT_JUDGE
    assert "had not restarted 3.0 cycles later" in soon.measured


def test_current_that_had_stopped_before_the_sag_is_not_judged_on_r231():
    report = graded(voltage=[(0.0, 1.0), (2.0, 0.05), (2.15, 1.0)], end=6.0,
                    power=[(0.0, 100.0), (0.5, 0.0)],
                    current=[(0.0, 0.25), (0.5, 0.0)])
    r231 = report.finding("R2.3.1")
    assert r231.outcome == CANNOT_JUDGE
    assert "already under the stated floor at 0.500 s" in r231.measured
    assert "this voltage deviation started at 2.000 s" in r231.measured
    assert "not in the record" in r231.note
    # Two samples before the sag is inside one cycle, and is taken with it.
    close = graded(voltage=DEEP, end=4.0, power=[(0.0, 100.0), (0.99, 0.0)],
                   current=[(0.0, 0.25), (0.99, 0.0)])
    assert close.finding("R2.3.1").outcome == NOT_MET


def test_current_that_restarts_before_voltage_is_back():
    report = graded(voltage=DEEP, end=4.0,
                    power=[(0.0, 100.0), (1.0, 0.0), (1.1, 100.0)],
                    current=[(0.0, 0.25), (1.0, 0.0), (1.1, 0.25)])
    r231 = report.finding("R2.3.1")
    assert r231.outcome == MET
    assert "before voltage came back" in r231.measured


def test_r231_is_only_about_the_permissive_region():
    assert sag().finding("R2.3.1").outcome == NOT_TESTED
    kept = graded(voltage=DEEP, end=4.0, power=HELD, current=FLOWING)
    assert kept.finding("R2.3.1").outcome == NOT_TESTED
    assert "did not fall below the stated floor" in kept.finding(
        "R2.3.1").measured
    unstated = blocking(0.05, facts=stated(no_current_below=None))
    assert unstated.finding("R2.3.1").outcome == CANNOT_JUDGE


def test_restart_is_timed_from_the_lowest_phase_leaving_the_permissive_region():
    # One phase at 0.05 pu, positive sequence at 0.60 pu throughout.
    report = graded(voltage=DEEP, sequence=[(0.0, 1.0), (1.0, 0.6), (1.15, 1.0)],
                    end=4.0, power=[(0.0, 100.0), (1.0, 0.0), (1.2, 100.0)],
                    current=[(0.0, 0.25), (1.0, 0.0), (1.2, 0.25)])
    r231 = report.finding("R2.3.1")
    assert r231.outcome == MET
    assert "Voltage came back at 1.150 s" in r231.measured
    assert "3.0 cycles later" in r231.measured


# ----------------------------------------------------------------------- R2.4

@pytest.mark.parametrize("overshoot, outcome, words", [
    ([(1.2, 1.0)], MET, "1.000 pu"),
    ([(1.2, 1.15), (1.7, 1.0)], MET, "1.150 pu"),
    ([(1.2, 1.15), (2.7, 1.0)], CANNOT_JUDGE, "1.500 s against 1.000 s"),
    ([(1.2, 1.25), (1.25, 1.0)], CANNOT_JUDGE, "Row > 1.20 pu"),
])
def test_high_voltage_after_recovery(overshoot, outcome, words):
    high = [(0.0, 1.0), (1.0, 0.45), *overshoot]
    r24 = sag(high=high).finding("R2.4")
    assert r24.outcome == outcome
    assert words in r24.measured


def test_r24_needs_a_sag_and_a_recovery():
    swell = graded(voltage=[(0.0, 1.0)], high=[(0.0, 1.0), (1.0, 1.15),
                                               (1.2, 1.0)],
                   end=3.0, power=[(0.0, 100.0)], current=FLOWING)
    assert swell.finding("R2.4").outcome == NOT_TESTED
    open_ended = graded(voltage=[(0.0, 1.0), (1.0, 0.45)], end=1.5, power=HELD,
                        current=FLOWING)
    assert open_ended.finding("R2.4").outcome == CANNOT_JUDGE


# ------------------------------------------------------------------------- R3

DROOP = [(0.0, 60.0), (1.0, 60.0), (4.0, 58.5), (9.0, 58.5)]


def frequency_event(stop=None, power=None, end=9.0, points=DROOP, facts=None,
                    **more):
    current = FLOWING if stop is None else [(0.0, 0.25), (stop, 0.0)]
    power = power or ([(0.0, 100.0)] if stop is None
                      else [(0.0, 100.0), (stop, 0.0)])
    return graded(facts, voltage=[(0.0, 1.0)], end=end, power=power,
                  current=current, frequency=sloped(points, end), **more)


def test_riding_through_a_frequency_excursion():
    report = frequency_event()
    r3 = report.finding("R3")
    assert r3.outcome == MET
    assert "58.500 to 60.000 Hz" in r3.measured
    assert "0.50 Hz/second" in r3.measured
    assert report.finding("R1").outcome == NOT_TESTED
    row = next(r for r in report.frequency_rows if r.row == "< 58.8")
    # 0.5 Hz/second down from 60 Hz at 1.0 s passes 58.8 Hz at 3.4 s.
    assert row.measured == pytest.approx(9.0 - 3.4, abs=0.006)


def test_stopping_in_a_frequency_excursion_inside_the_zone():
    r3 = frequency_event(stop=6.0).finding("R3")
    assert r3.outcome == NOT_MET
    assert "required for the whole record" in r3.note


def test_a_fast_frequency_change_ends_the_r3_requirement():
    fast = [(0.0, 60.0), (1.0, 60.0), (1.25, 58.5), (9.0, 58.5)]
    r3 = frequency_event(stop=3.0, points=fast).finding("R3")
    assert r3.outcome == MET
    assert "6.00 Hz/second" in r3.measured
    assert "after ride-through stopped being required" in r3.note
    # The slower fall of DROOP passes 58.8 Hz at 3.4 s and stays under 5
    # Hz/second, so a stop after that is inside the requirement.
    slow = frequency_event(stop=4.0).finding("R3")
    assert slow.outcome == NOT_MET


def test_a_stop_before_frequency_leaves_its_continuous_range_is_not_judged():
    # DROOP reads exactly 58.8 Hz at 3.4 s, which is still in the continuous
    # row, so the first sample outside it is 3.405 s. At 3.0 s it reads 59.0.
    early = frequency_event(stop=3.0).finding("R3")
    assert early.outcome == CANNOT_JUDGE
    assert "stopped exchanging current at 3.000 s, before frequency left" in (
        early.note)
    assert "continuous range at 3.405 s" in early.note
    assert "Frequency read 59.000 Hz at that moment" in early.note
    assert "is not in the record" in early.note
    # Seven cycles is the frequency measuring window and one more. A stop
    # closer to the excursion than that is taken with it.
    near = frequency_event(stop=3.3).finding("R3")
    assert near.outcome == NOT_MET
    # A plant that was off from the first half second, frequency still flat.
    long_before = frequency_event(stop=0.5).finding("R3")
    assert long_before.outcome == CANNOT_JUDGE
    assert "Frequency read 60.000 Hz" in long_before.note


def test_of_the_claimed_conditions_only_a_hardware_limitation_reaches_r3():
    assert frequency_event(stop=6.0).finding("R3").outcome == NOT_MET
    hardware = frequency_event(stop=6.0, facts=stated(
        exceptions=(ev.HARDWARE_LIMITATION,))).finding("R3")
    assert hardware.outcome == CANNOT_JUDGE
    assert "On the record alone this would be not met" in hardware.note
    assert "hardware limitation under R4" in hardware.note
    fault = frequency_event(stop=6.0, facts=stated(
        exceptions=(ev.FAULT_CLEARING,))).finding("R3")
    assert fault.outcome == NOT_MET


def test_exactly_five_hertz_a_second_is_within_the_r3_limit():
    # 60 to 58.5 Hz in 0.3 s is 5 Hz/second, which R3 still covers.
    level = [(0.0, 60.0), (1.0, 60.0), (1.3, 58.5), (9.0, 58.5)]
    r3 = frequency_event(stop=3.0, points=level).finding("R3")
    assert "5.00 Hz/second" in r3.measured
    assert r3.outcome == NOT_MET
    assert "required for the whole record" in r3.note


def test_frequency_leaving_its_zone_ends_the_r3_requirement():
    deep = [(0.0, 60.0), (1.0, 60.0), (5.0, 56.0), (9.0, 56.0)]
    report = frequency_event(stop=8.0, points=deep)
    assert report.finding("R3").outcome == MET
    # 1 Hz/second down from 60 Hz at 1.0 s passes 57.0 Hz at 4.0 s.
    row = next(r for r in report.frequency_rows if r.row == "< 57.0")
    assert row.early == pytest.approx(4.0, abs=0.006)
    assert frequency_event(stop=3.0, points=deep).finding("R3").outcome == NOT_MET


def test_a_frequency_row_frees_the_plant_only_while_frequency_is_in_it():
    # 1 Hz/second down from 60 Hz passes 57.0 Hz at 4.0 s; back up at the
    # same rate it leaves the row under 57.0 Hz at 7.0 s.
    dip = [(0.0, 60.0), (1.0, 60.0), (5.0, 56.0), (6.0, 56.0), (10.0, 60.0),
           (14.0, 60.0)]
    inside = frequency_event(stop=6.5, points=dip, end=14.0).finding("R3")
    assert inside.outcome == MET
    for stop in (8.0, 12.0):
        later = frequency_event(stop=stop, points=dip, end=14.0).finding("R3")
        assert later.outcome == NOT_MET, stop
        assert "required again from 7.000 s" in later.note
    # Seven cycles either side of the moment it left the row.
    near = frequency_event(stop=7.05, points=dip, end=14.0).finding("R3")
    assert near.outcome == CANNOT_JUDGE


def test_time_outside_the_continuous_range_adds_up_over_ten_minutes():
    # Two stretches under 58.8 Hz, 100 s apart. The first holds about 199 s,
    # so the 299 s run out about 100 s into the second (note 5).
    twice = [(0.0, 60.0), (10.0, 60.0), (11.0, 58.5), (210.0, 58.5),
             (211.0, 60.0), (310.0, 60.0), (311.0, 58.5), (500.0, 58.5),
             (501.0, 60.0), (520.0, 60.0)]
    report = frequency_event(stop=450.0, points=twice, end=520.0)
    assert report.finding("R3").outcome == MET
    row = next(r for r in report.frequency_rows if r.row == "< 58.8")
    assert row.early == pytest.approx(410.4, abs=0.2)
    assert row.released[0][1] == pytest.approx(500.2, abs=0.01)
    short = frequency_event(stop=380.0, points=twice, end=520.0)
    assert short.finding("R3").outcome == NOT_MET
    back = frequency_event(stop=510.0, points=twice, end=520.0).finding("R3")
    assert back.outcome == NOT_MET
    assert "required again from 500.2" in back.note


# 1.5 Hz/second down from 60 Hz at 10 s: the first sample under 58.8 Hz is
# at 10.805 s, so the 299 s run out at 309.805 s, give or take the
# frequency measuring window and one cycle, 309.688 to 309.922 s. At 330 s
# frequency falls on into the row under 57.0 Hz, crossing it at 330.75 s.
LONG_LOW = [(0.0, 60.0), (10.0, 60.0), (11.0, 58.5), (330.0, 58.5),
            (331.0, 56.5), (360.0, 56.5)]


def test_a_stop_as_a_frequency_row_runs_out_carries_the_measuring_window():
    def r3(stop):
        return frequency_event(stop=stop, points=LONG_LOW,
                               end=360.0).finding("R3").outcome
    assert r3(309.3) == NOT_MET
    assert r3(309.85) == CANNOT_JUDGE
    assert r3(310.2) == MET
    # Straight from one row that frees the plant into the next.
    assert r3(330.75) == MET


def test_a_stop_as_frequency_frees_the_voltage_requirement_carries_a_cycle():
    def r1(stop):
        return graded(voltage=[(0.0, 1.0), (1.0, 0.8), (1.2, 1.0)], end=360.0,
                      frequency=sloped(LONG_LOW, 360.0),
                      power=[(0.0, 100.0), (stop, 0.0)],
                      current=[(0.0, 0.25), (stop, 0.0)]).finding("R1").outcome
    assert r1(309.4) == NOT_MET
    assert r1(309.85) == CANNOT_JUDGE
    assert r1(310.2) == MET


def test_time_outside_the_range_more_than_ten_minutes_back_does_not_count():
    # About 199 s under 58.8 Hz, then 500 s at 60 Hz, then 188 s under it
    # again. No 10 minutes hold 299 s, so nothing frees the plant.
    apart = [(0.0, 60.0), (10.0, 60.0), (11.0, 58.5), (210.0, 58.5),
             (211.0, 60.0), (710.0, 60.0), (711.0, 58.5), (900.0, 58.5)]
    report = frequency_event(stop=850.0, points=apart, end=900.0)
    assert report.finding("R3").outcome == NOT_MET
    row = next(r for r in report.frequency_rows if r.row == "< 58.8")
    assert row.early is None


def test_a_fast_rate_of_change_still_frees_the_plant_to_the_end_of_the_record():
    # 6 Hz/second at 1 s, then back to 60 Hz slowly. A stop at 7 s, with
    # frequency back in range, is still taken as allowed.
    fast_and_back = [(0.0, 60.0), (1.0, 60.0), (1.25, 58.5), (3.0, 58.5),
                     (5.0, 60.0), (9.0, 60.0)]
    r3 = frequency_event(stop=7.0, points=fast_and_back).finding("R3")
    assert r3.outcome == MET


def test_r3_says_what_it_is_missing():
    assert graded(voltage=[(0.0, 1.0)], end=3.0, power=[(0.0, 100.0)],
                  current=FLOWING).finding("R3").outcome == NOT_TESTED
    no_period = frequency_event(facts=stated(rocof_period=None)).finding("R3")
    assert no_period.outcome == CANNOT_JUDGE
    assert "rocof_period" in no_period.note
    no_floor = frequency_event(facts=stated(no_current_below=None)).finding("R3")
    assert no_floor.outcome == CANNOT_JUDGE
    away = frequency_event(power=[(0.0, 100.0), (4.0, 80.0)]).finding("R3")
    assert away.outcome == CANNOT_JUDGE
    assert "footnote 5" in away.note
    # Current alone does not show that all of the plant kept operating.
    no_level = frequency_event(facts=stated(power_tolerance=None)).finding("R3")
    assert no_level.outcome == CANNOT_JUDGE
    assert "Whether all of it kept operating is not known" in no_level.note
    fell_first = frequency_event(power=[(0.0, 100.0), (3.0, 80.0)]).finding("R3")
    assert fell_first.outcome == CANNOT_JUDGE
    assert "moved between 80.0 and 100.0 MW" in fell_first.note
    quantities = replace(measured(voltage=[(0.0, 1.0)], end=3.0), frequency=None,
                         frequency_cycles=None)
    assert ev.grade_event(quantities, stated()).finding(
        "R3").outcome == CANNOT_JUDGE


def test_a_stop_with_both_voltage_and_frequency_moving_is_not_pinned_on_r3():
    report = graded(voltage=[(0.0, 1.0), (1.0, 0.45), (1.2, 1.0)], end=9.0,
                    frequency=sloped(DROOP, 9.0),
                    power=[(0.0, 100.0), (6.0, 0.0)],
                    current=[(0.0, 0.25), (6.0, 0.0)])
    r3 = report.finding("R3")
    assert r3.outcome == CANNOT_JUDGE
    assert "which of the two" in r3.note


def test_frequency_is_not_read_through_a_fault():
    # A blip to 56 Hz that sits inside the sag is left out.
    blip = [(0.0, 60.0), (1.0, 56.0), (1.2, 60.0)]
    report = sag(frequency=blip)
    assert report.finding("R3").outcome == NOT_TESTED
    assert "60.000 to 60.000 Hz" in report.finding("R3").measured
    assert report.finding("R1").outcome == MET
    assert all(row.state == "inside" for row in report.frequency_rows)


def test_rate_of_change_is_not_read_through_a_fault():
    step = [(0.0, 60.0), (1.1, 59.5)]
    report = sag(frequency=step, end=6.0)
    assert dict(report.measured)["Fastest rate of change of frequency"] == (
        "0.00 Hz/second")


# ----------------------------------------------------------------- conditions

def test_the_four_conditions_are_listed_in_the_order_of_the_standard():
    report = sag(facts=stated(angle_period=0.05), angle=[(0.0, 0.0), (1.0, 12.0)])
    assert [c.name for c in report.conditions] == [
        ev.FAULT_CLEARING, ev.HARDWARE_LIMITATION, ev.NON_FAULT_SWITCHING,
        "volts per hertz"]
    assert [c.applies for c in report.conditions] == [NO, NO, NO, NO]
    jump = report.conditions[2]
    assert "Not claimed. Largest change 12.0 degrees, at 1.000 s" in jump.measured


def test_a_claimed_condition_cannot_be_confirmed_from_a_record():
    report = sag(facts=stated(exceptions=(ev.FAULT_CLEARING,), angle_period=0.05),
                 angle=[(0.0, 0.0), (1.0, 40.0)])
    first, second, third, fourth = report.conditions
    assert (first.applies, first.measured) == (CANNOT_JUDGE, "Claimed.")
    assert second.applies == NO
    assert third.applies == CANNOT_JUDGE
    assert "40.0 degrees" in third.measured
    assert "covers only a non-fault switching event" in third.note
    assert fourth.applies == NO


def test_conditions_that_were_not_measured_say_so():
    report = sag()
    assert report.conditions[2].applies == CANNOT_JUDGE
    assert "Not measured" in report.conditions[2].measured
    quantities = replace(measured(voltage=SAG, end=3.0), frequency=None,
                         frequency_cycles=None)
    without = ev.grade_event(quantities, stated())
    assert without.conditions[3].applies == CANNOT_JUDGE


# -------------------------------------------------------------- what is stated

def test_facts_are_checked():
    with pytest.raises(ValueError, match="unknown exception"):
        stated(exceptions=("weather",))
    with pytest.raises(ValueError, match="at least 0.1 second"):
        stated(rocof_period=0.05)
    with pytest.raises(ValueError, match="power_tolerance is a fraction"):
        stated(power_tolerance=5.0)
    with pytest.raises(ValueError, match="no_current_below is a fraction"):
        stated(no_current_below=0.0)
    with pytest.raises(ValueError, match="restoration_seconds"):
        stated(restoration_seconds=0.0)
    for wrong in (0.0, -0.036, 1.2, 3.6):
        with pytest.raises(ValueError, match="frequency_dead_band is in hertz"):
            stated(frequency_dead_band=wrong)
    assert stated(frequency_dead_band=1.19).frequency_dead_band == 1.19
    assert stated(rocof_period=0.1).rocof_period == 0.1


def test_quantities_are_checked():
    good = measured(voltage=SAG, end=3.0, power=HELD, current=FLOWING)
    other = held(SAG, 2.0)
    with pytest.raises(ValueError, match="low and high"):
        ev.grade_event(replace(good, high=other), stated())
    with pytest.raises(ValueError, match="sequence is not"):
        ev.grade_event(replace(good, sequence=other), stated())
    with pytest.raises(ValueError, match="both current_low and current_high"):
        ev.grade_event(replace(good, current_low=None), stated())
    with pytest.raises(ValueError, match="two current traces"):
        ev.grade_event(replace(good, current_low=held(FLOWING, 2.0)), stated())
    with pytest.raises(ValueError, match="frequency_cycles"):
        ev.grade_event(replace(good, frequency_cycles=None), stated())


def test_the_report_carries_what_was_stated_and_measured():
    report = sag(facts=stated(angle_period=0.05, restoration_seconds=2.0,
                              post_event_level_mw=90.0))
    said = dict(report.stated)
    assert said["Table"] == T2.name
    assert said["Frequency measured over"] == "6 cycles"
    assert said["Rate of change averaged over"] == "0.100 s"
    assert said["Phase angle change taken over"] == "0.050 s"
    assert said["Real Power counts as restored within"] == (
        "5.0% of its level before the event")
    assert said["No current means below"] == (
        "5.0% of the current before the event")
    assert said["Frequency controller dead band"] == (
        "0.036 Hz either side of nominal")
    assert said["Restoration time required of this plant"] == "2 s"
    assert said["Real Power level required after the event"] == "90 MW"
    assert said["Available Real Power fell during the event"] == "no"
    assert said["Conditions claimed"] == "none"
    seen = dict(report.measured)
    assert seen["Lowest phase voltage"] == "0.450 pu"
    assert seen["Deviations"] == "1.000 to 1.200 s"
    assert seen["Real Power before the event"].startswith("100.0 MW")
    assert report.table == T2.name
    assert "PRC-029-2" in report.standard
    assert len(report.cautions) == 4
    with pytest.raises(KeyError):
        report.finding("R9")


def test_unstated_choices_are_shown_as_not_stated():
    said = dict(sag(facts=ev.Facts(name="bare", table=T2)).stated)
    assert said["Rate of change averaged over"] == "not stated"
    assert said["Real Power counts as restored within"] == "not stated"
    assert said["Frequency controller dead band"] == "not stated"
    assert said["No current means below"] == "not stated"


# ------------------------------------------------------ through a recorder file

VOLTS = ("VA", "VB", "VC")
AMPS = ("IA", "IB", "IC")


def recorded(megawatts, voltage_pu=((0.0, 1.0), (0.3, 0.45), (0.5, 1.0)),
             duration=2.5, **more):
    record = rec.synthetic_recording(
        sample_rate=1920.0, duration=duration, nominal_frequency=60.0,
        nominal_kv=230.0, voltage_pu=list(voltage_pu), megawatts=megawatts,
        **more)
    return ev.measure(record, voltages=VOLTS, currents=AMPS, nominal_kv=230.0,
                      basis=rec.PHASE_TO_NEUTRAL, frequency_cycles=6)


def test_measuring_a_record():
    q = recorded([(0.0, 100.0)])
    assert q.low.minimum() == pytest.approx(0.45, abs=1e-9)
    assert q.sequence.minimum() == pytest.approx(0.45, abs=1e-9)
    assert q.power.at(0.2) == pytest.approx(100.0, abs=1e-9)
    # 100 MW at 230 kV is 0.251 kA a phase.
    assert q.current_high.at(0.2) == pytest.approx(
        100.0 / (math.sqrt(3.0) * 230.0), abs=1e-9)
    assert q.current_low.at(0.2) == pytest.approx(q.current_high.at(0.2))
    assert q.frequency.at(1.0) == pytest.approx(60.0, abs=1e-6)
    assert q.frequency_cycles == 6
    assert dict(q.described)["Length"] == "2.500 s at 1920 samples a second"
    assert list(q.sequence.times) == list(q.low.times)


def test_the_voltage_channels_have_to_share_a_unit():
    record = rec.synthetic_recording(
        sample_rate=1920.0, duration=0.5, nominal_frequency=60.0,
        nominal_kv=230.0, voltage_pu=[(0.0, 1.0)])
    va = record.channel("VA")
    in_volts = replace(va, values=tuple(v * 1000.0 for v in va.values), unit="V")
    mixed = replace(record, channels=(in_volts, *record.channels[1:]))
    with pytest.raises(ValueError, match="not in one unit"):
        ev.measure(mixed, voltages=VOLTS, nominal_kv=230.0,
                   basis=rec.PHASE_TO_NEUTRAL, frequency_cycles=6)
    all_volts = replace(record, channels=tuple(
        replace(ch, values=tuple(v * 1000.0 for v in ch.values), unit="V")
        if ch.name in VOLTS else ch for ch in record.channels))
    q = ev.measure(all_volts, voltages=VOLTS, nominal_kv=230.0,
                   basis=rec.PHASE_TO_NEUTRAL, frequency_cycles=6)
    assert q.sequence.at(0.2) == pytest.approx(1.0, abs=1e-9)
    assert q.low.at(0.2) == pytest.approx(1.0, abs=1e-9)


def test_current_transformers_that_point_the_other_way():
    record = rec.synthetic_recording(
        sample_rate=1920.0, duration=0.5, nominal_frequency=60.0,
        nominal_kv=230.0, voltage_pu=[(0.0, 1.0)], megawatts=[(0.0, 100.0)])
    q = ev.measure(record, voltages=VOLTS, currents=AMPS, nominal_kv=230.0,
                   basis=rec.PHASE_TO_NEUTRAL, frequency_cycles=6,
                   current_sign=-1.0)
    assert q.power.at(0.2) == pytest.approx(-100.0, abs=1e-9)


def test_a_recorded_event_that_rides_through():
    report = ev.grade_event(recorded([(0.0, 100.0), (0.3, 45.0), (0.5, 100.0)]),
                            stated(angle_period=0.05))
    assert report.finding("R1").outcome == MET
    assert report.finding("R2.5").outcome == MET
    assert report.finding("R2.1.1").outcome == MET
    assert report.count(NOT_MET) == 0


def test_a_recorded_event_that_stops_in_the_sag():
    report = ev.grade_event(recorded([(0.0, 100.0), (0.3, 45.0), (0.38, 0.0)]),
                            stated())
    assert report.finding("R1").outcome == NOT_MET
    assert report.finding("R2.5").outcome == NOT_MET
    stopped = float(dict(report.measured)["Current stopped at"].split()[0])
    assert 0.38 < stopped < 0.38 + CYCLE + 1e-3


def test_a_recorded_restart_after_blocking():
    deep = ((0.0, 1.0), (0.3, 0.05), (0.45, 1.0))
    quick = ev.grade_event(recorded(
        [(0.0, 100.0), (0.3, 0.0), (0.5, 100.0)], voltage_pu=deep), stated())
    assert quick.finding("R2.3.1").outcome == MET
    slow = ev.grade_event(recorded(
        [(0.0, 100.0), (0.3, 0.0), (0.6, 100.0)], voltage_pu=deep), stated())
    assert slow.finding("R2.3.1").outcome == NOT_MET


def test_a_recorded_phase_jump_is_measured():
    report = ev.grade_event(recorded([(0.0, 100.0)], phase_jump=(0.3, 31.0)),
                            stated(angle_period=2.0 * CYCLE))
    assert "31.0 degrees" in report.conditions[2].measured
    assert report.conditions[2].applies == CANNOT_JUDGE


def test_a_phase_angle_change_does_not_split_a_recorded_deviation():
    # A 20 degree change as the sag starts makes one phase read back above
    # 0.90 pu for a fraction of a millisecond.
    record = rec.synthetic_recording(
        sample_rate=3840.0, duration=2.5, nominal_frequency=60.0,
        nominal_kv=230.0, megawatts=[(0.0, 100.0)], phase_jump=(0.3, 20.0),
        voltage_pu=[(0.0, 1.0), (0.3, 0.8), (0.5, 1.0)])
    quantities = ev.measure(record, voltages=VOLTS, currents=AMPS,
                            nominal_kv=230.0, basis=rec.PHASE_TO_NEUTRAL,
                            frequency_cycles=6)
    assert len(rec.deviations(quantities.low, quantities.high, T2)) == 2
    report = ev.grade_event(quantities, stated())
    assert "1 deviation." in report.finding("R1").measured


def test_a_phase_angle_change_alone_reads_as_a_short_deviation():
    # The figure docs/EVENTS.md gives under what this does not do.
    record = rec.synthetic_recording(
        sample_rate=3840.0, duration=3.0, nominal_frequency=60.0,
        nominal_kv=230.0, megawatts=[(0.0, 100.0)], phase_jump=(1.0, 30.0),
        voltage_pu=[(0.0, 1.0)])
    quantities = ev.measure(record, voltages=VOLTS, currents=AMPS,
                            nominal_kv=230.0, basis=rec.PHASE_TO_NEUTRAL,
                            frequency_cycles=6)
    assert quantities.low.minimum() == pytest.approx(0.895, abs=0.0005)
    report = ev.grade_event(quantities, stated())
    assert "1 deviation." in report.finding("R1").measured
    assert report.finding("R1").outcome == MET


def test_a_nearly_idle_plant_with_noisy_current_is_not_judged():
    # 0.2 MW, on current channels whose noise is 0.2% of a 100 MW rating.
    # Real Power before the event then wanders by more than its own size.
    record = rec.synthetic_recording(
        sample_rate=3840.0, duration=2.5, nominal_frequency=60.0,
        nominal_kv=230.0, megawatts=[(0.0, 0.2)],
        voltage_pu=[(0.0, 1.0), (0.3, 0.45), (0.5, 1.0)])
    noise = 0.002 * 100.0 / (math.sqrt(3.0) * 230.0) * math.sqrt(2.0)
    for seed in range(4):
        draw = random.Random(seed)
        channels = tuple(
            replace(ch, values=tuple(v + draw.gauss(0.0, noise)
                                     for v in ch.values))
            if ch.name in AMPS else ch for ch in record.channels)
        q = ev.measure(replace(record, channels=channels), voltages=VOLTS,
                       currents=AMPS, nominal_kv=230.0,
                       basis=rec.PHASE_TO_NEUTRAL, frequency_cycles=6)
        report = ev.grade_event(q, stated())
        for clause in ("R1", "R2.1.1", "R2.5"):
            assert report.finding(clause).outcome == CANNOT_JUDGE
            assert "not steady" in report.finding(clause).note
        assert report.count(NOT_MET) == 0


def test_volts_per_hertz_skips_a_frequency_reading_that_is_not_positive():
    quantities = measured(voltage=SAG, end=3.0, power=HELD, current=FLOWING,
                          frequency=[(0.0, 60.0), (1.0, 0.0), (1.1, -3.0),
                                     (1.2, 60.0)])
    report = ev.grade_event(quantities, stated())
    condition = report.conditions[3]
    assert condition.applies == NO
    assert "Highest 1.000 per unit" in condition.measured


def test_a_record_with_no_currents_still_gives_the_voltage_side():
    record = rec.synthetic_recording(
        sample_rate=1920.0, duration=2.5, nominal_frequency=60.0,
        nominal_kv=230.0, voltage_pu=[(0.0, 1.0), (0.3, 0.45), (0.5, 1.0)])
    q = ev.measure(record, voltages=VOLTS, nominal_kv=230.0,
                   basis=rec.PHASE_TO_NEUTRAL, frequency_cycles=6)
    assert q.power is None and q.current_high is None
    report = ev.grade_event(q, stated())
    assert report.finding("R1").outcome == CANNOT_JUDGE
    assert report.finding("R2.4").outcome == MET
    assert any(row.measured for row in report.voltage_rows)


def test_a_record_too_short_for_frequency_is_still_graded():
    record = rec.synthetic_recording(
        sample_rate=1920.0, duration=0.1, nominal_frequency=60.0,
        nominal_kv=230.0, voltage_pu=[(0.0, 1.0)], megawatts=[(0.0, 100.0)])
    q = ev.measure(record, voltages=VOLTS, currents=AMPS, nominal_kv=230.0,
                   basis=rec.PHASE_TO_NEUTRAL, frequency_cycles=6)
    assert q.frequency is None
    assert ev.grade_event(q, stated()).finding("R3").outcome == CANNOT_JUDGE


# ---------------------------------------------------------------- event files

def described(**changes):
    raw = {
        "name": "made up", "table": "other", "nominal_kv": 230.0,
        "basis": "phase-to-neutral", "record": {"comtrade": "event.cfg"},
        "voltages": list(VOLTS), "currents": list(AMPS), "frequency_cycles": 6,
        "rocof_period_seconds": 0.1, "angle_period_seconds": 0.05,
        "power_tolerance_percent": 5, "no_current_below_percent": 5,
        "frequency_dead_band_hz": 0.036,
    }
    raw.update(changes)
    return {k: v for k, v in raw.items() if v is not ...}


def on_disk(folder, megawatts, **changes):
    record = rec.synthetic_recording(
        sample_rate=1920.0, duration=2.5, nominal_frequency=60.0,
        nominal_kv=230.0, megawatts=megawatts,
        voltage_pu=[(0.0, 1.0), (0.3, 0.45), (0.5, 1.0)])
    rec.write_comtrade(record, folder / "event.cfg")
    path = folder / "event.json"
    path.write_text(json.dumps(described(**changes)), encoding="utf-8")
    return path


def test_an_event_file_and_its_comtrade_record(tmp_path):
    path = on_disk(tmp_path, [(0.0, 100.0), (0.3, 45.0), (0.38, 0.0)],
                   exceptions=["hardware limitation"], restoration_seconds=1.5,
                   available_power_fell=False, table="wind")
    quantities, facts = ev.load_event(path)
    assert facts.table is PRC029_TABLE_1_WIND
    assert facts.power_tolerance == 0.05
    assert facts.no_current_below == 0.05
    assert facts.frequency_dead_band == 0.036
    assert (facts.rocof_period, facts.angle_period) == (0.1, 0.05)
    assert facts.exceptions == ("hardware limitation",)
    assert facts.restoration_seconds == 1.5
    report = ev.grade_event(quantities, facts)
    assert report.name == "made up"
    assert report.finding("R1").outcome == CANNOT_JUDGE
    restored = report.finding("R2.5")
    assert restored.outcome == CANNOT_JUDGE
    assert "On the record alone this would be not met" in restored.note
    assert "hardware limitation under R4" in restored.note


def test_an_event_file_pointing_at_a_csv(tmp_path):
    record = rec.synthetic_recording(
        sample_rate=1920.0, duration=2.5, nominal_frequency=60.0,
        nominal_kv=230.0, megawatts=[(0.0, 100.0)],
        voltage_pu=[(0.0, 1.0), (0.3, 0.45), (0.5, 1.0)])
    lines = ["t," + ",".join(record.names)]
    for i, t in enumerate(record.times):
        lines.append(",".join([repr(t), *(repr(ch.values[i])
                                          for ch in record.channels)]))
    (tmp_path / "wave.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    units = {name: "kV" if name.startswith("V") else "kA" for name in record.names}
    path = tmp_path / "event.json"
    path.write_text(json.dumps(described(record={
        "csv": "wave.csv", "time": "t", "nominal_frequency": 60.0,
        "units": units})), encoding="utf-8")
    report = ev.grade_event(*ev.load_event(path))
    assert report.finding("R1").outcome == MET
    assert dict(report.measured)["Lowest phase voltage"] == "0.450 pu"


@pytest.mark.parametrize("changes, words", [
    ({"tabel": "other"}, "keys this tool does not know"),
    ({"table": ...}, "is missing"),
    ({"table": "solar"}, '"wind" for Table 1 or "other" for Table 2'),
    ({"record": {"pdf": "x"}}, 'record needs "comtrade" or "csv"'),
    ({"exceptions": ["weather"]}, "unknown exception"),
    ({"basis": "line"}, "basis must be"),
    ({"voltages": ["VA", "VB", "VX"]}, "no channel 'VX'"),
])
def test_a_bad_event_file_is_named(tmp_path, changes, words):
    path = on_disk(tmp_path, [(0.0, 100.0)], **changes)
    with pytest.raises((ValueError, KeyError), match=words):
        ev.load_event(path)


def test_an_event_file_has_to_be_an_object(tmp_path):
    path = tmp_path / "event.json"
    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValueError, match="does not hold a JSON object"):
        ev.load_event(path)
