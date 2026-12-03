"""One recorded event graded against CEA clause B2, each case with a known
answer worked out by hand.

Most cases build the measured quantities on a 5 ms grid, so every time in
them is exact. At 50 Hz one cycle is 20 ms, which is four steps of the grid,
and frequency measured over 6 cycles settles in 7 cycles, 140 ms. The last
group goes through a recorder file.
"""

import json
from datetime import date

import pytest

from ridethrough import cea_event as ce
from ridethrough import event as ev
from ridethrough import recording as rec
from ridethrough.event import CANNOT_JUDGE, MET, NOT_MET, NOT_TESTED
from ridethrough.grade import Trace

STEP = 0.005
B22, B23, PROVISO, B27 = "B2(2)", "B2(3)", "B2(3) proviso", "B2(7)"
ON = ((0.0, 1.0),)
WHOLE = 13.0    # past the curve's 10 seconds from a dip at 1 or 2 s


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


def measured(*, voltage=ON, end=4.0, power=None, current=ON, frequency=ON,
             high=None, nominal=50.0):
    """Quantities for a balanced event unless `high` says not. `frequency`
    is steps in hertz away from 50, or None for a record without it."""
    low = held(voltage, end)
    amps = None if current is None else held(current, end)
    hertz = None if frequency is None else held(
        [(when, 50.0 if level == 1.0 else level) for when, level in frequency],
        end)
    return ev.Quantities(
        low=low, high=held(high, end) if high else low, frequency=hertz,
        frequency_cycles=None if hertz is None else 6,
        nominal_frequency=nominal,
        power=None if power is None else held(power, end),
        current_low=amps, current_high=amps)


def stated(**changes):
    settings = dict(name="made up", plant="inverter",
                    commissioned=date(2022, 3, 1), nominal_kv=220.0,
                    no_current_below=0.05, voltage_restored=0.90,
                    frequency_dead_band=0.03)
    settings.update(changes)
    return ce.CeaFacts(**settings)


def grade(facts=None, **record):
    return ce.grade_cea_event(measured(**record), facts or stated())


def stops(at):
    return ((0.0, 1.0), (at, 0.0))


DIP = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0))            # 0.5 pu for 200 ms
LONG_DIP = ((0.0, 1.0), (1.0, 0.5), (3.0, 1.0))       # 0.5 pu for 2 s
DEEP_DIP = ((0.0, 1.0), (1.0, 0.10), (1.2, 1.0))      # under the curve at once


# ----------------------------------------------------- the report as a whole

def test_a_quiet_record_tests_nothing():
    report = grade()
    assert report.graded
    assert [f.clause for f in report.findings] == [B22, B23, PROVISO, B27]
    assert [f.outcome for f in report.findings] == [NOT_TESTED] * 4
    assert report.count(NOT_TESTED) == 4
    assert dict(report.measured)["Free to disconnect"] == "at no time"


def test_every_finding_quotes_its_page_of_the_gazette():
    pages = {B22: "(page 7)", B23: "(page 7)", PROVISO: "(page 7)",
             B27: "(page 8)"}
    for found in grade().findings:
        assert found.rule.startswith(found.clause.replace(" proviso", ""))
        assert pages[found.clause] in found.rule


def test_a_finding_that_is_not_there_is_an_error():
    with pytest.raises(KeyError):
        grade().finding("B2(9)")


def test_the_regulations_are_for_a_50_hertz_system():
    with pytest.raises(ValueError, match="50 Hz system"):
        grade(nominal=60.0)


# ---------------------------------------------------------- what is graded

def test_a_storage_plant_is_not_graded():
    report = grade(stated(plant="storage"), voltage=DIP, current=stops(1.1))
    assert not report.graded
    assert report.findings == ()
    assert "only with clause B1" in report.why_not
    assert report.count(NOT_MET) == 0


def test_a_plant_below_33_kv_is_not_graded():
    report = grade(stated(nominal_kv=22.0))
    assert not report.graded
    assert "33 kV and above" in report.why_not
    assert "22 kV" in report.why_not
    assert grade(stated(nominal_kv=33.0)).graded


@pytest.mark.parametrize("day, graded", [
    (date(2018, 1, 1), False),
    (date(2019, 2, 8), False),      # the day of the Gazette
    (date(2019, 8, 6), False),      # six months from the notification
    (date(2019, 8, 8), False),      # six months from the Gazette
    (date(2019, 8, 9), True),
    (date(2024, 6, 30), True),
])
def test_only_a_station_commissioned_after_8_august_2019_is_graded(day, graded):
    report = grade(stated(commissioned=day))
    assert report.graded is graded
    if not graded:
        assert "Clause B3 (page 8)" in report.why_not
        assert "8 August 2019" in report.why_not
        assert "6 February 2019" in report.why_not


def test_every_reason_for_not_grading_is_given():
    why = ce.why_not_graded(stated(plant="storage", nominal_kv=11.0,
                                   commissioned=date(2015, 5, 5)))
    assert "clause B1" in why and "33 kV" in why and "Clause B3" in why
    assert "5 May 2015" in why
    assert ce.why_not_graded(stated()) == ""


@pytest.mark.parametrize("plant", ["wind", "inverter", "hybrid"])
def test_clause_b2_covers_wind_inverter_and_hybrid_plants(plant):
    assert grade(stated(plant=plant)).graded


@pytest.mark.parametrize("change, words", [
    (dict(plant="solar"), "plant is one of"),
    (dict(nominal_kv=0.0), "nominal_kv must be positive"),
    (dict(no_current_below=0.0), "no_current_below"),
    (dict(no_current_below=1.0), "no_current_below"),
    (dict(voltage_restored=0.15), "voltage_restored"),
    (dict(voltage_restored=1.01), "voltage_restored"),
    (dict(frequency_dead_band=0.0), "frequency_dead_band"),
    (dict(frequency_dead_band=0.5), "frequency_dead_band"),
])
def test_a_stated_value_that_makes_no_sense_is_refused(change, words):
    with pytest.raises(ValueError, match=words):
        stated(**change)


def test_stated_values_at_the_edge_of_what_is_allowed_are_taken():
    stated(voltage_restored=1.0, frequency_dead_band=0.49,
           no_current_below=0.99)
    stated(voltage_restored=0.16)


# ------------------------------------------------------- B2(3), voltage dip

def test_a_plant_that_stays_through_a_dip_meets_b2_3():
    found = grade(voltage=DIP, end=WHOLE).finding(B23)
    assert found.outcome == MET
    assert "from 1.000 to 1.200 s" in found.measured
    assert "Lowest reading: 0.500 pu" in found.measured
    assert "still exchanging current at the end" in found.note


def test_a_plant_that_stops_in_a_dip_it_had_to_ride_does_not_meet_b2_3():
    report = grade(voltage=DIP, current=stops(1.1))
    found = report.finding(B23)
    assert found.outcome == NOT_MET
    assert "Current stopped at 1.100 s" in found.measured
    assert "inside the 10 seconds the curve covers" in found.note
    assert dict(report.measured)["Current stopped at"] == "1.100 s"


@pytest.mark.parametrize("at, outcome", [
    (0.900, CANNOT_JUDGE),      # stopped before the dip
    (0.985, CANNOT_JUDGE),      # within one cycle of its start
    (1.015, CANNOT_JUDGE),
    (1.025, NOT_MET),           # more than one cycle in
    (1.195, NOT_MET),
    (2.000, NOT_MET),           # voltage back, still inside the 10 seconds
    (10.975, NOT_MET),
    (10.985, CANNOT_JUDGE),     # within one cycle of the end of the curve
    (11.015, CANNOT_JUDGE),
    (11.025, MET),              # after the curve ends
])
def test_when_a_stop_counts_against_b2_3(at, outcome):
    found = grade(voltage=DIP, current=stops(at), end=12.0).finding(B23)
    assert found.outcome == outcome


# The dip ends at 1.2 s. A stop counts once the record shows current absent
# for 1 second and one cycle with the voltage back, which is by 2.22 s.
@pytest.mark.parametrize("end, outcome", [
    (1.15, CANNOT_JUDGE),       # the record ends in the dip
    (1.50, CANNOT_JUDGE),
    (2.20, CANNOT_JUDGE),
    (2.25, NOT_MET),
    (4.00, NOT_MET),
])
def test_a_stop_needs_a_second_of_record_with_the_voltage_back(end, outcome):
    found = grade(voltage=DIP, current=stops(1.1), end=end).finding(B23)
    assert found.outcome == outcome
    if outcome == CANNOT_JUDGE:
        assert "blocked its current and would have come back" in found.note


def test_a_short_record_says_how_much_of_the_stop_it_shows():
    found = grade(voltage=DIP, current=stops(1.1), end=1.5).finding(B23)
    assert "which shows 0.300 s of that with the voltage back" in found.note
    late = grade(voltage=DIP, current=stops(2.0), end=2.5).finding(B23)
    assert late.outcome == CANNOT_JUDGE
    assert "which shows 0.500 s of that" in late.note


def test_a_stop_between_two_dips_far_apart_is_after_the_first_only():
    apart = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (13.0, 0.5), (13.2, 1.0))
    found = grade(voltage=apart, current=stops(12.0), end=15.0).finding(B23)
    assert found.outcome == MET
    assert "stopped after the time this sub-clause covers" in found.note


def test_a_stop_before_the_dip_says_so():
    found = grade(voltage=DIP, current=stops(0.9)).finding(B23)
    assert found.outcome == CANNOT_JUDGE
    assert "had stopped before the voltage dip began at 1.000 s" in found.note


def test_a_stop_after_the_curve_ends_says_so():
    found = grade(voltage=DIP, current=stops(11.5), end=12.0).finding(B23)
    assert found.outcome == MET
    assert "stopped after the time this sub-clause covers" in found.note


def test_a_dip_under_the_curve_from_its_start_does_not_test_b2_3():
    for current in (ON, stops(1.1)):
        found = grade(voltage=DEEP_DIP, current=current).finding(B23)
        assert found.outcome == NOT_TESTED
        assert "already free to disconnect" in found.note
        assert "under the B2(3) curve at 1.000 s" in found.note


@pytest.mark.parametrize("level, outcome", [
    (0.149, NOT_TESTED),    # under 0.15: free at once
    (0.150, NOT_MET),       # on the curve: still asked to stay
    (0.151, NOT_MET),
])
def test_the_floor_of_the_curve_is_0_15(level, outcome):
    dip = ((0.0, 1.0), (1.0, level), (1.2, 1.0))
    assert grade(voltage=dip, current=stops(1.1)).finding(B23).outcome == outcome


# A dip held at 0.5 pu meets the rising curve 1.65 s in. Reading the curve
# one cycle early it may be under from 2.635 s, and one cycle late it is
# certainly under from 2.675 s.
@pytest.mark.parametrize("at, outcome", [
    (2.600, NOT_MET),
    (2.610, NOT_MET),
    (2.620, CANNOT_JUDGE),
    (2.650, CANNOT_JUDGE),
    (2.690, CANNOT_JUDGE),
    (2.700, MET),
    (2.900, MET),
])
def test_a_long_dip_frees_the_plant_where_it_crosses_the_curve(at, outcome):
    report = grade(voltage=LONG_DIP, current=stops(at), end=5.0)
    assert report.finding(B23).outcome == outcome
    assert "under the B2(3) curve at 2.635 s" in dict(report.measured)[
        "Free to disconnect"]


def test_a_plant_that_stops_once_free_is_told_why_it_was_free():
    found = grade(voltage=LONG_DIP, current=stops(2.9)).finding(B23)
    assert found.outcome == MET
    assert "stayed connected for as long as it was asked to" in found.note
    assert "under the B2(3) curve at 2.635 s" in found.note


def test_a_plant_that_stays_through_a_long_dip_meets_b2_3():
    assert grade(voltage=LONG_DIP).finding(B23).outcome == MET


def test_the_curve_is_a_straight_line_between_its_corners():
    # 0.5 pu meets the curve at 1.65 s and 0.7 pu at 2.4214 s.
    dip = ((0.0, 1.0), (1.0, 0.7), (4.0, 1.0))
    report = grade(voltage=dip, current=stops(3.3), end=5.5)
    assert report.finding(B23).outcome == NOT_MET          # 2.3 s in
    report = grade(voltage=dip, current=stops(3.5), end=5.5)
    assert report.finding(B23).outcome == MET              # 2.5 s in
    assert "under the B2(3) curve at 3.405 s" in report.finding(B23).note


def test_past_three_seconds_the_curve_keeps_rising_to_0_90():
    # 0.88 pu meets the second slope 7.2 s in.
    dip = ((0.0, 1.0), (1.0, 0.88), (9.5, 1.0))
    assert grade(voltage=dip, current=stops(8.0), end=11.0).finding(
        B23).outcome == NOT_MET                            # 7.0 s in
    assert grade(voltage=dip, current=stops(8.4), end=11.0).finding(
        B23).outcome == MET                                # 7.4 s in


def test_a_record_that_ends_in_the_dip_cannot_be_judged():
    found = grade(voltage=((0.0, 1.0), (1.0, 0.5)), end=2.0).finding(B23)
    assert found.outcome == CANNOT_JUDGE
    assert "still going" in found.note


def test_a_record_that_starts_in_the_dip_cannot_be_judged():
    found = grade(voltage=((0.0, 0.5), (1.0, 1.0)),
                  current=stops(0.5)).finding(B23)
    assert found.outcome == CANNOT_JUDGE
    assert "starts with the voltage already below 0.90 pu" in found.note


def test_a_dip_on_one_phase_counts():
    report = grade(voltage=DIP, high=ON, current=stops(1.1))
    assert report.finding(B23).outcome == NOT_MET
    assert report.finding(B27).outcome == NOT_TESTED


def test_a_voltage_at_0_90_is_not_a_dip():
    shallow = ((0.0, 1.0), (1.0, 0.90), (1.2, 1.0))
    assert grade(voltage=shallow, current=stops(1.1)).finding(
        B23).outcome == NOT_TESTED
    just = ((0.0, 1.0), (1.0, 0.899), (1.2, 1.0))
    assert grade(voltage=just, current=stops(1.1)).finding(
        B23).outcome == NOT_MET


def test_without_currents_a_stop_cannot_be_seen():
    found = grade(voltage=DIP, current=None).finding(B23)
    assert found.outcome == CANNOT_JUDGE
    assert "no current channels" in found.note


def test_without_a_stated_floor_a_stop_cannot_be_seen():
    found = grade(stated(no_current_below=None), voltage=DIP,
                  current=stops(1.1)).finding(B23)
    assert found.outcome == CANNOT_JUDGE
    assert "no_current_below_percent" in found.note


def test_a_plant_idle_before_the_event_cannot_be_judged():
    found = grade(voltage=DIP, current=((0.0, 0.0),)).finding(B23)
    assert found.outcome == CANNOT_JUDGE
    assert "one cycle before the event" in found.note


def test_current_that_comes_back_is_not_a_stop():
    blocks = ((0.0, 1.0), (1.05, 0.0), (1.25, 1.0))
    report = grade(voltage=DIP, current=blocks, end=WHOLE)
    assert report.finding(B23).outcome == MET
    assert "Current stopped at" not in dict(report.measured)


def test_the_floor_for_no_current_is_the_stated_share():
    low = ((0.0, 1.0), (1.1, 0.06))
    assert grade(voltage=DIP, current=low,
                 end=WHOLE).finding(B23).outcome == MET
    lower = ((0.0, 1.0), (1.1, 0.04))
    assert grade(voltage=DIP, current=lower).finding(B23).outcome == NOT_MET


def test_two_dips_less_than_a_cycle_apart_are_one():
    split = ((0.0, 1.0), (1.0, 0.5), (1.1, 1.0), (1.115, 0.5), (1.2, 1.0))
    assert dict(grade(voltage=split).measured)["Voltage dips"] == (
        "1.000 to 1.200 s")
    apart = ((0.0, 1.0), (1.0, 0.5), (1.1, 1.0), (1.125, 0.5), (1.2, 1.0))
    assert dict(grade(voltage=apart).measured)["Voltage dips"] == (
        "1.000 to 1.100 s; 1.125 to 1.200 s")


# A second dip, to 0.3 pu, one second after the first began. On the first
# dip's clock 0.3 pu is under the curve. On its own clock it is not. The
# regulations do not say which clock runs.
TWO_DIPS = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (2.0, 0.3), (2.2, 1.0))


@pytest.mark.parametrize("at, outcome", [
    (1.500, NOT_MET),           # between the dips, on any reading
    (1.975, NOT_MET),
    (2.100, CANNOT_JUDGE),      # in the second dip
    (3.000, CANNOT_JUDGE),      # after it, with the first reading still open
])
def test_a_second_dip_inside_the_first_ones_ten_seconds(at, outcome):
    found = grade(voltage=TWO_DIPS, current=stops(at)).finding(B23)
    assert found.outcome == outcome
    if outcome == CANNOT_JUDGE:
        assert "do not say which applies" in found.note


def test_two_dips_both_ridden_meet_b2_3():
    assert grade(voltage=TWO_DIPS, end=WHOLE).finding(B23).outcome == MET


# The curve covers 10 seconds from the start of a dip. A record that ends
# sooner, with the plant still exchanging current, does not show the rest.

def test_a_record_that_ends_inside_the_curves_ten_seconds_cannot_be_judged():
    found = grade(voltage=DIP).finding(B23)
    assert found.outcome == CANNOT_JUDGE
    assert found.note.startswith(
        "The record ends at 4.000 s, 7.000 s before the end of the 10 "
        "seconds the curve covers from the start of the voltage dip at "
        "1.000 s.")


def test_a_record_within_a_cycle_of_the_ten_seconds_meets_b2_3():
    # The dip begins at 1.000 s, so its 10 seconds end at 11.000 s.
    assert grade(voltage=DIP, end=10.985).finding(B23).outcome == MET
    assert grade(voltage=DIP, end=10.975).finding(B23).outcome == CANNOT_JUDGE


def test_a_short_record_meets_b2_3_once_the_plant_is_free_to_the_end():
    # At 0.5 pu the voltage goes under the curve before the 2 s dip ends,
    # so the plant is free for the rest of the 10 seconds and the record
    # need not show them.
    assert grade(voltage=LONG_DIP).finding(B23).outcome == MET


def test_a_short_record_names_the_latest_dip_it_does_not_cover():
    # Two dips to 0.5 pu, neither under the curve on either clock, so both
    # ask the plant to stay.
    shallow = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (2.0, 0.5), (2.2, 1.0))
    assert grade(voltage=shallow, end=12.5).finding(B23).outcome == MET
    found = grade(voltage=shallow, end=11.5).finding(B23)
    assert found.outcome == CANNOT_JUDGE
    assert "from the start of the voltage dip at 2.000 s" in found.note
    both = grade(voltage=shallow, end=10.5).finding(B23)
    assert both.outcome == CANNOT_JUDGE
    assert "from the start of the voltage dip at 2.000 s" in both.note


def test_a_short_record_is_not_excused_by_a_release_that_may_not_hold():
    # At 0.5 pu the curve passes the voltage 1.65 s into the dip. This dip
    # ends 1.66 s in, so the voltage may have gone under the curve, read a
    # cycle early, but never certainly did.
    edge = ((0.0, 1.0), (1.0, 0.5), (2.66, 1.0))
    assert grade(voltage=edge, end=WHOLE).finding(B23).outcome == MET
    assert grade(voltage=edge).finding(B23).outcome == CANNOT_JUDGE


def test_a_short_record_is_excused_only_once_the_release_is_certain():
    # Under the curve, on a curve read one cycle late, from 2.675 s. So the
    # plant is certainly free from one cycle after that, at 2.695 s.
    late = ((0.0, 1.0), (1.0, 0.5), (2.68, 1.0))
    assert grade(voltage=late, end=2.685).finding(B23).outcome == CANNOT_JUDGE
    assert grade(voltage=late, end=2.700).finding(B23).outcome == MET


# ----------------------------------------------------- B2(7), over voltage

def swell(level, start=1.0, end=2.0):
    return ((0.0, 1.0), (start, level), (end, 1.0))


def test_a_plant_that_stays_through_an_over_voltage_meets_b2_7():
    found = grade(voltage=swell(1.15)).finding(B27)
    assert found.outcome == MET
    assert "above 1.10 pu from 1.000 to 2.000 s" in found.measured
    assert "Highest reading: 1.150 pu" in found.measured


def test_a_short_record_still_meets_b2_7():
    # The over voltage table gives no time after an over voltage ends.
    assert grade(voltage=swell(1.15), end=2.5).finding(B27).outcome == MET


@pytest.mark.parametrize("at, outcome", [
    (0.900, CANNOT_JUDGE),      # stopped before it
    (1.015, CANNOT_JUDGE),      # within one cycle of its start
    (1.025, NOT_MET),
    (1.500, NOT_MET),
    (1.975, NOT_MET),
    (1.985, CANNOT_JUDGE),      # within one cycle of its end
    (2.015, CANNOT_JUDGE),
    (2.025, MET),               # after it ended
])
def test_when_a_stop_counts_against_b2_7(at, outcome):
    found = grade(voltage=swell(1.15), current=stops(at)).finding(B27)
    assert found.outcome == outcome


# Above 1.10 pu the table gives 2 seconds. One cycle short of that is 1.98 s
# and one cycle past it 2.02 s.
@pytest.mark.parametrize("at, outcome", [
    (2.955, NOT_MET),
    (2.965, CANNOT_JUDGE),
    (3.000, CANNOT_JUDGE),
    (3.035, CANNOT_JUDGE),
    (3.045, MET),
])
def test_two_seconds_above_1_10(at, outcome):
    report = grade(voltage=swell(1.15, end=4.0), current=stops(at), end=5.0)
    assert report.finding(B27).outcome == outcome
    assert dict(report.measured)["Free to disconnect"] == (
        "the voltage above 1.10 pu for longer than B2(7) asks, which is 2 s, "
        "at 2.980 s")


# Above 1.20 pu the table gives 0.2 seconds: 0.18 s to 0.22 s with the cycle.
@pytest.mark.parametrize("at, outcome", [
    (1.155, NOT_MET),
    (1.165, CANNOT_JUDGE),
    (1.200, CANNOT_JUDGE),
    (1.235, CANNOT_JUDGE),
    (1.245, MET),
])
def test_a_fifth_of_a_second_above_1_20(at, outcome):
    report = grade(voltage=swell(1.25, end=1.5), current=stops(at))
    assert report.finding(B27).outcome == outcome
    assert "above 1.20 pu for longer than B2(7) asks, which is 0.2 s, at 1.180 s" in (
        dict(report.measured)["Free to disconnect"])


def test_above_1_30_the_plant_may_trip_at_once():
    for current in (ON, stops(1.1)):
        report = grade(voltage=swell(1.35, end=1.5), current=current)
        found = report.finding(B27)
        assert found.outcome == NOT_TESTED
        assert "already free to disconnect" in found.note
        assert ("above 1.30 pu for longer than B2(7) asks, which is no time, "
                "at 1.000 s") in found.note


def test_exactly_1_30_is_in_the_row_that_gives_a_fifth_of_a_second():
    assert grade(voltage=swell(1.30, end=1.5),
                 current=stops(1.1)).finding(B27).outcome == NOT_MET
    assert grade(voltage=swell(1.301, end=1.5),
                 current=stops(1.1)).finding(B27).outcome == NOT_TESTED


def test_exactly_1_20_is_in_the_row_that_gives_two_seconds():
    assert grade(voltage=swell(1.20),
                 current=stops(1.5)).finding(B27).outcome == NOT_MET
    assert grade(voltage=swell(1.201),
                 current=stops(1.5)).finding(B27).outcome == MET


def test_exactly_1_10_is_not_an_over_voltage():
    assert grade(voltage=swell(1.10),
                 current=stops(1.5)).finding(B27).outcome == NOT_TESTED
    assert grade(voltage=swell(1.101),
                 current=stops(1.5)).finding(B27).outcome == NOT_MET


def test_time_above_1_20_also_counts_as_time_above_1_10():
    # 1.9 s at 1.15 pu and then 0.25 s at 1.25 pu: 2.15 s above 1.10 pu.
    # Counted on its own, the time above 1.20 pu would not free the plant
    # for certain until 3.12 s.
    steps = ((0.0, 1.0), (1.0, 1.15), (2.9, 1.25), (3.15, 1.0))
    report = grade(voltage=steps, current=stops(3.10), end=4.5)
    assert "above 1.10 pu for longer than B2(7) asks, which is 2 s, at 2.980 s" in (
        dict(report.measured)["Free to disconnect"])
    assert report.finding(B27).outcome == MET


# Twice 0.12 s above 1.20 pu with 0.10 s at 1.15 pu between. Added up, the
# time above 1.20 pu passes 0.18 s at 1.28 s. Unbroken, it never passes
# 0.22 s. The regulations do not say which way to count.
BROKEN = ((0.0, 1.0), (1.0, 1.25), (1.12, 1.15), (1.22, 1.25), (1.34, 1.0))


@pytest.mark.parametrize("at, outcome", [
    (1.250, NOT_MET),
    (1.300, CANNOT_JUDGE),
])
def test_broken_time_above_a_row_is_counted_both_ways(at, outcome):
    report = grade(voltage=BROKEN, current=stops(at))
    assert report.finding(B27).outcome == outcome
    assert "at 1.280 s" in dict(report.measured)["Free to disconnect"]


def test_a_stop_in_an_over_voltage_needs_a_second_of_record_too():
    short = grade(voltage=swell(1.15), current=stops(1.5), end=2.4)
    assert short.finding(B27).outcome == CANNOT_JUDGE
    assert "which shows 0.900 s of that" in short.finding(B27).note
    longer = grade(voltage=swell(1.15), current=stops(1.5), end=2.6)
    assert longer.finding(B27).outcome == NOT_MET


def test_time_added_up_past_a_row_does_not_free_the_plant_for_sure():
    # 0.12 s and then 0.16 s above 1.20 pu: 0.28 s added up, 0.16 s unbroken.
    steps = ((0.0, 1.0), (1.0, 1.25), (1.12, 1.15), (1.22, 1.25), (1.38, 1.15),
             (1.6, 1.0))
    found = grade(voltage=steps, current=stops(1.45)).finding(B27)
    assert found.outcome == CANNOT_JUDGE
    assert "do not say which applies" in found.note


def test_one_reading_above_1_30_frees_the_plant_for_sure():
    # 10 ms above 1.30 pu at the start of an over voltage held at 1.15 pu.
    steps = ((0.0, 1.0), (1.0, 1.35), (1.01, 1.15), (2.0, 1.0))
    found = grade(voltage=steps, current=stops(1.5)).finding(B27)
    assert found.outcome == NOT_TESTED
    assert "which is no time, at 1.000 s" in found.note


def test_the_moment_a_row_runs_out_is_worked_out_inside_a_sample():
    # On a 7 ms grid 0.18 s falls between two samples.
    step = 0.007
    times = [i * step for i in range(301)]
    volts = Trace(times, [1.25 if 100 <= i < 150 else 1.0
                          for i in range(301)])
    amps = Trace(times, [1.0] * 301)
    q = ev.Quantities(low=volts, high=volts, nominal_frequency=50.0,
                      frequency=Trace(times, [50.0] * 301), frequency_cycles=6,
                      current_low=amps, current_high=amps)
    report = ce.grade_cea_event(q, stated())
    assert "which is 0.2 s, at 0.880 s" in dict(report.measured)[
        "Free to disconnect"]


def test_a_dip_that_meets_the_curve_at_its_very_end():
    # 0.8999 pu meets the curve 9.986 s in, too close to the end of the
    # 10 seconds for the plant to be certainly free inside them.
    dip = ((0.0, 1.0), (1.0, 0.8999), (12.5, 1.0))
    found = grade(voltage=dip, current=stops(10.99), end=14.0).finding(B23)
    assert found.outcome == CANNOT_JUDGE
    after = grade(voltage=dip, current=stops(11.2), end=14.0).finding(B23)
    assert after.outcome == MET
    assert "stopped after the time this sub-clause covers" in after.note


def test_an_over_voltage_on_one_phase_counts():
    report = grade(voltage=ON, high=swell(1.15), current=stops(1.5))
    assert report.finding(B27).outcome == NOT_MET
    assert report.finding(B23).outcome == NOT_TESTED


def test_a_record_that_ends_in_the_over_voltage_cannot_be_judged():
    found = grade(voltage=((0.0, 1.0), (1.0, 1.15)), end=2.0).finding(B27)
    assert found.outcome == CANNOT_JUDGE
    assert "still going" in found.note


def test_a_record_that_starts_in_the_over_voltage_cannot_be_judged():
    found = grade(voltage=((0.0, 1.15), (1.0, 1.0))).finding(B27)
    assert found.outcome == CANNOT_JUDGE
    assert "already above 1.10 pu" in found.note


# ------------------------------------------------- a dip and an over voltage

def test_an_overshoot_after_a_dip_can_free_the_plant():
    # Back from the dip the voltage overshoots to 1.35 pu, where B2(7) lets
    # the plant trip at once, although it is inside the 10 seconds of B2(3).
    steps = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.35), (1.4, 1.0))
    report = grade(voltage=steps, current=stops(1.3))
    assert report.finding(B23).outcome == MET
    assert "above 1.30 pu" in report.finding(B23).note
    assert report.finding(B27).outcome == NOT_TESTED


def test_a_stop_in_a_dip_is_before_a_later_over_voltage():
    steps = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (2.0, 1.15), (2.5, 1.0))
    report = grade(voltage=steps, current=stops(1.1))
    assert report.finding(B23).outcome == NOT_MET
    assert report.finding(B27).outcome == CANNOT_JUDGE
    assert "had stopped before the over voltage began" in report.finding(
        B27).note


def test_an_overshoot_inside_its_time_holds_the_plant_on_both_counts():
    steps = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.15), (2.0, 1.0))
    report = grade(voltage=steps, current=stops(1.5))
    assert report.finding(B23).outcome == NOT_MET
    assert report.finding(B27).outcome == NOT_MET


# ------------------------------------------------------- B2(2), frequency

def hertz(*steps):
    return ((0.0, 1.0), *steps)


LOW_HZ = hertz((1.0, 49.2), (3.0, 1.0))


def test_without_frequency_b2_2_cannot_be_judged():
    found = grade(frequency=None).finding(B22)
    assert found.outcome == CANNOT_JUDGE
    assert "could not be measured" in found.measured


def test_frequency_inside_49_5_to_50_5_does_not_test_b2_2():
    found = grade(frequency=hertz((1.0, 49.6), (2.0, 50.4))).finding(B22)
    assert found.outcome == NOT_TESTED
    assert "49.600 to 50.400 Hz" in found.measured


def test_a_plant_that_stays_through_low_frequency_meets_b2_2():
    found = grade(frequency=LOW_HZ).finding(B22)
    assert found.outcome == MET
    assert "from 1.000 to 3.000 s" in found.measured


# Frequency measured over 6 cycles settles in 7 cycles, 140 ms.
@pytest.mark.parametrize("at, outcome", [
    (0.500, CANNOT_JUDGE),      # stopped before it
    (1.135, CANNOT_JUDGE),      # inside the settling time of its start
    (1.145, NOT_MET),
    (2.000, NOT_MET),
    (2.855, NOT_MET),
    (2.865, CANNOT_JUDGE),      # inside the settling time of its end
    (3.135, CANNOT_JUDGE),
    (3.145, MET),               # after it ended
])
def test_when_a_stop_counts_against_b2_2(at, outcome):
    found = grade(frequency=LOW_HZ, current=stops(at)).finding(B22)
    assert found.outcome == outcome


def test_high_frequency_tests_b2_2_too():
    high = hertz((1.0, 50.8), (3.0, 1.0))
    assert grade(frequency=high, current=stops(2.0)).finding(
        B22).outcome == NOT_MET


@pytest.mark.parametrize("level, outcome", [
    (49.5, NOT_TESTED),     # the edge of the rated output range is inside it
    (49.49, NOT_MET),
    (50.5, NOT_TESTED),
    (50.51, NOT_MET),
    (47.5, NOT_MET),        # the edge of the operating range is inside it
    (52.0, NOT_MET),
    (47.49, NOT_TESTED),    # outside it the plant is free
    (52.01, NOT_TESTED),
])
def test_the_edges_of_the_two_frequency_ranges(level, outcome):
    steps = hertz((1.0, level), (3.0, 1.0))
    assert grade(frequency=steps, current=stops(2.0)).finding(
        B22).outcome == outcome


def test_frequency_outside_47_5_to_52_frees_the_plant():
    # 49.2 Hz from 1 s and 47.3 Hz from 2 s. The plant may have been free
    # from one settling time before the 47.3 Hz reading.
    steps = hertz((1.0, 49.2), (2.0, 47.3))
    report = grade(frequency=steps, current=stops(1.5))
    assert report.finding(B22).outcome == NOT_MET
    assert dict(report.measured)["Free to disconnect"] == (
        "frequency outside 47.5 to 52 Hz at 2.000 s")
    assert grade(frequency=steps, current=stops(1.845)).finding(
        B22).outcome == CANNOT_JUDGE
    after = grade(frequency=steps, current=stops(2.1)).finding(B22)
    assert after.outcome == MET
    assert "frequency outside 47.5 to 52 Hz at 2.000 s" in after.note


def test_a_record_that_ends_in_the_excursion_cannot_be_judged():
    found = grade(frequency=hertz((1.0, 49.2))).finding(B22)
    assert found.outcome == CANNOT_JUDGE
    assert "still going" in found.note


def test_an_excursion_that_ends_on_the_last_sample_has_ended():
    found = grade(frequency=LOW_HZ, end=3.0).finding(B22)
    assert found.outcome == MET


def test_frequency_read_during_a_dip_is_not_relied_on():
    # 48 Hz is read only from just before the dip to 140 ms after it.
    steps = hertz((0.985, 48.0), (1.335, 1.0))
    report = grade(voltage=DIP, frequency=steps)
    assert report.finding(B22).outcome == NOT_TESTED
    assert "50.000 to 50.000 Hz" in report.finding(B22).measured
    longer = hertz((0.985, 48.0), (1.5, 1.0))
    assert grade(voltage=DIP, frequency=longer).finding(B22).outcome == MET


def test_a_plant_that_stopped_before_a_frequency_excursion_is_not_judged_on_it():
    report = grade(voltage=DEEP_DIP, current=stops(1.1),
                   frequency=hertz((2.0, 49.2), (3.0, 1.0)))
    found = report.finding(B22)
    assert found.outcome == CANNOT_JUDGE
    assert "had stopped before the frequency excursion began at 2.000 s" in (
        found.note)


def test_a_stop_where_frequency_is_not_relied_on_cannot_be_judged_on_b2_2():
    # Low frequency throughout, and the plant stops inside a dip.
    report = grade(voltage=((0.0, 1.0), (2.0, 0.5), (2.2, 1.0)),
                   current=stops(2.1), frequency=hertz((0.5, 49.2)))
    assert report.finding(B23).outcome == NOT_MET
    found = report.finding(B22)
    assert found.outcome == CANNOT_JUDGE
    assert "frequency reading is not relied on" in found.note


# ------------------------------------------------ B2(3) proviso, active power

def megawatts(*steps):
    return ((0.0, 100.0), *steps)


FALLS = megawatts((1.0, 50.0), (1.2, 100.0))


def test_without_a_dip_the_proviso_is_not_tested():
    assert grade(power=megawatts()).finding(PROVISO).outcome == NOT_TESTED


def test_power_back_with_the_voltage_meets_the_proviso():
    found = grade(voltage=DIP, power=FALLS).finding(PROVISO)
    assert found.outcome == MET
    assert ("Real Power before the dip at 1.000 s: 100.0 MW, averaged over "
            "0.980 s") in found.measured
    assert "back at or above 0.90 pu at 1.200 s" in found.measured
    assert "90% of that level (90.0 MW) at 1.200 s, 0.000 s later" in (
        found.measured)


# Voltage is back at 1.2 s, so the second ends at 2.2 s.
@pytest.mark.parametrize("back_at, outcome", [
    (2.000, MET),
    (2.175, MET),
    (2.185, CANNOT_JUDGE),      # within one cycle of the second
    (2.215, CANNOT_JUDGE),
    (2.225, NOT_MET),
    (3.000, NOT_MET),
])
def test_one_second_to_restore_active_power(back_at, outcome):
    power = megawatts((1.0, 50.0), (back_at, 100.0))
    assert grade(voltage=DIP, power=power).finding(PROVISO).outcome == outcome


def test_a_shortfall_says_what_power_read_at_the_end_of_the_second():
    power = megawatts((1.0, 50.0), (1.2, 60.0), (3.0, 100.0))
    found = grade(voltage=DIP, power=power).finding(PROVISO)
    assert found.outcome == NOT_MET
    assert "did not reach 90% of that level (90.0 MW)" in found.measured
    assert "It read 60.0 MW at 2.200 s" in found.measured


@pytest.mark.parametrize("level, outcome", [
    (90.0, MET), (89.9, NOT_MET), (95.0, MET),
])
def test_ninety_per_cent_of_the_pre_fault_level(level, outcome):
    power = megawatts((1.0, 50.0), (1.2, level))
    assert grade(voltage=DIP, power=power).finding(PROVISO).outcome == outcome


def test_the_level_is_what_the_plant_delivered_before_the_event():
    power = ((0.0, 40.0), (1.0, 20.0), (1.2, 36.0))
    found = grade(voltage=DIP, power=power).finding(PROVISO)
    assert found.outcome == MET
    assert "(36.0 MW)" in found.measured
    power = ((0.0, 40.0), (1.0, 20.0), (1.2, 35.9))
    assert grade(voltage=DIP, power=power).finding(PROVISO).outcome == NOT_MET


def test_without_currents_there_is_no_real_power():
    found = grade(voltage=DIP, current=None).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "no current channels" in found.note


def test_less_than_a_cycle_before_the_event_gives_no_level():
    early = ((0.0, 1.0), (0.015, 0.5), (0.2, 1.0))
    found = grade(voltage=early, power=megawatts()).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "less than one cycle" in found.note


def test_a_plant_delivering_nothing_before_the_event_cannot_be_judged():
    found = grade(voltage=DIP, power=((0.0, 0.0),)).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "delivering no Real Power" in found.note


@pytest.mark.parametrize("swing, outcome", [
    (92.0, NOT_MET),            # within half of 10% either side of the middle
    (88.0, CANNOT_JUDGE),
])
def test_the_level_before_the_event_has_to_be_steady(swing, outcome):
    power = megawatts((0.5, swing), (1.0, 50.0), (1.2, 60.0))
    found = grade(voltage=DIP, power=power).finding(PROVISO)
    assert found.outcome == outcome
    if outcome == CANNOT_JUDGE:
        assert "moved between 88.0 and 100.0 MW" in found.note


def test_restoration_of_voltage_has_to_be_stated():
    found = grade(stated(voltage_restored=None), voltage=DIP,
                  power=megawatts((1.0, 50.0))).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "voltage_restored_pu" in found.note


SHORT = megawatts((1.0, 50.0), (1.2, 60.0))


def test_a_shortfall_with_no_dead_band_stated_cannot_be_judged():
    found = grade(stated(frequency_dead_band=None), voltage=DIP,
                  power=SHORT).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "frequency_dead_band_hz" in found.note


@pytest.mark.parametrize("level, outcome", [
    (50.02, NOT_MET), (50.03, NOT_MET), (50.04, CANNOT_JUDGE),
    (49.96, CANNOT_JUDGE), (49.98, NOT_MET),
])
def test_a_shortfall_with_frequency_past_the_dead_band_cannot_be_judged(
        level, outcome):
    found = grade(voltage=DIP, power=SHORT,
                  frequency=hertz((1.5, level))).finding(PROVISO)
    assert found.outcome == outcome
    if outcome == CANNOT_JUDGE:
        assert f"{level:.3f} Hz" in found.note


def test_frequency_after_the_second_does_not_excuse_a_shortfall():
    found = grade(voltage=DIP, power=SHORT,
                  frequency=hertz((2.3, 50.2))).finding(PROVISO)
    assert found.outcome == NOT_MET


def test_a_shortfall_without_frequency_cannot_be_judged():
    found = grade(voltage=DIP, power=SHORT, frequency=None).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "not measured in the second" in found.note


def test_a_shortfall_when_the_wind_or_sunlight_fell_cannot_be_judged():
    found = grade(stated(available_power_fell=True), voltage=DIP,
                  power=SHORT).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "wind or the sunlight fell" in found.note


def test_a_record_that_ends_inside_the_second_cannot_be_judged():
    found = grade(voltage=DIP, power=SHORT, end=2.1).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "before the 1 second is over" in found.note
    assert grade(voltage=DIP, power=SHORT, end=2.3).finding(
        PROVISO).outcome == NOT_MET


def test_a_plant_that_wrongly_stopped_has_not_restored_power():
    power = megawatts((1.0, 50.0), (1.1, 0.0))
    report = grade(stated(frequency_dead_band=None), voltage=DIP, power=power,
                   current=stops(1.1))
    assert report.finding(B23).outcome == NOT_MET
    assert report.finding(PROVISO).outcome == NOT_MET


def test_a_plant_free_to_disconnect_is_not_asked_to_restore_power():
    power = megawatts((1.0, 10.0), (1.1, 0.0))
    found = grade(voltage=DEEP_DIP, power=power,
                  current=stops(1.1)).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "free to disconnect" in found.note
    slow = megawatts((1.0, 10.0), (3.0, 100.0))
    stayed = grade(voltage=DEEP_DIP, power=slow).finding(PROVISO)
    assert stayed.outcome == CANNOT_JUDGE
    assert "free to disconnect" in stayed.note


@pytest.mark.parametrize("at, outcome", [
    (0.985, CANNOT_JUDGE),      # within a cycle before the dip
    (1.000, CANNOT_JUDGE),
    (1.015, CANNOT_JUDGE),      # within a cycle after its start
    (1.025, NOT_MET),
])
def test_a_stop_at_the_start_of_a_dip_does_not_settle_the_proviso(at, outcome):
    power = megawatts((at, 0.0))
    found = grade(voltage=DIP, power=power, current=stops(at)).finding(PROVISO)
    assert found.outcome == outcome
    if outcome == CANNOT_JUDGE:
        assert "within one cycle of the start of the dip" in found.note


def test_a_plant_that_had_stopped_before_the_dip_is_not_asked_to_restore():
    # The current says the plant stopped at 0.7 s. The power channel says
    # otherwise, which a real record would not, so only the stop decides.
    found = grade(voltage=DIP, power=megawatts((1.0, 50.0)),
                  current=stops(0.7)).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "had stopped at 0.700 s, before the dip began at 1.000 s" in (
        found.note)


def test_a_plant_that_stops_after_restoring_power_met_the_proviso():
    power = megawatts((1.0, 50.0), (1.2, 100.0), (3.0, 0.0))
    report = grade(voltage=DIP, power=power, current=stops(3.0), end=4.5)
    assert report.finding(PROVISO).outcome == MET
    assert report.finding(B23).outcome == NOT_MET


def test_a_second_dip_inside_the_second_is_not_timed():
    again = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (1.8, 0.5), (2.0, 1.0))
    power = megawatts((1.0, 50.0), (2.0, 100.0))
    found = grade(voltage=again, power=power).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "fell again inside the second" in found.note


def test_every_dip_is_timed_and_the_worst_one_is_reported():
    # Two dips more than ten seconds apart, so each has its own curve.
    twice = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (12.0, 0.5), (12.2, 1.0))
    good = megawatts((1.0, 50.0), (1.2, 100.0), (12.0, 50.0), (12.2, 100.0))
    assert grade(voltage=twice, power=good, end=15.0).finding(
        PROVISO).outcome == MET
    late = megawatts((1.0, 50.0), (1.2, 100.0), (12.0, 50.0), (14.0, 100.0))
    found = grade(voltage=twice, power=late, end=15.0).finding(PROVISO)
    assert found.outcome == NOT_MET
    assert "back at or above 0.90 pu at 12.200 s" in found.measured


def test_a_shortfall_after_a_second_dip_inside_ten_seconds_cannot_be_judged():
    # On the first dip's clock 0.5 pu three seconds in is under the curve,
    # so the plant may have been free to disconnect in the second dip.
    twice = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (4.0, 0.5), (4.2, 1.0))
    late = megawatts((1.0, 50.0), (1.2, 100.0), (4.0, 50.0), (6.0, 100.0))
    found = grade(voltage=twice, power=late, end=7.0).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "under the B2(3) curve at 4.000 s" in found.note
    assert "not asked to restore active power" in found.note


def test_the_stated_level_decides_when_voltage_is_restored():
    # Back to 0.93 pu at 1.2 s and to 1.0 pu at 1.6 s.
    steps = ((0.0, 1.0), (1.0, 0.5), (1.2, 0.93), (1.6, 1.0))
    power = megawatts((1.0, 50.0), (2.3, 100.0))
    at_090 = grade(voltage=steps, power=power).finding(PROVISO)
    assert at_090.outcome == NOT_MET                   # 1.1 s after 1.2 s
    at_095 = grade(stated(voltage_restored=0.95), voltage=steps,
                   power=power).finding(PROVISO)
    assert at_095.outcome == MET                       # 0.7 s after 1.6 s
    assert "back at or above 0.95 pu at 1.600 s" in at_095.measured


def test_a_dip_that_stays_above_the_stated_level_has_no_restoration():
    shallow = ((0.0, 1.0), (1.0, 0.88), (1.2, 1.0))
    found = grade(stated(voltage_restored=0.85), voltage=shallow,
                  power=megawatts()).finding(PROVISO)
    assert found.outcome == NOT_TESTED
    assert "did not fall below the stated 0.85 pu" in found.note


def test_voltage_still_low_at_the_end_cannot_be_judged():
    found = grade(voltage=((0.0, 1.0), (1.0, 0.5)), power=megawatts(),
                  end=2.0).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "still below 0.90 pu" in found.measured


# ------------------------------------------- more than one disturbance

def test_freedom_from_an_earlier_over_voltage_does_not_reach_a_later_dip():
    # Above 1.30 pu for 0.1 s at 0.5 s, then a dip the plant had to ride.
    steps = ((0.0, 1.0), (0.5, 1.35), (0.6, 1.0), (5.0, 0.5), (5.2, 1.0))
    report = grade(voltage=steps, current=stops(5.1), end=8.0)
    assert report.finding(B23).outcome == NOT_MET
    assert report.finding(B27).outcome == NOT_TESTED


def test_freedom_from_an_earlier_deep_dip_does_not_reach_a_later_over_voltage():
    # Under the curve at once at 1 s. Its ten seconds end at 11 s. The over
    # voltage at 12 s asks the plant to stay again.
    steps = ((0.0, 1.0), (1.0, 0.1), (1.2, 1.0), (12.0, 1.15), (13.0, 1.0))
    report = grade(voltage=steps, current=stops(12.5), end=15.0)
    assert report.finding(B27).outcome == NOT_MET
    assert report.finding(B23).outcome == NOT_TESTED


def test_an_over_voltage_inside_a_deep_dips_ten_seconds_is_not_tested():
    steps = ((0.0, 1.0), (1.0, 0.1), (1.2, 1.0), (3.0, 1.15), (4.0, 1.0))
    found = grade(voltage=steps, current=stops(3.5), end=6.0).finding(B27)
    assert found.outcome == NOT_TESTED
    assert "under the B2(3) curve at 1.000 s" in found.note


def test_a_stop_after_freedom_has_ended_inside_an_open_dip_cannot_be_judged():
    # The dip at 1 s is ridden. Above 1.30 pu at 3 s frees the plant until
    # 3.1 s. It stops at 8 s, inside the dip's ten seconds.
    steps = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (3.0, 1.35), (3.1, 1.0))
    found = grade(voltage=steps, current=stops(8.0), end=10.0).finding(B23)
    assert found.outcome == CANNOT_JUDGE
    assert "and that had ended" in found.note
    assert "how long after that a plant may still trip" in found.note


def test_a_stop_while_an_over_voltage_still_frees_the_plant_meets_b2_3():
    steps = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (3.0, 1.35), (3.5, 1.0))
    found = grade(voltage=steps, current=stops(3.3), end=6.0).finding(B23)
    assert found.outcome == MET
    assert "above 1.30 pu" in found.note


def test_freedom_from_a_frequency_excursion_ends_with_it():
    # Frequency at 47.0 Hz from 1 s to 2 s frees the plant only while the
    # reading is outside 47.5 to 52 Hz.
    steps = hertz((1.0, 47.0), (2.0, 1.0))
    report = grade(voltage=((0.0, 1.0), (5.0, 0.5), (5.2, 1.0)),
                   current=stops(5.1), frequency=steps, end=8.0)
    assert report.finding(B23).outcome == NOT_MET


def test_each_dip_is_measured_against_its_own_pre_fault_level():
    # After the first dip the plant settles at 92 MW. After the second it
    # reaches 85 MW, which is 92% of 92 MW and 85% of 100 MW.
    twice = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (13.0, 0.5), (13.2, 1.0))
    power = megawatts((1.0, 50.0), (1.2, 92.0), (13.0, 50.0), (13.2, 85.0))
    found = grade(voltage=twice, power=power, end=16.0).finding(PROVISO)
    assert found.outcome == MET
    short = megawatts((1.0, 50.0), (1.2, 92.0), (13.0, 50.0), (13.2, 82.0))
    found = grade(voltage=twice, power=short, end=16.0).finding(PROVISO)
    assert found.outcome == NOT_MET
    assert "Real Power before the dip at 13.000 s: 92.0 MW" in found.measured
    assert "(82.8 MW)" in found.measured


def test_a_pre_fault_level_that_moved_before_the_dip_gives_no_level():
    # The plant cut output to 80 MW while frequency was high, and was still
    # at 80 MW when the dip came. Against 100 MW that would read as short.
    power = megawatts((1.0, 80.0), (5.0, 40.0), (5.2, 80.0))
    found = grade(voltage=((0.0, 1.0), (5.0, 0.5), (5.2, 1.0)), power=power,
                  frequency=hertz((1.0, 50.6), (2.0, 1.0)),
                  end=8.0).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "moved between 80.0 and 100.0 MW" in found.note


def test_the_pre_fault_level_starts_after_the_disturbance_before_it():
    # An over voltage from 1 s to 1.5 s, during which output fell, and a
    # dip at 4 s. The level is taken from 1.52 s to 3.98 s.
    steps = ((0.0, 1.0), (1.0, 1.15), (1.5, 1.0), (4.0, 0.5), (4.2, 1.0))
    power = megawatts((1.0, 60.0), (1.5, 100.0), (4.0, 40.0), (4.2, 95.0))
    found = grade(voltage=steps, power=power, end=7.0).finding(PROVISO)
    assert found.outcome == MET
    assert ("Real Power before the dip at 4.000 s: 100.0 MW, averaged over "
            "2.460 s") in found.measured


def test_freedom_before_a_dip_does_not_excuse_a_late_restoration():
    steps = ((0.0, 1.0), (0.5, 1.35), (0.6, 1.0), (5.0, 0.5), (5.2, 1.0))
    power = megawatts((5.0, 50.0), (5.2, 60.0), (7.0, 100.0))
    found = grade(voltage=steps, power=power, end=8.0).finding(PROVISO)
    assert found.outcome == NOT_MET


def test_freedom_inside_the_second_still_excuses_a_late_restoration():
    steps = ((0.0, 1.0), (5.0, 0.5), (5.2, 1.0), (5.6, 1.35), (5.7, 1.0))
    power = megawatts((5.0, 50.0), (5.2, 60.0), (7.0, 100.0))
    found = grade(voltage=steps, power=power, end=8.0).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "above 1.30 pu" in found.note


def test_the_report_lists_every_moment_the_plant_was_free():
    steps = ((0.0, 1.0), (0.5, 1.35), (0.6, 1.0), (5.0, 0.1), (5.2, 1.0))
    free = dict(grade(voltage=steps, end=8.0).measured)["Free to disconnect"]
    assert free == ("the voltage above 1.30 pu for longer than B2(7) asks, "
                    "which is no time, at 0.500 s; the voltage under the "
                    "B2(3) curve at 5.000 s")


def test_a_brief_reading_above_1_30_inside_an_over_voltage_frees_for_sure():
    # 10 ms at 1.35 pu half way through an over voltage at 1.15 pu.
    steps = ((0.0, 1.0), (1.0, 1.15), (1.5, 1.35), (1.51, 1.15), (2.0, 1.0))
    found = grade(voltage=steps, current=stops(1.7)).finding(B27)
    assert found.outcome == MET
    assert "which is no time, at 1.500 s" in found.note


def test_freedom_from_an_over_voltage_is_sure_only_to_a_cycle_before_its_end():
    # Above 1.20 pu from 1 s to 1.5 s: certainly free from 1.22 s, and
    # certainly still free only to 1.48 s.
    steps = ((0.0, 1.0), (1.0, 1.25), (1.5, 1.0))
    assert grade(voltage=steps, current=stops(1.47)).finding(
        B27).outcome == MET
    assert grade(voltage=steps, current=stops(1.49)).finding(
        B27).outcome == CANNOT_JUDGE


def test_a_dip_that_goes_under_the_curve_inside_its_first_cycle_asks_nothing():
    steps = ((0.0, 1.0), (1.0, 0.5), (1.01, 0.1), (1.2, 1.0))
    found = grade(voltage=steps, current=stops(1.1)).finding(B23)
    assert found.outcome == NOT_TESTED
    assert "under the B2(3) curve at 1.010 s" in found.note


def test_a_pre_fault_level_needs_a_whole_cycle():
    # The dip starts 30 ms into the record: 10 ms of Real Power before it.
    early = ((0.0, 1.0), (0.03, 0.5), (0.2, 1.0))
    found = grade(voltage=early, power=megawatts()).finding(PROVISO)
    assert found.outcome == CANNOT_JUDGE
    assert "less than one cycle of Real Power before the dip at 0.030 s" in (
        found.note)


# ------------------------------------------------------- what the report says

def test_the_report_lists_what_was_stated():
    said = dict(grade().stated)
    assert said == {
        "Plant": "generating station using inverters",
        "Commissioned": "1 March 2022",
        "Nominal voltage": "220 kV",
        "Frequency measured over": "6 cycles",
        "No current means below": "5.0% of the current before the event",
        "Voltage counts as restored at": "0.90 pu on the lowest phase",
        "Frequency controller dead band": "0.03 Hz either side of 50 Hz",
        "Wind or sunlight fell during the event": "no",
    }


def test_the_report_says_what_was_not_stated():
    said = dict(grade(stated(no_current_below=None, voltage_restored=None,
                             frequency_dead_band=None,
                             available_power_fell=True)).stated)
    assert said["No current means below"] == "not stated"
    assert said["Voltage counts as restored at"] == "not stated"
    assert said["Frequency controller dead band"] == "not stated"
    assert said["Wind or sunlight fell during the event"] == "yes"


def test_the_report_lists_what_was_measured():
    seen = dict(grade(voltage=DIP, power=FALLS).measured)
    assert seen["Lowest phase voltage"] == "0.500 pu"
    assert seen["Highest phase voltage"] == "1.000 pu"
    assert seen["Voltage dips"] == "1.000 to 1.200 s"
    assert seen["Over voltages"] == "none"
    assert seen["Real Power before the event"] == (
        "100.0 MW, averaged over 0.980 s")
    assert seen["Real Power at the end of the record"] == "100.0 MW"
    assert seen["Frequency outside dips and over voltages"] == (
        "50.000 to 50.000 Hz")


def test_the_report_names_the_plant_and_carries_five_cautions():
    report = grade(stated(plant="hybrid", nominal_kv=400.0))
    assert report.plant == ("Wind-solar photo voltaic hybrid system, 400 kV, "
                            "commissioned 1 March 2022")
    assert len(report.cautions) == 5
    assert "(20.0 ms)" in report.cautions[0]
    assert "not a compliance determination" in report.cautions[-1]


# ------------------------------------------------------ through a recorder file

VOLTS = ["VA", "VB", "VC"]
AMPS = ["IA", "IB", "IC"]


def record(megawatts_, voltage=((0.0, 1.0), (0.3, 0.4), (0.55, 1.0)),
           duration=3.0, **more):
    return rec.synthetic_recording(
        sample_rate=4000.0, duration=duration, nominal_frequency=50.0,
        nominal_kv=220.0, voltage_pu=list(voltage), megawatts=list(megawatts_),
        name="MADE-UP", **more)


def describe(**changes):
    said = {
        "standard": "cea-2019", "name": "made up", "plant": "inverter",
        "commissioned": "2022-03-01", "nominal_kv": 220.0,
        "basis": "phase-to-neutral", "record": {"comtrade": "event.cfg"},
        "voltages": VOLTS, "currents": AMPS, "frequency_cycles": 6,
        "no_current_below_percent": 5, "voltage_restored_pu": 0.9,
        "frequency_dead_band_hz": 0.03,
    }
    said.update(changes)
    return {key: value for key, value in said.items() if value is not None}


def written(tmp_path, megawatts_, description=None, **more):
    rec.write_comtrade(record(megawatts_, **more), tmp_path / "event.cfg")
    path = tmp_path / "event.json"
    path.write_text(json.dumps(description or describe()), encoding="utf-8")
    return path


def test_a_recorder_file_that_rides_through(tmp_path):
    path = written(tmp_path, [(0.0, 100.0), (0.3, 40.0), (0.55, 100.0)],
                   duration=11.0)
    report = ce.grade_cea_event(*ce.load_cea_event(path))
    assert [f.outcome for f in report.findings] == [
        NOT_TESTED, MET, MET, NOT_TESTED]
    assert dict(report.described)["Length"] == (
        "11.000 s at 4000 samples a second")


def test_a_recorder_file_kept_from_one_second_before_to_ten_after(tmp_path):
    # A recorder that keeps one second before a trigger at 0.90 pu and ten
    # seconds after it covers the curve's 10 seconds.
    path = written(tmp_path, [(0.0, 100.0), (1.0, 40.0), (1.25, 100.0)],
                   voltage=((0.0, 1.0), (1.0, 0.4), (1.25, 1.0)),
                   duration=11.0)
    report = ce.grade_cea_event(*ce.load_cea_event(path))
    assert report.finding(B23).outcome == MET


def test_a_recorder_file_that_stops_in_the_dip(tmp_path):
    path = written(tmp_path, [(0.0, 100.0), (0.3, 40.0), (0.38, 0.0)])
    report = ce.grade_cea_event(*ce.load_cea_event(path))
    assert [f.outcome for f in report.findings] == [
        NOT_TESTED, NOT_MET, NOT_MET, NOT_TESTED]
    stop = float(dict(report.measured)["Current stopped at"].split()[0])
    assert 0.38 <= stop <= 0.40          # inside the cycle after it stopped


def test_the_floor_in_an_event_file_is_a_percentage(tmp_path):
    # Current falls to 1% of what it was, under the 5% in the file.
    path = written(tmp_path, [(0.0, 100.0), (0.3, 40.0), (0.38, 1.0)])
    report = ce.grade_cea_event(*ce.load_cea_event(path))
    assert report.finding(B23).outcome == NOT_MET
    assert dict(report.stated)["No current means below"].startswith("5.0%")


def test_a_recorder_file_with_one_phase_low(tmp_path):
    one = {"A": [(0.0, 1.0), (0.3, 0.3), (0.55, 1.0)], "B": [(0.0, 1.0)],
           "C": [(0.0, 1.0)]}
    rec.write_comtrade(
        rec.synthetic_recording(
            sample_rate=4000.0, duration=11.0, nominal_frequency=50.0,
            nominal_kv=220.0, voltage_pu=one, megawatts=[(0.0, 90.0)],
            name="MADE-UP"), tmp_path / "event.cfg")
    path = tmp_path / "event.json"
    path.write_text(json.dumps(describe()), encoding="utf-8")
    report = ce.grade_cea_event(*ce.load_cea_event(path))
    seen = dict(report.measured)
    assert seen["Lowest phase voltage"] == "0.300 pu"
    assert seen["Highest phase voltage"] == "1.000 pu"
    assert report.finding(B23).outcome == MET


def test_a_recorder_file_at_49_hz_is_read_at_that_frequency(tmp_path):
    path = written(tmp_path, [(0.0, 100.0), (1.5, 0.0)],
                   voltage=((0.0, 1.0),),
                   frequency_hz=[(0.0, 50.0), (0.5, 49.0)])
    report = ce.grade_cea_event(*ce.load_cea_event(path))
    found = report.finding(B22)
    assert found.outcome == NOT_MET
    assert "49.000 to 50.000 Hz" in found.measured


def test_an_event_can_come_from_a_csv_file(tmp_path):
    made = record([(0.0, 100.0), (0.3, 40.0), (0.55, 100.0)], duration=11.0)
    names = [channel.name for channel in made.channels]
    lines = ["t," + ",".join(names)]
    for i, t in enumerate(made.times):
        lines.append(",".join([f"{t:.6f}"] + [
            f"{channel.values[i]:.6f}" for channel in made.channels]))
    (tmp_path / "event.csv").write_text("\n".join(lines) + "\n",
                                        encoding="utf-8")
    units = {name: "kV" if name.startswith("V") else "kA" for name in names}
    path = tmp_path / "event.json"
    path.write_text(json.dumps(describe(record={
        "csv": "event.csv", "time": "t", "nominal_frequency": 50.0,
        "units": units})), encoding="utf-8")
    report = ce.grade_cea_event(*ce.load_cea_event(path))
    assert report.finding(B23).outcome == MET
    assert report.finding(PROVISO).outcome == MET


def test_a_60_hz_recorder_file_is_refused(tmp_path):
    rec.write_comtrade(
        rec.synthetic_recording(
            sample_rate=3840.0, duration=1.0, nominal_frequency=60.0,
            nominal_kv=220.0, voltage_pu=[(0.0, 1.0)], name="MADE-UP"),
        tmp_path / "event.cfg")
    path = tmp_path / "event.json"
    path.write_text(json.dumps(describe()), encoding="utf-8")
    with pytest.raises(ValueError, match="50 Hz system"):
        ce.grade_cea_event(*ce.load_cea_event(path))


@pytest.mark.parametrize("change, words", [
    (dict(colour="red"), "keys this tool does not know"),
    (dict(plant=None), "is missing"),
    (dict(commissioned=None), "is missing"),
    (dict(standard="cea-2013"), 'standard is "cea-2019"'),
    (dict(commissioned="1 March 2022"), "YYYY-MM-DD"),
    (dict(commissioned=20220301), "YYYY-MM-DD"),
    (dict(record={"pdf": "event.pdf"}), 'needs "comtrade" or "csv"'),
    (dict(plant="nuclear"), "plant is one of"),
])
def test_an_event_file_that_is_wrong_is_refused(tmp_path, change, words):
    path = written(tmp_path, [(0.0, 100.0)], describe(**change))
    with pytest.raises(ValueError, match=words):
        ce.load_cea_event(path)


def test_an_event_file_that_is_not_an_object_is_refused(tmp_path):
    path = tmp_path / "event.json"
    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        ce.load_cea_event(path)


def test_only_a_file_that_says_cea_2019_asks_for_this_grading():
    assert ce.is_cea_event({"standard": "cea-2019"})
    assert not ce.is_cea_event({"standard": "prc-029-2"})
    assert not ce.is_cea_event({"table": "other"})
    assert not ce.is_cea_event(["cea-2019"])
    assert ce.STANDARD == "cea-2019"


def test_an_event_file_has_sixteen_keys_and_nine_are_needed():
    assert len(ce._KEYS) == 16
    assert len(ce._NEEDED) == 9
    assert set(ce._NEEDED) <= ce._KEYS
    assert set(describe()) <= ce._KEYS
