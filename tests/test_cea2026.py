"""The cea-2026-draft code, against what the draft regulations print.

Every number here was read from the Draft Central Electricity Authority
(Technical Standards for Connectivity to the Grid) Regulations, 2026,
Gazette of India, Extraordinary, Part III, Section 4, No. 485, 31 July 2026,
Chapter IV, for inverter-interfaced bulk consumers. The regulations are a
draft and not in force. `validate/check_cea2026.py` checks the same values
against an extract of that text, and the last tests here make sure the
script can fail.

These tests also pin the over voltage ceiling this code added to the shared
voltage against time curve, and that a curve without one is graded exactly
as before.
"""

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from ridethrough import cea2026 as C
from ridethrough.cli import SERIES_START_S, _series_gap, main
from ridethrough.codes import (
    CEA_2026_DRAFT,
    CODES,
    EIRGRID_110,
    ENERGINET,
    ERCOT,
    with_directed_recovery,
)
from ridethrough.envelope import (
    CONTINUOUS,
    ENERGINET_UV_FRT,
    VoltageProfile,
)
from ridethrough.envelope import (
    NOT_REQUIRED as NOT_REQUIRED_BAND,
)
from ridethrough.facility import sag_series, sag_series_end
from ridethrough.grade import (
    ERROR,
    NOT_REQUIRED,
    RIDES_THROUGH,
    TRIPS,
    Trace,
    grade,
    grade_frequency,
    ride_through_required,
)

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "validate" / "check_cea2026.py"
CODE = CEA_2026_DRAFT
TOTAL = 15.0


def dip(depth, seconds, start=1.0, total=TOTAL, back=1.0):
    return Trace([0.0, start, start + seconds, total], [1.0, depth, back, back])


def flat(value, total=TOTAL):
    return Trace([0.0, total], [value, value])


def power_back_at(when, start=1.0, total=TOTAL, level=100.0):
    """100 before the disturbance, nothing from its start, `level` from
    `when`."""
    return Trace([0.0, start, when, total], [100.0, 0.0, level, level])


def graded(voltage, power=None, code=CODE, connected=None):
    return grade(
        voltage,
        connected or flat(1.0),
        power or flat(100.0),
        flat(1.0),
        100.0,
        1.0,
        code=code,
    )


def named(result, name):
    return next((c for c in result.checks if c.name == name), None)


def facility_file(tmp_path, **extra):
    raw = json.loads((ROOT / "examples" / "facility-example.json").read_text())
    raw.update(extra)
    path = tmp_path / "facility.json"
    path.write_text(json.dumps(raw))
    return str(path)


# ---------------------------------------------------------------- the values

def test_the_low_voltage_curve_has_the_corners_figure_13_labels():
    assert C.LVRT_POINTS == ((0.0, 0.15), (0.3, 0.15), (3.0, 0.85), (10.0, 0.90))
    assert C.PROFILE.points == C.LVRT_POINTS
    assert C.PROFILE.ramped_from == 0.3


def test_the_low_voltage_curve_has_the_corners_cea_2019_stores():
    from ridethrough.cea import CEA_LVRT_CURVE
    assert C.LVRT_POINTS == CEA_LVRT_CURVE.corners


def test_the_high_voltage_curve_has_the_steps_figure_14_labels():
    assert C.HVRT_POINTS == ((0.0, 1.30), (0.2, 1.20), (2.0, 1.10))
    assert C.PROFILE.ceiling == C.HVRT_POINTS


@pytest.mark.parametrize("seconds, floor", [
    (0.0, 0.15), (0.299, 0.15), (0.3, 0.15), (1.65, 0.50), (3.0, 0.85),
    (6.5, 0.875), (10.0, 0.90), (60.0, 0.90),
])
def test_the_floor(seconds, floor):
    assert C.PROFILE.floor_at(seconds) == pytest.approx(floor, abs=1e-12)


@pytest.mark.parametrize("seconds, ceiling", [
    (0.0, 1.30), (0.199, 1.30), (0.2, 1.20), (1.999, 1.20), (2.0, 1.10),
    (60.0, 1.10), (-1.0, 1.10),
])
def test_the_ceiling(seconds, ceiling):
    assert C.PROFILE.ceiling_at(seconds) == ceiling


def test_the_ceiling_just_before_a_step_is_the_higher_one():
    assert C.PROFILE.ceiling_before(0.2) == 1.30
    assert C.PROFILE.ceiling_before(2.0) == 1.20


def test_the_continuous_range():
    assert (C.PROFILE.continuous_low, C.PROFILE.continuous_high) == (0.90, 1.10)


def test_the_constants():
    assert (C.GAZETTE_ID, C.GAZETTE_NUMBER) == ("CG-DL-E-04082026-275152", 485)
    assert C.DATED.isoformat() == "2026-07-31"
    assert C.APPLIES_FROM_MW == 50.0
    assert C.BULK_CONSUMER_MIN_KV == 33.0
    assert (C.RECOVERY_FRACTION, C.RECOVERY_SECONDS) == (0.90, 1.0)
    assert C.RECOVERY_ADJUSTABLE == (1.0, 10.0)
    assert C.RECOVERY_VOLTAGE_PU == 0.90
    assert C.FREQUENCY_OPERATING_HZ == (47.5, 52.0)
    assert C.FREQUENCY_RATED_POWER_HZ == (49.5, 50.5)
    assert (C.ROCOF_HZ_PER_SECOND, C.ROCOF_MIN_WINDOW_SECONDS) == (5.0, 0.1)
    assert C.PHASE_ANGLE_DEGREES == 25.0
    assert (C.MFRT_COUNT, C.MFRT_BELOW_PU, C.MFRT_WINDOW_SECONDS) == (
        15, 0.90, 300.0)
    assert (C.MFRT_DEEP_COUNT, C.MFRT_DEEP_BELOW_PU) == (6, 0.50)


# ------------------------------------------------------- the shared ceiling

def test_a_curve_without_a_ceiling_tops_out_at_the_continuous_range():
    assert ENERGINET_UV_FRT.ceiling == ()
    assert ENERGINET_UV_FRT.ceiling_at(0.0) == ENERGINET_UV_FRT.continuous_high
    assert EIRGRID_110.voltage.ceiling_at(5.0) == EIRGRID_110.voltage.continuous_high


@pytest.mark.parametrize("code", [ENERGINET, EIRGRID_110])
def test_a_curve_without_a_ceiling_still_does_not_cover_over_voltage(code):
    required, reason = ride_through_required(dip(1.15, 0.1), code.voltage)
    assert required is None
    assert reason == "overvoltage only, which this profile does not cover"


@pytest.mark.parametrize("code", [ENERGINET, EIRGRID_110])
def test_a_curve_without_a_ceiling_ignores_a_rise_after_a_dip(code):
    voltage = Trace([0.0, 1.0, 1.1, 1.2, TOTAL], [1.0, 0.5, 1.3, 1.0, 1.0])
    required, reason = ride_through_required(voltage, code.voltage)
    assert required is True
    assert "floor" in reason and "ceiling" not in reason


@pytest.mark.parametrize("ceiling, words", [
    (((0.1, 1.3), (2.0, 1.1)), "start at 0 s"),
    (((0.0, 1.2), (0.2, 1.3), (2.0, 1.1)), "never rise"),
    (((0.0, 1.3), (0.0, 1.2)), "strictly increase"),
    (((0.0, 1.3), (2.0, 1.05)), "continuous range"),
])
def test_a_ceiling_that_breaks_the_rules_is_refused(ceiling, words):
    with pytest.raises(ValueError, match=words):
        VoltageProfile(name="x", source="x", unit="pu", points=((0.0, 0.0),),
                       continuous_low=0.9, continuous_high=1.1, ceiling=ceiling)


# --------------------------------------------------------------- low voltage

@pytest.mark.parametrize("depth, seconds", [
    (0.15, 0.3), (0.85, 3.0), (0.50, 1.65), (0.875, 6.5), (0.89, 8.6),
])
def test_a_dip_on_or_above_the_floor_must_be_ridden_through(depth, seconds):
    required, _ = ride_through_required(dip(depth, seconds), C.PROFILE)
    assert required is True


@pytest.mark.parametrize("depth, seconds", [
    (0.15, 0.301), (0.149, 0.1), (0.85, 3.01), (0.50, 1.7), (0.89, 8.7),
])
def test_a_dip_past_the_floor_is_not_required(depth, seconds):
    required, reason = ride_through_required(dip(depth, seconds), C.PROFILE)
    assert required is False
    assert "below the" in reason and "floor" in reason


def test_the_corners_the_commands_test():
    assert C.PROFILE.corner_points() == ((0.85, 3.0), (0.33, 0.994), (0.15, 0.3))


def test_every_corner_is_required_and_a_millisecond_more_is_not():
    for depth, hold in C.PROFILE.corner_points():
        assert ride_through_required(dip(depth, hold), C.PROFILE)[0] is True
        assert ride_through_required(dip(depth, hold + 0.002), C.PROFILE)[0] is False


# -------------------------------------------------------------- high voltage

@pytest.mark.parametrize("level, seconds", [
    (1.30, 0.2), (1.25, 0.2), (1.20, 2.0), (1.15, 1.5), (1.11, 2.0),
])
def test_a_rise_on_or_below_the_ceiling_must_be_ridden_through(level, seconds):
    required, reason = ride_through_required(dip(level, seconds), C.PROFILE)
    assert required is True
    assert "on or below the ceiling" in reason


@pytest.mark.parametrize("level, seconds", [
    (1.30, 0.201), (1.31, 0.05), (1.20, 2.01), (1.11, 2.01), (1.15, 10.0),
])
def test_a_rise_past_the_ceiling_is_not_required(level, seconds):
    required, reason = ride_through_required(dip(level, seconds), C.PROFILE)
    assert required is False
    assert "above the" in reason and "ceiling" in reason


def test_a_rise_that_steps_down_is_judged_at_each_step():
    voltage = Trace([0.0, 1.0, 1.2, 2.9, TOTAL], [1.0, 1.28, 1.18, 1.0, 1.0])
    assert ride_through_required(voltage, C.PROFILE)[0] is True
    voltage = Trace([0.0, 1.0, 1.25, 2.9, TOTAL], [1.0, 1.28, 1.18, 1.0, 1.0])
    assert ride_through_required(voltage, C.PROFILE)[0] is False


def test_a_dip_and_a_rise_are_each_judged_from_their_own_start():
    voltage = Trace([0.0, 1.0, 1.3, 1.5, 3.4, TOTAL],
                    [1.0, 0.15, 1.0, 1.20, 1.0, 1.0])
    required, reason = ride_through_required(voltage, C.PROFILE)
    assert required is True
    assert reason.startswith("2 separate disturbances, each inside the curves")


def test_a_rise_straight_after_a_dip_is_judged_on_its_own():
    voltage = Trace([0.0, 1.0, 1.3, 1.5, TOTAL], [1.0, 0.15, 1.35, 1.0, 1.0])
    required, reason = ride_through_required(voltage, C.PROFILE)
    assert required is False
    assert reason.startswith("disturbance 2 of 2, over voltage: ")


def test_a_dip_too_long_after_a_rise_is_named_as_the_dip():
    voltage = Trace([0.0, 1.0, 1.1, 2.0, 2.4, TOTAL],
                    [1.0, 1.2, 1.0, 0.15, 1.0, 1.0])
    required, reason = ride_through_required(voltage, C.PROFILE)
    assert required is False
    assert reason.startswith("disturbance 2 of 2, dip: ")


@pytest.mark.parametrize("voltage, words", [
    (flat(1.0), "never leaves the continuous operating range"),
    (flat(1.1), "never leaves the continuous operating range"),
    (Trace([0.0, 5.0], [1.0, 1.2]), "only at the last sample"),
    (Trace([0.0, 5.0], [1.0, 0.5]), "only at the last sample"),
])
def test_a_run_inside_the_range_tests_nothing(voltage, words):
    result = graded(voltage)
    assert result.verdict == ERROR
    assert words in named(result, "envelope").detail


# ------------------------------------------------------------------ recovery

def test_back_within_one_second_rides_through():
    result = graded(dip(0.5, 0.5), power_back_at(2.4))
    assert result.verdict == RIDES_THROUGH
    assert named(result, "power recovery").detail.startswith("back to 90% in 0.900 s")


def test_exactly_one_second_is_in_time():
    assert graded(dip(0.5, 0.5), power_back_at(2.5)).verdict == RIDES_THROUGH


def test_back_after_one_second_trips_on_recovery():
    result = graded(dip(0.5, 0.5), power_back_at(2.6))
    assert result.verdict == TRIPS
    assert result.trip_driver == "power recovery"


def test_recovery_is_timed_from_voltage_back_at_0_9():
    voltage = Trace([0.0, 1.0, 1.5, 3.0, TOTAL], [1.0, 0.5, 0.85, 1.0, 1.0])
    assert graded(voltage, power_back_at(3.9)).verdict == RIDES_THROUGH
    assert graded(voltage, power_back_at(4.1)).verdict == TRIPS


def test_back_to_less_than_90_percent_trips():
    result = graded(dip(0.5, 0.5), power_back_at(2.0, level=89.0))
    assert result.trip_driver == "power recovery"


def test_power_may_stop_during_the_dip():
    result = graded(dip(0.5, 0.5), power_back_at(1.6))
    assert result.verdict == RIDES_THROUGH
    assert named(result, "keeps consuming") is None


def test_disconnecting_trips():
    connected = Trace([0.0, 1.2, TOTAL], [1.0, 0.0, 0.0])
    result = graded(dip(0.5, 0.5), power_back_at(2.0), connected=connected)
    assert result.trip_driver == "stays connected"


def test_recovery_after_an_over_voltage_is_graded():
    rise = dip(1.25, 0.2)
    result = graded(rise, power_back_at(2.1))
    assert result.verdict == RIDES_THROUGH
    check = named(result, "power recovery after over voltage")
    assert check.passed is True
    assert check.detail.startswith("back to 90% in 0.900 s")
    assert check.clause == "Proviso to regulation 151"


def test_late_recovery_after_an_over_voltage_trips():
    result = graded(dip(1.25, 0.2), power_back_at(2.3))
    assert result.verdict == TRIPS
    assert result.trip_driver == "power recovery after over voltage"


def test_a_rise_that_never_comes_back_is_reported_not_failed():
    voltage = Trace([0.0, 1.0, TOTAL - 0.5, TOTAL], [1.0, 1.2, 1.2, 1.2])
    result = graded(voltage, flat(100.0))
    check = named(result, "power recovery after over voltage")
    assert check is None or check.passed is None


def test_a_run_with_no_dip_says_there_is_nothing_to_recover_from():
    result = graded(dip(1.25, 0.2), power_back_at(2.1))
    assert named(result, "power recovery").detail == (
        "voltage never falls below 0.90 pu, so there is no dip to recover from")


@pytest.mark.parametrize("code", [ERCOT, EIRGRID_110, ENERGINET])
def test_other_codes_do_not_grade_recovery_after_an_over_voltage(code):
    voltage = Trace([0.0, 1.0, 1.1, 1.6, TOTAL], [1.0, 0.5, 1.0, 1.0, 1.0])
    result = graded(voltage, power_back_at(1.2), code=code)
    assert named(result, "power recovery after over voltage") is None
    assert code.recovery_after_swell is False


def test_ercot_keeps_its_recovery_message_for_a_run_with_no_dip():
    voltage = dip(1.15, 0.5)
    result = graded(voltage, flat(100.0), code=ERCOT)
    assert named(result, "power recovery").detail == (
        "voltage never returns above 0.90 pu")


# ---------------------------------------------------- the recovery time setting

def test_a_directed_recovery_time_is_graded_and_named():
    code = with_directed_recovery(CODE, 5.0)
    assert code.name == (
        "CEA 2026 draft, inverter-interfaced bulk consumers, recovery time "
        "set to 5 s")
    assert [(p.seconds, p.fraction) for p in code.recovery] == [(5.0, 0.90)]
    assert graded(dip(0.5, 0.5), power_back_at(6.0), code=code).verdict == (
        RIDES_THROUGH)
    assert graded(dip(0.5, 0.5), power_back_at(6.6), code=code).verdict == TRIPS


@pytest.mark.parametrize("seconds", [1.0, 10.0])
def test_the_ends_of_the_range_may_be_directed(seconds):
    assert with_directed_recovery(CODE, seconds).recovery[0].seconds == seconds


@pytest.mark.parametrize("seconds", [0.5, 0.999, 10.01, 30.0])
def test_a_setting_outside_the_range_is_refused(seconds):
    with pytest.raises(ValueError, match="outside the 1 to 10 s range"):
        with_directed_recovery(CODE, seconds)


@pytest.mark.parametrize("code", [ERCOT, ENERGINET, EIRGRID_110])
def test_a_code_with_a_fixed_recovery_time_refuses_a_setting(code):
    with pytest.raises(ValueError, match="fixed recovery time"):
        with_directed_recovery(code, 2.0)


# --------------------------------------------------------- the series of dips

def train(dips, gap=1.0, start=1.0, tail=5.0):
    """A voltage run of `dips`, (depth, seconds) pairs, with `gap` seconds
    at nominal voltage after each. Returns the run and each dip's start."""
    times, values, starts = [0.0], [1.0], []
    t = start
    for depth, seconds in dips:
        starts.append(t)
        times += [t, t + seconds]
        values += [depth, 1.0]
        t += seconds + gap
    times.append(t + tail)
    values.append(1.0)
    return Trace(times, values), starts


def off_from(when, total):
    """Connected until `when`, then not."""
    return Trace([0.0, when, total], [1.0, 0.0, 0.0])


def series_graded(voltage, connected=None, code=CODE):
    """Graded with power held at 100 throughout, sampled with the voltage."""
    total = voltage.times[-1]
    return grade(
        voltage,
        connected or flat(1.0, total),
        Trace(list(voltage.times), [100.0] * len(voltage.times)),
        flat(1.0, total),
        100.0,
        1.0,
        code=code,
    )


SHALLOW = (0.8, 0.1)
DEEP = (0.4, 0.1)


def test_the_series_limits_are_the_drafts():
    series = CODE.dip_series
    assert (series.count, series.window_seconds, series.below_pu) == (
        15, 300.0, 0.90)
    assert (series.deep_count, series.deep_below_pu) == (6, 0.50)


def test_the_test_series():
    series = CODE.dip_series
    deep, shallow = (0.15, 0.3), (0.85, 3.0)
    assert series.test == (deep, shallow) * 6 + (shallow,) * 3
    assert series.gap_beyond_recovery_seconds == 0.01
    assert series.test == C.SERIES_TEST


def test_each_test_dip_is_a_corner_and_must_be_ridden_through():
    corners = CODE.voltage.corner_points()
    for depth, seconds in set(CODE.dip_series.test):
        assert (depth, seconds) in corners
        assert ride_through_required(dip(depth, seconds), CODE.voltage)[0]


def test_fifteen_dips_are_all_graded():
    voltage, starts = train([SHALLOW] * 15)
    result = series_graded(voltage)
    assert result.verdict == RIDES_THROUGH
    check = named(result, "repeated dips")
    assert check.passed is None
    assert check.detail == (
        "at most 15 dips below 0.90 pu and at most 0 below 0.50 pu inside "
        "any 5 minutes; this code asks a facility to ride through up to 15 "
        "dips below 0.90 pu in any 5 minutes, up to 6 of them below 0.50 pu, "
        "so every dip is graded")
    assert check.clause == "Regulations 157 and 158"


def test_dropping_out_at_the_fifteenth_dip_trips():
    voltage, starts = train([SHALLOW] * 15)
    result = series_graded(voltage, off_from(starts[14], voltage.times[-1]))
    assert result.verdict == TRIPS
    assert result.trip_driver == "stays connected"


def test_dropping_out_at_the_sixteenth_dip_is_beyond_the_draft():
    voltage, starts = train([SHALLOW] * 16)
    result = series_graded(voltage, off_from(starts[15], voltage.times[-1]))
    assert result.verdict == RIDES_THROUGH
    check = named(result, "repeated dips")
    assert check.detail == (
        f"the dip that starts at {starts[15]:.3f} s makes 16 dips below "
        f"0.90 pu inside 5 minutes, 0 of them below 0.50 pu; this code asks "
        f"a facility to ride through up to 15 dips below 0.90 pu in any "
        f"5 minutes, up to 6 of them below 0.50 pu, so the run is graded up "
        f"to {starts[15]:.3f} s")


def test_dropping_out_just_before_the_sixteenth_dip_trips():
    voltage, starts = train([SHALLOW] * 16)
    result = series_graded(
        voltage, off_from(starts[15] - 0.001, voltage.times[-1]))
    assert result.verdict == TRIPS


def test_six_deep_dips_are_graded_and_a_seventh_is_beyond_the_draft():
    voltage, starts = train([DEEP] * 7)
    total = voltage.times[-1]
    assert series_graded(voltage, off_from(starts[5], total)).verdict == TRIPS
    beyond = series_graded(voltage, off_from(starts[6], total))
    assert beyond.verdict == RIDES_THROUGH
    assert "makes 7 dips below 0.90 pu inside 5 minutes, 7 of them below " \
        "0.50 pu" in named(beyond, "repeated dips").detail


def test_a_dip_to_exactly_0_5_pu_is_not_a_deep_one():
    voltage, starts = train([(0.5, 0.1)] * 7)
    result = series_graded(voltage, off_from(starts[6], voltage.times[-1]))
    assert result.verdict == TRIPS
    assert "at most 0 below 0.50 pu" in named(result, "repeated dips").detail


def test_shallow_and_deep_dips_are_counted_together():
    voltage, starts = train([DEEP] * 6 + [SHALLOW] * 10)
    result = series_graded(voltage, off_from(starts[15], voltage.times[-1]))
    assert result.verdict == RIDES_THROUGH
    assert "makes 16 dips below 0.90 pu inside 5 minutes, 6 of them" in (
        named(result, "repeated dips").detail)


def test_a_window_includes_both_its_ends():
    first, _ = train([SHALLOW] * 15)
    times = list(first.times[:-1]) + [301.0, 301.1, 310.0]
    values = list(first.values[:-1]) + [0.8, 1.0, 1.0]
    voltage = Trace(times, values)
    result = series_graded(voltage, off_from(301.0, 310.0))
    assert result.verdict == RIDES_THROUGH


def test_a_dip_more_than_5_minutes_after_the_first_starts_a_new_count():
    first, _ = train([SHALLOW] * 15)
    times = list(first.times[:-1]) + [301.001, 301.1, 310.0]
    values = list(first.values[:-1]) + [0.8, 1.0, 1.0]
    voltage = Trace(times, values)
    result = series_graded(voltage, off_from(301.001, 310.0))
    assert result.verdict == TRIPS
    assert "at most 15 dips" in named(result, "repeated dips").detail


def test_a_reclose_without_recovery_is_counted_with_the_fault_before_it():
    voltage, starts = train([SHALLOW] * 14 + [(0.8, 0.1)])
    end = starts[14] + 0.1
    times = list(voltage.times[:-2]) + [end, end + 0.1, end + 0.2, end + 5]
    values = list(voltage.values[:-2]) + [0.85, 0.8, 1.0, 1.0]
    voltage = Trace(times, values)
    result = series_graded(voltage, off_from(end + 0.1, end + 5))
    assert result.verdict == TRIPS
    assert "at most 15 dips" in named(result, "repeated dips").detail


def test_a_reclose_after_recovery_counts_as_a_second_dip():
    voltage, starts = train([SHALLOW] * 16, gap=0.2)
    result = series_graded(voltage, off_from(starts[15], voltage.times[-1]))
    assert result.verdict == RIDES_THROUGH


def test_dropping_out_early_in_a_long_series_still_trips():
    voltage, starts = train([SHALLOW] * 20)
    result = series_graded(voltage, off_from(starts[2], voltage.times[-1]))
    assert result.verdict == TRIPS
    assert result.trip_driver == "stays connected"


@pytest.mark.parametrize("code, failing", [
    (CODE, "stays connected"),
    (with_directed_recovery(CODE, 10.0), "power recovery"),
    (replace(CODE, current_limit_pu=1.5), "current ceiling"),
])
def test_everything_after_the_cut_is_left_out(code, failing):
    """Power and current fail, and the facility drops out, as the sixteenth
    dip starts, 10 s into the run and inside a recovery time set to
    10 s. None of it is graded. Each code here shows one failure that the
    cut hides."""
    voltage, starts = train([SHALLOW] * 16, gap=0.5)
    total = voltage.times[-1]
    bad = starts[15]
    times = list(voltage.times)
    traces = (
        off_from(bad, total),
        Trace(times, [100.0 if t < bad else 0.0 for t in times]),
        Trace(times, [1.0 if t < bad else 9.0 for t in times]),
    )
    whole = grade(voltage, *traces, 100.0, 1.0,
                  code=replace(code, dip_series=None))
    assert failing in [c.name for c in whole.failed()]
    result = grade(voltage, *traces, 100.0, 1.0, code=code)
    assert result.verdict == RIDES_THROUGH
    assert "16 separate disturbances" not in named(result, "envelope").detail
    assert "15 separate disturbances" in named(result, "envelope").detail


def test_a_trace_that_starts_after_the_cut_is_held_at_its_first_value():
    voltage, starts = train([SHALLOW] * 16)
    total = voltage.times[-1]
    late = Trace([starts[15] + 1.0, total], [1.0, 1.0])
    result = grade(voltage, flat(1.0, total),
                   Trace(list(voltage.times), [100.0] * len(voltage.times)),
                   late, 100.0, 1.0, code=CODE)
    assert result.verdict == RIDES_THROUGH


def test_a_single_dip_has_no_series_check():
    assert named(graded(dip(0.5, 0.5), power_back_at(2.0)),
                 "repeated dips") is None


@pytest.mark.parametrize("code", [ERCOT, EIRGRID_110, ENERGINET])
def test_other_codes_grade_every_dip(code):
    assert code.dip_series is None
    voltage, starts = train([SHALLOW] * 16)
    result = series_graded(voltage, off_from(starts[15], voltage.times[-1]),
                           code=code)
    assert result.verdict == TRIPS
    assert named(result, "repeated dips") is None


@pytest.mark.parametrize("change, words", [
    ({"count": 0}, "at least one dip"),
    ({"deep_count": 16}, "deep count"),
    ({"window_seconds": 0.0}, "positive"),
    ({"gap_beyond_recovery_seconds": 0.0}, "positive"),
    ({"deep_below_pu": 0.95}, "go below the dip level"),
    ({"test": ()}, "at least one dip"),
    ({"test": ((0.9, 1.0),)}, "each test dip"),
    ({"test": ((0.5, 0.0),)}, "each test dip"),
    ({"test": ((0.85, 3.0),) * 16}, "fit inside"),
    ({"test": ((0.15, 0.3),) * 7}, "fit inside"),
])
def test_a_series_that_breaks_the_rules_is_refused(change, words):
    with pytest.raises(ValueError, match=words):
        replace(CODE.dip_series, **change)


def test_the_series_profile():
    sags = ((0.15, 0.3), (0.85, 3.0))
    profile = sag_series(sags, 1.0, start_s=0.5)
    assert [profile(t) for t in (0.49, 0.5, 0.79, 0.8, 1.79, 1.8, 4.79, 4.8)] \
        == [1.0, 0.15, 0.15, 1.0, 1.0, 0.85, 0.85, 1.0]
    assert sag_series_end(sags, 1.0, start_s=0.5) == pytest.approx(4.8)
    assert sag_series_end(CODE.dip_series.test, 1.0) == pytest.approx(
        0.5 + 6 * 0.3 + 9 * 3.0 + 14 * 1.0)
    with pytest.raises(ValueError):
        sag_series((), 1.0)


# Every setting from 1.0 to 10.0 s in steps of 0.1 s, and two off the grid.
SETTINGS = [round(1.0 + 0.1 * i, 1) for i in range(91)] + [1.25, 1.2345]


@pytest.mark.parametrize("seconds", SETTINGS)
def test_every_test_dip_lasts_exactly_its_length_at_any_setting(seconds):
    # Where each dip should start, worked out in exact fractions, then
    # read at the model's own time steps, t = step * 0.1 ms.
    dt = 1e-4
    code = with_directed_recovery(CODE, seconds)
    test = code.dip_series.test
    profile = sag_series(test, _series_gap(code), SERIES_START_S)
    gap = Fraction(repr(seconds)) + Fraction(
        repr(C.SERIES_GAP_BEYOND_RECOVERY_SECONDS))
    begin = Fraction(repr(SERIES_START_S))
    for depth, length in test:
        first = begin / Fraction(repr(dt))
        steps = Fraction(repr(length)) / Fraction(repr(dt))
        assert first.denominator == 1 and steps.denominator == 1
        first, steps = int(first), int(steps)
        assert profile((first - 1) * dt) == 1.0
        assert profile(first * dt) == depth
        assert profile((first + steps - 1) * dt) == depth
        assert profile((first + steps) * dt) == 1.0
        begin += Fraction(repr(length)) + gap


# ------------------------------------------------- recovery after every dip

def stepped(points, total):
    """Power of 100 from 0 s, then each (time, value) in turn."""
    times = [0.0] + [t for t, _ in points] + [total]
    values = [100.0] + [v for _, v in points] + [points[-1][1]]
    return Trace(times, values)


def run(voltage, power):
    total = voltage.times[-1]
    return grade(voltage, flat(1.0, total), power, flat(1.0, total), 100.0,
                 1.0, code=CODE)


def test_recovery_is_graded_after_every_dip():
    voltage, starts = train([SHALLOW] * 3, gap=2.0)
    ends = [s + 0.1 for s in starts]
    total = voltage.times[-1]
    on_time = stepped([(starts[0], 0.0), (ends[0] + 0.2, 100.0),
                       (starts[1], 0.0), (ends[1] + 0.4, 100.0),
                       (starts[2], 0.0), (ends[2] + 0.6, 100.0)], total)
    result = run(voltage, on_time)
    assert result.verdict == RIDES_THROUGH
    assert named(result, "power recovery").detail == (
        "back to 90% after each of the 3 dips, the slowest in 0.600 s, after "
        "dip 3, against 1.0 s allowed")
    late = stepped([(starts[0], 0.0), (ends[0] + 0.2, 100.0),
                    (starts[1], 0.0), (ends[1] + 0.2, 100.0),
                    (starts[2], 0.0), (ends[2] + 1.5, 100.0)], total)
    result = run(voltage, late)
    assert result.verdict == TRIPS
    assert result.trip_driver == "power recovery"
    assert named(result, "power recovery").detail == (
        "after dip 3 of 3, never returns to 90% of pre-disturbance power")


def test_the_first_dip_that_fails_recovery_is_named():
    voltage, starts = train([SHALLOW] * 3, gap=2.0)
    power = stepped([(starts[0], 0.0), (starts[0] + 0.3, 100.0),
                     (starts[1], 0.0)], voltage.times[-1])
    result = run(voltage, power)
    assert named(result, "power recovery").detail == (
        "after dip 2 of 3, never returns to 90% of pre-disturbance power")
    assert [c.name for c in result.checks].count("power recovery") == 1


def test_a_code_without_the_flag_grades_the_first_dip_only():
    voltage, starts = train([SHALLOW] * 3, gap=2.0)
    late = stepped([(starts[0] + 0.2, 100.0), (starts[2], 0.0),
                    (starts[2] + 1.6, 100.0)], voltage.times[-1])
    first_only = replace(CODE, recovery_after_each_dip=False)
    total = voltage.times[-1]
    result = grade(voltage, flat(1.0, total), late, flat(1.0, total), 100.0,
                   1.0, code=first_only)
    assert result.verdict == RIDES_THROUGH
    assert run(voltage, late).verdict == TRIPS


def test_a_dip_with_the_next_too_soon_is_not_graded_on_recovery():
    voltage, starts = train([SHALLOW] * 2, gap=0.5)
    power = stepped([(starts[0], 0.0), (starts[1] + 0.3, 100.0)],
                    voltage.times[-1])
    result = run(voltage, power)
    assert result.verdict == RIDES_THROUGH
    assert named(result, "power recovery").detail == (
        "back to 90% after each of the 1 dips graded, of 2, the slowest in "
        "0.200 s, after dip 2, against 1.0 s allowed; dip 1 is followed by "
        "the next within 1.0 s of the voltage coming back, so not graded on "
        "recovery")


def test_a_next_dip_as_the_window_closes_is_judged_just_before_it():
    voltage, starts = train([SHALLOW] * 2, gap=1.0)
    ends = [s + 0.1 for s in starts]
    total = voltage.times[-1]
    back = stepped([(starts[0], 0.0), (ends[0] + 0.5, 100.0),
                    (starts[1], 0.0), (ends[1] + 0.1, 100.0)], total)
    assert run(voltage, back).verdict == RIDES_THROUGH
    not_back = stepped([(starts[0], 0.0), (starts[1], 100.0),
                        (ends[1] + 0.1, 100.0)], total)
    result = run(voltage, not_back)
    assert result.verdict == TRIPS
    assert named(result, "power recovery").detail == (
        "after dip 1 of 2, never returns to 90% of pre-disturbance power")


def test_a_next_dip_exactly_as_the_time_is_up_is_graded_after_rounding():
    # Back at 0.90 pu at 1.006 s and down again at 2.006 s: exactly 1 s,
    # though 1.006 + 1.0 comes out a hair above 2.006 in floating point.
    voltage = Trace([0.0, 0.906, 1.006, 2.006, 2.106, 8.0],
                    [1.0, 0.8, 1.0, 0.8, 1.0, 1.0])
    power = stepped([(0.906, 0.0), (2.206, 100.0)], 8.0)
    result = run(voltage, power)
    assert result.verdict == TRIPS
    assert named(result, "power recovery").detail == (
        "after dip 1 of 2, never returns to 90% of pre-disturbance power")


def sampled(total, value):
    """A trace sampled every 1 ms, `value(t)` at each sample."""
    times = [i / 1000 for i in range(round(total * 1000) + 1)]
    return Trace(times, [value(t) for t in times])


def slow_power(starts, back_after):
    """Nothing from each dip's start until `back_after` seconds after the
    voltage is back, 100 otherwise; the dips are SHALLOW."""
    def value(t):
        return 0.0 if any(
            s <= t < s + SHALLOW[1] + back_after for s in starts) else 100.0
    return value


def test_the_cut_counts_as_the_next_dip_for_recovery():
    # Dips 0.5 s apart, power back 0.8 s after each. With 15 dips the last
    # one is graded and passes. A sixteenth, past the draft, cuts the run at
    # its start, 0.5 s after dip 15: dip 15 is then followed by the next too
    # soon, as every dip before it is, and none is graded on recovery.
    for count, graded_detail in [
        (15, "back to 90% after each of the 1 dips graded, of 15, the "
             "slowest in 0.800 s, after dip 15, against 1.0 s allowed"),
        (16, "no dip is followed by 1.0 s at or above 0.90 pu"),
    ]:
        voltage, starts = train([SHALLOW] * count, gap=0.5)
        total = voltage.times[-1]
        power = sampled(total, slow_power(starts, 0.8))
        result = run(voltage, power)
        assert result.verdict == RIDES_THROUGH
        assert named(result, "power recovery").detail.startswith(
            graded_detail)


def test_a_cut_exactly_as_the_time_is_up_is_judged_just_before_it():
    # Dip 15 back at 0.90 pu, then exactly 1 s to the sixteenth dip's start.
    dips = [SHALLOW] * 16
    voltage, starts = train(dips, gap=1.0)
    total = voltage.times[-1]
    sixteenth = starts[15]
    back = sampled(total, lambda t: 100.0 if t < starts[14] or t >= starts[14]
                   + 0.5 else 0.0)
    assert run(voltage, back).verdict == RIDES_THROUGH
    late = sampled(total, lambda t: 100.0 if t < starts[14] or t >= sixteenth
                   else 0.0)
    result = run(voltage, late)
    assert result.verdict == TRIPS
    assert named(result, "power recovery").detail == (
        "after dip 15 of 15, never returns to 90% of pre-disturbance power")


def overshoot_then_reclose(reclose_at, power):
    """A dip to 0.5 pu at 1.0 s for 0.1 s, a rise to 1.15 pu until 1.15 s,
    and a reclose dip to 0.5 pu from `reclose_at` for 0.4 s."""
    def voltage(t):
        if 1.0 <= t < 1.1 or reclose_at <= t < reclose_at + 0.4:
            return 0.5
        if 1.1 <= t < 1.15:
            return 1.15
        return 1.0
    return run(sampled(8.0, voltage), sampled(8.0, power))


def test_a_dip_soon_after_a_rise_leaves_the_rise_ungraded_on_recovery():
    # Power back 0.1 s after the first dip and 0.2 s after the reclose.
    def power(t):
        return 0.0 if 1.0 <= t < 1.2 or 1.9 <= t < 2.5 else 100.0
    result = overshoot_then_reclose(1.9, power)
    assert result.verdict == RIDES_THROUGH
    rise = named(result, "power recovery after over voltage")
    assert rise.passed is None
    assert rise.detail == (
        "a dip starts within 1.0 s of the voltage coming back to 1.10 pu or "
        "below, so not graded on recovery")
    assert named(result, "power recovery").passed is True


def test_a_dip_as_the_rise_recovery_time_is_up_is_judged_just_before_it():
    # Back at 1.10 pu or below at 1.15 s; the reclose starts at 2.15 s.
    def back(t):
        return 0.0 if 1.0 <= t < 1.2 or 2.15 <= t < 2.65 else 100.0
    result = overshoot_then_reclose(2.15, back)
    assert named(result, "power recovery after over voltage").passed is True

    def not_back(t):
        return 0.0 if 1.0 <= t < 2.65 else 100.0
    result = overshoot_then_reclose(2.15, not_back)
    assert result.verdict == TRIPS
    assert named(result, "power recovery after over voltage").detail == (
        "never returns to 90% of pre-disturbance power")


def test_a_cut_soon_after_a_rise_leaves_the_rise_ungraded_on_recovery():
    # Fifteen dips, a rise to 1.15 pu for 50 ms, and a sixteenth dip 0.5 s
    # after it. The run is cut at the sixteenth, which counts as the dip
    # after the rise. Power is low from the rise until 0.85 s after it.
    starts = [1.0 + 2.1 * i for i in range(15)]
    rise = starts[-1] + SHALLOW[1] + 2.0
    sixteenth = rise + 0.05 + 0.5
    total = sixteenth + 5.0

    def voltage(t):
        if any(s <= t < s + SHALLOW[1] for s in starts + [sixteenth]):
            return SHALLOW[0]
        return 1.15 if rise <= t < rise + 0.05 else 1.0

    result = run(sampled(total, voltage),
                 sampled(total, lambda t: 0.0 if rise <= t < rise + 0.9
                         else 100.0))
    assert result.verdict == RIDES_THROUGH
    assert named(result, "power recovery after over voltage").detail == (
        "a dip starts within 1.0 s of the voltage coming back to 1.10 pu or "
        "below, so not graded on recovery")


def test_every_recovery_is_against_the_power_before_the_first_dip():
    voltage, starts = train([SHALLOW] * 2, gap=2.0)
    ends = [s + 0.1 for s in starts]
    power = stepped([(starts[0], 0.0), (ends[0] + 0.2, 95.0),
                     (starts[1], 0.0), (ends[1] + 0.2, 88.0)],
                    voltage.times[-1])
    result = run(voltage, power)
    assert result.verdict == TRIPS
    assert named(result, "power recovery").detail == (
        "after dip 2 of 2, never returns to 90% of pre-disturbance power")


def test_a_last_dip_the_voltage_never_leaves_is_named():
    times = [0.0, 1.0, 1.1, 3.0, 4.0]
    voltage = Trace(times, [1.0, 0.8, 1.0, 0.8, 0.8])
    power = stepped([(1.0, 0.0), (1.3, 100.0)], 4.0)
    result = run(voltage, power)
    assert named(result, "power recovery").detail == (
        "back to 90% after each of the 1 dips graded, of 2, the slowest in "
        "0.200 s, after dip 1, against 1.0 s allowed; the voltage never "
        "returns above 0.90 pu after dip 2")


def test_no_dip_left_to_grade_is_reported_not_failed():
    times = [0.0, 1.0, 1.1, 1.6, 4.0]
    voltage = Trace(times, [1.0, 0.8, 1.0, 0.8, 0.8])
    result = run(voltage, stepped([(1.0, 0.0)], 4.0))
    check = named(result, "power recovery")
    assert check.passed is None
    assert check.detail == (
        "no dip is followed by 1.0 s at or above 0.90 pu; dip 1 is followed "
        "by the next within 1.0 s of the voltage coming back, so not graded "
        "on recovery; the voltage never returns above 0.90 pu after dip 2")


def test_a_directed_time_is_used_after_every_dip():
    voltage, starts = train([SHALLOW] * 3, gap=4.0)
    ends = [s + 0.1 for s in starts]
    power = stepped([(starts[0], 0.0), (ends[0] + 0.2, 100.0),
                     (starts[1], 0.0), (ends[1] + 2.5, 100.0),
                     (starts[2], 0.0), (ends[2] + 0.2, 100.0)],
                    voltage.times[-1])
    total = voltage.times[-1]
    directed = with_directed_recovery(CODE, 3.0)
    result = grade(voltage, flat(1.0, total), power, flat(1.0, total), 100.0,
                   1.0, code=directed)
    assert result.verdict == RIDES_THROUGH
    assert "the slowest in 2.500 s, after dip 2, against 3.0 s allowed" in (
        named(result, "power recovery").detail)
    assert run(voltage, power).verdict == TRIPS


def test_one_dip_keeps_the_first_dip_messages():
    result = graded(dip(0.5, 0.5), power_back_at(2.0))
    assert named(result, "power recovery").detail == (
        "back to 90% in 0.500 s against 1.0 s allowed")


# ------------------------------------------------------------------ frequency

@pytest.mark.parametrize("hz, minimum", [
    (47.5, CONTINUOUS), (48.0, CONTINUOUS), (49.5, CONTINUOUS),
    (50.0, CONTINUOUS), (50.5, CONTINUOUS), (52.0, CONTINUOUS),
    (47.49, NOT_REQUIRED_BAND), (52.01, NOT_REQUIRED_BAND),
])
def test_the_frequency_range(hz, minimum):
    assert C.FREQUENCY.minimum_time(hz) == minimum


@pytest.mark.parametrize("hz, verdict", [
    (48.0, RIDES_THROUGH), (47.5, RIDES_THROUGH), (51.9, RIDES_THROUGH),
    (52.0, RIDES_THROUGH), (47.4, NOT_REQUIRED), (52.1, NOT_REQUIRED),
])
def test_frequency_deviations(hz, verdict):
    frequency = Trace([0.0, 1.0, 600.0, 610.0], [50.0, hz, 50.0, 50.0])
    result = grade_frequency(frequency, flat(1.0, 610.0), flat(0.0, 610.0),
                             100.0, code=CODE)
    assert result.verdict == verdict


def test_disconnecting_during_a_frequency_deviation_trips():
    frequency = Trace([0.0, 1.0, 60.0, 70.0], [50.0, 48.0, 50.0, 50.0])
    connected = Trace([0.0, 30.0, 70.0], [1.0, 0.0, 0.0])
    result = grade_frequency(frequency, connected, flat(100.0, 70.0), 100.0,
                             code=CODE)
    assert result.verdict == TRIPS
    assert named(result, "stays connected").clause == "Regulation 159"


def test_no_obligation_to_keep_consuming_through_a_frequency_deviation():
    frequency = Trace([0.0, 1.0, 60.0, 70.0], [50.0, 48.0, 50.0, 50.0])
    result = grade_frequency(frequency, flat(1.0, 70.0), flat(0.0, 70.0), 100.0,
                             code=CODE)
    assert named(result, "keeps consuming") is None


# ------------------------------------------------------------------ the code

def test_the_code_is_listed_and_says_draft():
    assert CODES["cea-2026-draft"] is CODE
    assert "draft" in CODE.name
    assert "A draft, not in force" in CODE.source
    assert "A draft, not in force" in CODE.notes


def test_the_obligations_the_code_carries():
    assert CODE.voltage is C.PROFILE
    assert CODE.frequency is C.FREQUENCY
    assert [(p.seconds, p.fraction) for p in CODE.recovery] == [(1.0, 0.90)]
    assert CODE.recovery_voltage_pu == 0.90
    assert CODE.current_limit_pu is None
    assert CODE.current_blocking_allowed is False
    assert CODE.keep_consuming_above_pu is None
    assert CODE.frequency_keep_consuming is False
    assert CODE.transfer is None
    assert CODE.min_sags is None
    assert CODE.applies_from_mw == 50.0
    assert CODE.recovery_after_swell is True
    assert CODE.recovery_adjustable == (1.0, 10.0)


def test_what_the_code_leaves_out_and_why():
    out = dict(CODE.out_of_scope)
    for clause in ("132", "134 to 136, Figures 11 and 12", "140 and 141",
                   "142, Table 6, 144 to 149 and 151 to 156",
                   "159, rated power and proviso", "160 and 161", "162",
                   "163 to 168"):
        assert out[clause]


def test_the_open_questions_name_the_readings():
    text = " ".join(CODE.open_questions)
    for words in ("draft regulations", "inverter-interfaced", "50 MW",
                  "restoration of voltage", "read by eye", "47.5",
                  "Regulation 157", "at least 6 below 0.5 pu",
                  "Regulation 158", "automatic reclose"):
        assert words in text
    assert len(CODE.open_questions) == 7


def test_each_check_names_its_regulation():
    result = graded(dip(0.5, 0.5), power_back_at(2.0))
    assert named(result, "envelope").clause == (
        "Regulations 143 and 150, Figures 13 and 14")
    assert named(result, "stays connected").clause == "Regulations 143 and 150"
    assert named(result, "power recovery").clause == (
        "Provisos to regulations 144 and 151")


@pytest.mark.parametrize("code", [ERCOT, EIRGRID_110, ENERGINET])
def test_other_codes_grade_a_facility_of_any_size(code):
    assert code.applies_from_mw is None
    assert code.recovery_adjustable is None


# --------------------------------------------------------- the command line

def test_codes_lists_the_draft(capsys):
    assert main(["codes"]) == 0
    out = capsys.readouterr().out
    assert "cea-2026-draft" in out
    assert "CEA 2026 draft, inverter-interfaced bulk consumers" in out
    assert "recovery: 90% in 1 s" in out


def test_check_grades_a_facility_of_50_mw_or_more(tmp_path):
    out = tmp_path / "report.json"
    code = main(["check", facility_file(tmp_path, rated_power_mw=50),
                 "--code", "cea-2026-draft", "--out", str(out)])
    report = json.loads(out.read_text())
    assert code in (0, 1)
    assert [(c["depth_pu"], c["duration_s"]) for c in report["cells"]] == [
        (0.85, 3.0), (0.33, 0.994), (0.15, 0.3)]
    assert "not_applicable" not in report


def test_check_grades_nothing_below_50_mw(tmp_path, capsys):
    out = tmp_path / "report.json"
    assert main(["check", facility_file(tmp_path, rated_power_mw=49.9),
                 "--code", "cea-2026-draft", "--out", str(out)]) == 2
    report = json.loads(out.read_text())
    assert report["verdict"] == NOT_REQUIRED
    assert report["cells"] == []
    assert "series" not in report
    assert "from 50 MW at the point of interconnection" in report[
        "not_applicable"]
    assert "this facility is 49.9 MW, so nothing is graded" in (
        capsys.readouterr().out)


def test_check_on_other_codes_ignores_size(tmp_path):
    out = tmp_path / "report.json"
    main(["check", facility_file(tmp_path, rated_power_mw=10), "--code",
          "ercot", "--out", str(out)])
    report = json.loads(out.read_text())
    assert report["cells"] and "not_applicable" not in report


def test_check_uses_a_directed_recovery_time(tmp_path):
    out = tmp_path / "report.json"
    main(["check", facility_file(tmp_path, directed_recovery_s=5),
          "--code", "cea-2026-draft", "--out", str(out)])
    report = json.loads(out.read_text())
    assert report["code"].endswith("recovery time set to 5 s")
    assert report["series"]["gap_s"] == pytest.approx(5.01)


@pytest.mark.parametrize("seconds", [1.5, 3.9])
def test_check_grades_the_series_at_a_directed_time(tmp_path, seconds):
    out = tmp_path / "report.json"
    main(["check", facility_file(tmp_path, directed_recovery_s=seconds),
          "--code", "cea-2026-draft", "--out", str(out)])
    report = json.loads(out.read_text())
    assert report["series"]["gap_s"] == pytest.approx(seconds + 0.01)
    assert report["series"]["verdict"] == RIDES_THROUGH


@pytest.mark.parametrize("seconds, code", [(5, "ercot"), (12, "cea-2026-draft")])
def test_check_refuses_a_directed_time_it_cannot_use(tmp_path, capsys, seconds,
                                                     code):
    assert main(["check", facility_file(tmp_path, directed_recovery_s=seconds),
                 "--code", code]) == 3
    assert "error:" in capsys.readouterr().err


@pytest.fixture(scope="module")
def sweep_run(tmp_path_factory):
    """One sweep of every archetype, as its table and its printed text."""
    out = tmp_path_factory.mktemp("sweep") / "sweep.json"
    text = io.StringIO()
    with contextlib.redirect_stdout(text):
        assert main(["sweep", "--code", "cea-2026-draft", "--out",
                     str(out)]) == 0
    return json.loads(out.read_text()), text.getvalue()


@pytest.fixture
def sweep_table(sweep_run):
    return sweep_run[0]


def test_the_sweep_has_no_error_cells(sweep_table):
    verdicts = {c["verdict"] for row in sweep_table["rows"].values()
                for c in row["cells"] + [row["series"]]}
    assert verdicts <= {RIDES_THROUGH, TRIPS}
    assert "not_applicable" not in sweep_table


def test_the_sweep_runs_the_test_series(sweep_table):
    assert [(d["depth_pu"], d["duration_s"])
            for d in sweep_table["series"]["dips"]] == list(
        CODE.dip_series.test)
    assert sweep_table["series"]["gap_s"] == pytest.approx(1.01)
    rows = sweep_table["rows"]
    assert len(rows["ups-sag-counter"]["cells"]) == len(sweep_table["points"])
    assert {c["verdict"] for c in rows["ups-sag-counter"]["cells"]} == {
        RIDES_THROUGH}
    assert rows["ups-sag-counter"]["series"]["verdict"] == TRIPS
    assert rows["ups-sag-counter"]["series"]["trip_driver"] == "stays connected"
    assert rows["ups-battery"]["series"]["verdict"] == RIDES_THROUGH


def test_the_sweep_prints_the_series_column(sweep_run):
    out = sweep_run[1]
    assert "0.15/0.3s  series" in out
    assert ("series: 15 dips with 1.01 s at nominal voltage after each: 6 to "
            "0.15 pu for 0.3 s and 9 to 0.85 pu for 3 s") in out


def test_other_sweeps_have_no_series(tmp_path, monkeypatch):
    from ridethrough import cli
    from ridethrough.archetypes import ARCHETYPES

    monkeypatch.setattr(cli, "ARCHETYPES", {"ups": ARCHETYPES["ups"]})
    out = tmp_path / "sweep.json"
    main(["sweep", "--code", "energinet", "--out", str(out)])
    table = json.loads(out.read_text())
    assert "series" not in table
    assert all("series" not in row for row in table["rows"].values())


def test_check_runs_the_test_series(tmp_path, capsys):
    out = tmp_path / "report.json"
    code = main(["check", facility_file(tmp_path), "--code",
                 "cea-2026-draft", "--out", str(out)])
    report = json.loads(out.read_text())
    assert len(report["series"]["dips"]) == 15
    assert report["series"]["gap_s"] == pytest.approx(1.01)
    assert report["series"]["verdict"] == RIDES_THROUGH
    assert code == 0
    text = capsys.readouterr().out
    assert "  series of 15 dips      pass" in text


def test_a_series_trip_makes_check_trip(tmp_path):
    out = tmp_path / "report.json"
    path = facility_file(tmp_path, sag_count_trip=3)
    code = main(["check", path, "--code", "cea-2026-draft", "--out",
                 str(out)])
    report = json.loads(out.read_text())
    assert {c["verdict"] for c in report["cells"]} == {RIDES_THROUGH}
    assert report["series"]["verdict"] == TRIPS
    assert report["verdict"] == TRIPS
    assert code == 1


def test_check_on_other_codes_runs_no_series(tmp_path):
    out = tmp_path / "report.json"
    main(["check", facility_file(tmp_path), "--code", "ercot", "--out",
          str(out)])
    assert "series" not in json.loads(out.read_text())


def test_repeated_counts_the_series(capsys):
    main(["repeated", "ups-battery", "--code", "cea-2026-draft", "--depth",
          "0.8", "--duration", "0.1", "--count", "17", "--interval", "2",
          "--json"])
    payload = json.loads(capsys.readouterr().out)
    check = next(c for c in payload["checks"] if c["name"] == "repeated dips")
    assert "makes 16 dips" in check["detail"]
    assert "graded up to 30.500 s" in check["detail"]


def test_the_sweep_below_50_mw_grades_nothing(tmp_path):
    out = tmp_path / "sweep.json"
    assert main(["sweep", "--code", "cea-2026-draft", "--rated-power", "40e6",
                 "--out", str(out)]) == 0
    table = json.loads(out.read_text())
    verdicts = {c["verdict"] for row in table["rows"].values()
                for c in row["cells"] + [row["series"]]}
    assert verdicts == {NOT_REQUIRED}
    assert "40 MW" in table["not_applicable"]


def test_simulate_below_50_mw_grades_nothing(capsys):
    assert main(["simulate", "ups-battery", "--code", "cea-2026-draft",
                 "--rated-power", "40e6", "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["verdict"] == NOT_REQUIRED
    assert payload["model_trip_driver"] is None
    assert payload["checks"][0]["name"] == "applies"


def test_repeated_below_50_mw_grades_nothing():
    assert main(["repeated", "ups-battery", "--code", "cea-2026-draft",
                 "--rated-power", "40e6"]) == 2


def test_reclosing_below_50_mw_grades_nothing(capsys):
    assert main(["reclosing", "--code", "cea-2026-draft",
                 "--rated-power", "40e6"]) == 2
    assert "so nothing is graded" in capsys.readouterr().out


def test_simulate_at_50_mw_is_graded(capsys):
    main(["simulate", "ups-battery", "--code", "cea-2026-draft", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["verdict"] in (RIDES_THROUGH, TRIPS)


# ----------------------------------------------------------- the check script

def test_the_check_script_passes():
    r = subprocess.run([sys.executable, str(SCRIPT)], cwd=ROOT,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ALL CEA 2026 DRAFT CURVE CORNERS, RANGES AND CONSTANTS MATCH" in (
        r.stdout)
    assert "MISMATCH" not in r.stdout
    assert "FAIL" not in r.stdout


@pytest.fixture
def check(monkeypatch):
    monkeypatch.chdir(ROOT)
    spec = importlib.util.spec_from_file_location("check_cea2026", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_check_script_reads_both_figures(check):
    lines = check.source_lines()
    assert check.corners(lines, 13) == C.LVRT_POINTS
    assert check.corners(lines, 14) == C.HVRT_POINTS
    assert {doc for doc, _, _, _ in lines} == {"g26"}


@pytest.mark.parametrize("name, points", [
    ("LVRT_POINTS", ((0.0, 0.15), (0.3, 0.15), (3.0, 0.80), (10.0, 0.90))),
    ("LVRT_POINTS", ((0.0, 0.15), (0.3, 0.15), (3.0, 0.85))),
    ("HVRT_POINTS", ((0.0, 1.30), (0.2, 1.20), (2.5, 1.10))),
])
def test_the_check_script_catches_a_wrong_corner(check, monkeypatch, name,
                                                 points):
    lines = check.source_lines()
    assert check.check_curves(lines)
    monkeypatch.setattr(check.C, name, points)
    assert not check.check_curves(lines)


def test_the_check_script_catches_a_curve_without_the_ramp(check, monkeypatch):
    lines = check.source_lines()
    monkeypatch.setattr(check.C, "PROFILE",
                        replace(C.PROFILE, ramped_from=float("inf")))
    assert not check.check_curves(lines)


def test_the_check_script_catches_a_wrong_constant(check, monkeypatch):
    lines = check.source_lines()
    assert check.check_constants(lines)
    claims = list(check.CLAIMS)
    claims[5] = (75.0, *claims[5][1:])
    monkeypatch.setattr(check, "CLAIMS", claims)
    assert not check.check_constants(lines)


def test_the_check_script_catches_a_quote_that_is_not_in_the_source(
        check, monkeypatch):
    lines = check.source_lines()
    claims = list(check.CLAIMS)
    claims[8] = (*claims[8][:2], "within 2 seconds of restoration of voltage",
                 *claims[8][3:])
    monkeypatch.setattr(check, "CLAIMS", claims)
    assert not check.check_constants(lines)


def test_the_check_script_catches_a_moved_frequency_edge(check, monkeypatch):
    assert check.check_frequency()
    bands = list(C.FREQUENCY.bands)
    bands[3] = replace(bands[3], low=48.0)
    bands[4] = replace(bands[4], high=48.0)
    monkeypatch.setattr(check.C, "FREQUENCY", replace(C.FREQUENCY,
                                                       bands=tuple(bands)))
    assert not check.check_frequency()


def test_the_check_script_catches_a_code_built_wrongly(check, monkeypatch):
    assert check.check_code()
    monkeypatch.setattr(check, "CEA_2026_DRAFT",
                        replace(CODE, recovery_voltage_pu=0.85))
    assert not check.check_code()


@pytest.mark.parametrize("change", [
    {"count": 14}, {"window_seconds": 600.0}, {"below_pu": 0.85},
    {"deep_count": 5}, {"deep_below_pu": 0.4}])
def test_the_check_script_catches_a_wrong_series(check, monkeypatch, change):
    wrong = replace(CODE, dip_series=replace(
        CODE.dip_series, test=((0.15, 0.3),), **change))
    monkeypatch.setattr(check, "CEA_2026_DRAFT", wrong)
    assert not check.check_code()


def test_the_check_script_catches_a_code_with_no_series(check, monkeypatch):
    monkeypatch.setattr(check, "CEA_2026_DRAFT", replace(CODE, dip_series=None))
    assert not check.check_code()


def test_the_check_script_catches_a_code_that_forgets_it_is_a_draft(
        check, monkeypatch):
    monkeypatch.setattr(check, "CEA_2026_DRAFT",
                        replace(CODE, name="CEA 2026, bulk consumers"))
    assert not check.check_code()


def test_the_extract_is_shipped_and_names_its_source():
    text = (ROOT / "validate" / "src_cea_2026_draft.txt").read_text(
        encoding="utf-8")
    assert ("sha256 4792ec42cd0b1d45c9716bce51786221137e4777ccbcfbd63f3570a6203"
            "c8c77") in text
    assert "CG-DL-E-04082026-275152" in text
    assert "not in force" in text


def test_extract_lines_are_looked_up_on_their_stated_page(check):
    lines = [("g26", "P", 2, "second page words"), ("g26", "F", 2, "x"),
             ("g26", "P", 3, "not there"), ("g26", "P", 9, "past the end")]
    pages = ["first page", "the second page words are here", "third"]
    assert check.missing_from(lines, pages, "g26") == [(3, "not there"),
                                                       (9, "past the end")]
