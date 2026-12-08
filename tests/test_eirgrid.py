"""The EirGrid codes for Ireland, against what the Grid Code prints.

Every number here was read from the EirGrid Grid Code, Version 18, issue
date 27 October 2026, clauses CC.7.4.2 and CC.7.4.3, as modified by
MPID 345, and from the three documents named in `ridethrough/eirgrid.py`.
`validate/check_eirgrid.py` checks the same values against an extract of
that text, and the last tests here make sure the script can fail.

The tests on the curve's corners also pin the correction made alongside
these codes: a dip that ends exactly where a curve steps up is on the
curve, whatever the binary rounding of its sample times.
"""

import importlib.util
import json
import subprocess
import sys
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from ridethrough import eirgrid as E
from ridethrough.cli import main
from ridethrough.codes import (
    CODES,
    EIRGRID_110,
    EIRGRID_220,
    EIRGRID_400,
    ENERGINET,
    ERCOT,
)
from ridethrough.envelope import (
    CONTINUOUS,
    ENERGINET_UV_FRT,
    VoltageProfile,
)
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
SCRIPT = ROOT / "validate" / "check_eirgrid.py"
EXAMPLE = ROOT / "examples" / "eirgrid_test_faults.py"
IRELAND = (EIRGRID_110, EIRGRID_220, EIRGRID_400)
TOTAL = 5.0


def dip(depth, seconds, start=1.0, total=TOTAL, back=1.0):
    return Trace([0.0, start, start + seconds, total], [1.0, depth, back, back])


def flat(value, total=TOTAL):
    return Trace([0.0, total], [value, value])


def power_back_at(when, start=1.0, total=TOTAL, level=100.0):
    """100 before the dip, nothing from its start, `level` from `when`."""
    return Trace([0.0, start, when, total], [100.0, 0.0, level, level])


def graded(voltage, power, code=EIRGRID_110, connected=None):
    return grade(
        voltage,
        connected or flat(1.0),
        power,
        flat(1.0),
        100.0,
        1.0,
        code=code,
    )


def named(result, name):
    return next((c for c in result.checks if c.name == name), None)


# ------------------------------------------------------------------ the curve

def test_the_curve_has_the_corners_the_figure_labels():
    assert E.FRT_LABELS == ("0.15, 0%", "0.15, 50%", "0.45, 50%", "0.45, 90%")
    assert E.FRT_POINTS == ((0.00, 0.00), (0.15, 0.50), (0.45, 0.90))
    for code in IRELAND:
        assert code.voltage.points == E.FRT_POINTS
        assert code.voltage.ramped_from == float("inf")


@pytest.mark.parametrize("seconds,floor", [
    (0.0, 0.0), (0.1, 0.0), (0.149, 0.0), (0.15, 0.50), (0.3, 0.50),
    (0.449, 0.50), (0.45, 0.90), (1.0, 0.90), (2.0, 0.90), (60.0, 0.90),
])
def test_the_floor_steps_at_each_corner(seconds, floor):
    for code in IRELAND:
        assert code.voltage.floor_at(seconds) == pytest.approx(floor)


def test_a_held_voltage_meets_the_floor_just_before_it_ends():
    curve = EIRGRID_110.voltage
    assert curve.floor_before(0.15) == 0.0
    assert curve.floor_before(0.15 + 1e-6) == 0.50
    assert curve.floor_before(0.45) == 0.50
    assert curve.floor_before(0.45 + 1e-6) == 0.90


@pytest.mark.parametrize("kv,low,high", [
    (110, 0.90, 1.118), (220, 0.90, 1.114), (400, 0.90, 1.05),
])
def test_each_code_carries_the_continuous_range_of_its_system(kv, low, high):
    code = CODES[f"eirgrid-{kv}"]
    assert (code.voltage.continuous_low, code.voltage.continuous_high) == (
        low, high)
    assert E.CONTINUOUS_RANGE_PU[kv] == (low, high)


def test_the_printed_kv_ranges_agree_with_the_printed_per_unit():
    for kv, (low_kv, high_kv) in E.CONTINUOUS_RANGE_KV.items():
        low, high = E.CONTINUOUS_RANGE_PU[kv]
        assert low_kv / kv == pytest.approx(low, abs=5e-4)
        assert high_kv / kv == pytest.approx(high, abs=5e-4)


# ------------------------------------------------- EirGrid's own test faults

@pytest.mark.parametrize("start", [0.1, 0.3, 0.5, 0.7, 1.0, 1.3, 2.7, 3.9])
@pytest.mark.parametrize("test,depth,seconds,required", [
    ("A1", 0.00, 0.150, True),
    ("A2", 0.50, 0.150, True),
    ("A3", 0.50, 0.450, True),
    ("A4", 0.85, 0.450, True),
    ("A5", 0.89, 2.000, False),
])
def test_the_guide_faults_are_judged_the_same_wherever_they_start(
        test, depth, seconds, required, start):
    """A1 and A3 end exactly on a corner. Before the correction their
    verdicts turned on how the sample times rounded."""
    trace = dip(depth, seconds, start=start, total=start + seconds + 3.0)
    for code in IRELAND:
        assert ride_through_required(trace, code.voltage)[0] is required


def test_the_guide_lists_the_faults_this_package_uses():
    assert E.GUIDE_THREE_PHASE_FAULTS == (
        ("A1", 0.00, 0.150),
        ("A2", 0.50, 0.150),
        ("A3", 0.50, 0.450),
        ("A4", 0.85, 0.450),
        ("A5", 0.89, 2.000),
    )
    assert E.GUIDE_PREFAULT_PU == (0.9, 1.118)


@pytest.mark.parametrize("depth,seconds", [
    (0.00, 0.151), (0.00, 0.1501), (0.49, 0.151), (0.50, 0.451),
    (0.89, 0.451), (0.00, 0.30),
])
def test_a_dip_held_past_a_corner_is_not_required(depth, seconds):
    for start in (0.5, 1.0, 2.7):
        trace = dip(depth, seconds, start=start, total=start + seconds + 3.0)
        assert ride_through_required(trace, EIRGRID_110.voltage)[0] is False


def test_a_dip_that_recovers_in_steps_is_judged_at_each_step():
    """0 pu for 150 ms, 0.80 pu to 300 ms, then 0.95 pu: on the curve all
    the way."""
    trace = Trace([0.0, 1.0, 1.15, 1.3, TOTAL], [1.0, 0.0, 0.8, 0.95, 0.95])
    assert ride_through_required(trace, EIRGRID_110.voltage)[0] is True
    late = Trace([0.0, 1.0, 1.15, 1.46, TOTAL], [1.0, 0.0, 0.8, 0.95, 0.95])
    assert ride_through_required(late, EIRGRID_110.voltage)[0] is False


# --------------------------------------------------- the correction, Energinet

@pytest.mark.parametrize("start", [0.1, 0.3, 0.5, 0.7, 1.0, 1.3, 2.7, 3.9])
def test_energinet_zero_volts_for_exactly_150_ms_is_on_the_curve(start):
    exact = dip(0.0, 0.15, start=start, total=start + 3.15)
    assert ride_through_required(exact, ENERGINET_UV_FRT)[0] is True
    longer = dip(0.0, 0.151, start=start, total=start + 3.151)
    assert ride_through_required(longer, ENERGINET_UV_FRT)[0] is False


def test_energinet_0_35_pu_for_exactly_550_ms_is_on_the_curve():
    for start in (0.5, 1.0, 2.7):
        trace = dip(0.35, 0.55, start=start, total=start + 3.55)
        assert ride_through_required(trace, ENERGINET_UV_FRT)[0] is True


def test_the_corners_are_worked_out_exactly():
    for code in IRELAND:
        assert code.voltage.corner_points() == ((0.5, 0.45), (0.0, 0.15))
    assert ENERGINET_UV_FRT.corner_points() == (
        (0.61, 0.999), (0.35, 0.55), (0.0, 0.15))


def test_no_corner_sits_at_or_above_the_continuous_range():
    """The Irish floor reaches 0.90 pu, the bottom of the continuous range.
    A sag to 0.90 pu never leaves the range, so it would test nothing."""
    for code in CODES.values():
        for depth, _ in code.voltage.corner_points():
            assert depth < code.voltage.continuous_low


@pytest.mark.parametrize("depth,hold", [
    (0.0, 0.15), (0.3, 0.15), (0.5, 0.45), (0.85, 0.45), (0.9, 0.45),
    (0.95, 0.45),
])
def test_the_longest_hold_on_the_irish_curve(depth, hold):
    assert EIRGRID_110.voltage.longest_hold_at(depth) == pytest.approx(hold)


def test_the_longest_hold_on_a_ramp_is_solved_not_walked():
    want = 0.55 + (0.61 - 0.35) / (0.90 - 0.35) * (1.50 - 0.55)
    assert ENERGINET_UV_FRT.longest_hold_at(0.61) == pytest.approx(want)
    assert ENERGINET_UV_FRT.longest_hold_at(0.35) == pytest.approx(0.55)


def test_every_corner_is_required_and_a_millisecond_more_is_not():
    for code in (*IRELAND, ENERGINET):
        for depth, hold in code.voltage.corner_points():
            on = dip(depth, hold, total=hold + 4.0)
            assert ride_through_required(on, code.voltage)[0] is True
            past = dip(depth, hold + 0.002, total=hold + 4.0)
            assert ride_through_required(past, code.voltage)[0] is False


# ------------------------------------------- each dip from its own inception

def reclosing(first=0.150, gap=0.600, second=0.150, depth=0.0, start=1.0):
    """The auto-reclosing case of EirGrid's guide: a dip, back to nominal
    for `gap`, and a second dip."""
    t1 = start + first
    t2 = t1 + gap
    t3 = t2 + second
    return Trace([0.0, start, t1, t2, t3, t3 + 3.0],
                 [1.0, depth, 1.0, depth, 1.0, 1.0])


def test_the_auto_reclosing_case_is_two_dips_each_on_the_curve():
    """Measured from the first dip's start, the second dip would sit under
    the 0.90 pu floor and come out not required."""
    for profile in (*(c.voltage for c in IRELAND), ENERGINET_UV_FRT):
        required, reason = ride_through_required(reclosing(), profile)
        assert required is True
        assert reason.startswith("2 separate dips")


def test_a_second_dip_too_long_for_the_curve_is_not_required():
    required, reason = ride_through_required(reclosing(second=0.200),
                                             EIRGRID_110.voltage)
    assert required is False
    assert reason.startswith("dip 2 of 2: ")


def test_each_dip_is_measured_from_its_own_start():
    trace = Trace([0.0, 1.0, 1.15, 3.0, 3.45, 6.0],
                  [1.0, 0.0, 1.0, 0.5, 1.0, 1.0])
    assert ride_through_required(trace, EIRGRID_110.voltage)[0] is True


def test_a_facility_that_rides_through_the_reclose_rides_through():
    voltage = reclosing()
    power = Trace([0.0, 1.0, 1.2, voltage.times[-1]], [100.0, 0.0, 100.0, 100.0])
    r = graded(voltage, power)
    assert r.verdict == RIDES_THROUGH
    connected = Trace([0.0, 1.8, voltage.times[-1]], [1.0, 0.0, 0.0])
    r = graded(voltage, power, connected=connected)
    assert r.verdict == TRIPS
    assert r.trip_driver == "stays connected"


def test_one_dip_reads_as_it_always_has():
    required, reason = ride_through_required(dip(0.3, 0.1), EIRGRID_110.voltage)
    assert (required, reason) == (
        True, "disturbance stays on or above the floor throughout "
        "(deepest 0.300 pu)")


def test_a_dip_only_at_the_last_sample_tests_nothing():
    trace = Trace([0.0, 1.0, 2.0], [1.0, 1.0, 0.5])
    required, reason = ride_through_required(trace, EIRGRID_110.voltage)
    assert required is None
    assert reason == ("voltage leaves the continuous operating range only at "
                      "the last sample, so this run tests nothing")
    assert graded(trace, flat(100.0, 2.0)).verdict == ERROR


def test_a_floor_that_falls_or_times_that_repeat_are_refused():
    with pytest.raises(ValueError, match="never fall"):
        VoltageProfile("x", "y", "pu", ((0.0, 0.5), (0.2, 0.3)), 0.9, 1.1)
    with pytest.raises(ValueError, match="strictly increase"):
        VoltageProfile("x", "y", "pu", ((0.0, 0.0), (0.0, 0.5)), 0.9, 1.1)
    with pytest.raises(ValueError, match="no points"):
        VoltageProfile("x", "y", "pu", (), 0.9, 1.1)


# ------------------------------------------------------------- the obligations

def test_a_facility_back_within_500_ms_rides_through():
    r = graded(dip(0.0, 0.15), power_back_at(1.15 + 0.4))
    assert r.verdict == RIDES_THROUGH
    assert named(r, "power recovery").passed is True
    assert "0.400 s against 0.5 s" in named(r, "power recovery").detail


def test_exactly_500_ms_is_in_time():
    r = graded(dip(0.0, 0.15), power_back_at(1.15 + 0.5))
    assert named(r, "power recovery").passed is True
    assert r.verdict == RIDES_THROUGH


def test_a_facility_back_after_500_ms_trips_on_recovery():
    r = graded(dip(0.0, 0.15), power_back_at(1.15 + 0.6))
    assert r.verdict == TRIPS
    assert r.trip_driver == "power recovery"


def test_recovery_back_to_less_than_90_percent_trips():
    r = graded(dip(0.0, 0.15), power_back_at(1.2, level=89.0))
    assert r.verdict == TRIPS
    assert r.trip_driver == "power recovery"
    r = graded(dip(0.0, 0.15), power_back_at(1.2, level=90.0))
    assert r.verdict == RIDES_THROUGH


def test_recovery_is_timed_from_voltage_reaching_0_9_not_from_clearance():
    """Cleared at 150 ms to 0.80 pu, above 0.90 pu at 300 ms, power back
    450 ms after that. Timed from the clearance it would be 600 ms."""
    voltage = Trace([0.0, 1.0, 1.15, 1.3, TOTAL], [1.0, 0.0, 0.8, 0.95, 0.95])
    r = graded(voltage, power_back_at(1.3 + 0.45))
    assert named(r, "power recovery").passed is True
    assert r.verdict == RIDES_THROUGH


def test_the_should_in_the_recovery_clause_is_scored():
    r = graded(dip(0.0, 0.15), power_back_at(1.15 + 0.6))
    assert named(r, "power recovery").counts is True


def test_demand_may_move_to_backup_during_the_dip():
    """Drawing nothing from the grid during the dip is allowed, as EirGrid's
    Recommendation Paper explains "remain connected". No current ceiling and
    no obligation to keep consuming are checked."""
    r = graded(dip(0.50, 0.45), power_back_at(1.45 + 0.2))
    assert r.verdict == RIDES_THROUGH
    names = [c.name for c in r.checks]
    assert names == ["envelope", "stays connected", "current ceiling",
                     "power recovery"]
    ceiling = named(r, "current ceiling")
    assert ceiling.passed is None
    assert ceiling.detail == "this code sets no current ceiling"


def test_disconnecting_trips():
    connected = Trace([0.0, 1.05, TOTAL], [1.0, 0.0, 0.0])
    r = graded(dip(0.0, 0.15), power_back_at(1.2), connected=connected)
    assert r.verdict == TRIPS
    assert r.trip_driver == "stays connected"


def test_the_0_89_pu_guide_fault_is_not_required():
    r = graded(dip(0.89, 2.0, total=6.0), power_back_at(3.5, total=6.0))
    assert r.verdict == NOT_REQUIRED


def test_overvoltage_alone_is_outside_the_curve():
    """1.08 pu is above the 400 kV range and inside the 110 kV one."""
    swell = dip(1.08, 1.0)
    assert graded(swell, flat(100.0), EIRGRID_400).verdict == NOT_REQUIRED
    assert graded(swell, flat(100.0), EIRGRID_110).verdict == ERROR


def test_each_check_names_its_irish_clause():
    r = graded(dip(0.0, 0.15), power_back_at(1.3))
    assert named(r, "envelope").clause == "CC.7.4.3.2, Figure CC.7.4.3.2"
    assert named(r, "stays connected").clause == "CC.7.4.3.2"
    assert named(r, "power recovery").clause == "CC.7.4.3.2"


def test_ercot_checks_keep_their_clauses():
    voltage = dip(0.6, 0.3)
    r = grade(voltage, flat(1.0), power_back_at(1.5), flat(1.0), 100.0, 1.0,
              code=ERCOT)
    assert named(r, "envelope").clause == "Table A"
    assert named(r, "stays connected").clause == "2.15(3)"
    assert named(r, "current ceiling").clause == "2.15(3)(d)"
    assert named(r, "power recovery").clause == "2.15(3)(b) and (c)"
    assert ERCOT.clause("envelope", "Table A") == "Table A"


# ------------------------------------------------------------------ frequency

def deviation(hz, seconds, start=1.0, total=None):
    total = total or start + seconds + 5.0
    return Trace([0.0, start, start + seconds, total], [50.0, hz, 50.0, 50.0])


@pytest.mark.parametrize("hz,seconds", [
    (46.999, None), (47.0, 20.0), (47.4999, 20.0), (47.5, 5400.0),
    (48.4999, 5400.0), (48.5, 5400.0), (48.9999, 5400.0), (49.0, CONTINUOUS),
    (50.0, CONTINUOUS), (51.0, CONTINUOUS), (51.0001, 5400.0), (51.5, 5400.0),
    (51.5001, 3600.0), (52.0, 3600.0), (52.0001, None),
])
def test_the_frequency_table(hz, seconds):
    assert E.FREQUENCY.minimum_time(hz) == seconds


def test_the_frequency_rows_as_printed():
    assert [(r[0], r[3]) for r in E.FREQUENCY_ROWS] == [
        ("47 – 47.5 Hz", 20.0),
        ("47.5 – 48.5 Hz", 5400.0),
        ("48.5 – 49 Hz", 5400.0),
        ("49 – 51 Hz", CONTINUOUS),
        ("51 – 51.5 Hz", 5400.0),
        ("51.5 – 52 Hz", 3600.0),
    ]


@pytest.mark.parametrize("hz,seconds,verdict", [
    (47.2, 20.0, RIDES_THROUGH),
    (47.2, 20.5, NOT_REQUIRED),
    (48.0, 5400.0, RIDES_THROUGH),
    (52.0, 3600.0, RIDES_THROUGH),
    (52.0, 3601.0, NOT_REQUIRED),
    (46.5, 1.0, NOT_REQUIRED),
    (52.0, 1.0, RIDES_THROUGH),
    (53.0, 1.0, NOT_REQUIRED),
    (49.5, 10.0, ERROR),
])
def test_frequency_deviations(hz, seconds, verdict):
    total = 1.0 + seconds + 5.0
    r = grade_frequency(deviation(hz, seconds), flat(1.0, total),
                        flat(100.0, total), 100.0, code=EIRGRID_220)
    assert r.verdict == verdict


def test_no_obligation_to_keep_consuming_through_a_frequency_deviation():
    nothing = Trace([0.0, 1.0, 100.0], [100.0, 0.0, 0.0])
    r = grade_frequency(deviation(48.0, 10.0), flat(1.0, 100.0), nothing, 100.0,
                        code=EIRGRID_110)
    assert r.verdict == RIDES_THROUGH
    assert [c.name for c in r.checks] == ["frequency envelope", "stays connected"]
    assert named(r, "frequency envelope").clause == (
        "CC.7.4.2.1, Table CC.7.4.2.1, DCC Units")
    assert named(r, "stays connected").clause == "CC.7.4.2.1, DCC Units"


def test_ercot_still_checks_keeping_on_consuming():
    nothing = Trace([0.0, 1.0, 20.0], [100.0, 0.0, 0.0])
    hz = Trace([0.0, 1.0, 11.0, 20.0], [60.0, 58.0, 60.0, 60.0])
    r = grade_frequency(hz, flat(1.0, 20.0), nothing, 100.0, code=ERCOT)
    assert r.verdict == TRIPS
    assert named(r, "keeps consuming").clause == "2.6.4(5)"


# ------------------------------------------------------------------- the codes

def test_the_three_codes_are_listed():
    assert CODES["eirgrid-110"] is EIRGRID_110
    assert CODES["eirgrid-220"] is EIRGRID_220
    assert CODES["eirgrid-400"] is EIRGRID_400


def test_the_obligations_the_codes_carry():
    for code in IRELAND:
        assert [(p.seconds, p.fraction) for p in code.recovery] == [(0.5, 0.90)]
        assert code.recovery_voltage_pu == 0.90
        assert code.frequency is E.FREQUENCY
        assert code.current_limit_pu is None
        assert code.current_blocking_allowed is False
        assert code.keep_consuming_above_pu is None
        assert code.transfer is None
        assert code.frequency_keep_consuming is False
        assert code.min_sags is None
        assert code.overshoot_limits == ()


def test_what_the_codes_leave_out_and_why():
    for code in IRELAND:
        left_out = dict(code.out_of_scope)
        assert set(left_out) == {"CC.7.4.3.1", "CC.7.4.3.2", "CC.7.4.2.3",
                                 "CRU2026145"}
        assert "1 Hz per second" in left_out["CC.7.4.3.1"]
        assert "ramp up rate" in left_out["CC.7.4.3.2"]


def test_the_open_questions_name_the_gaps():
    questions = " ".join(EIRGRID_110.open_questions)
    assert "0.89 pu held for 2 seconds" in questions
    assert "\"should\"" in questions and "Table 16" in questions
    assert "share an end" in questions
    assert "A1 and A3" in questions
    assert len(EIRGRID_110.open_questions) == 4


def test_the_sources_name_the_documents():
    assert "Version 18" in E.SOURCE and "27 October 2026" in E.SOURCE
    assert "CRU2026145" in E.SOURCE and "22 September 2026" in E.SOURCE
    assert "CRU2026145" in E.DECISION_SOURCE
    assert "1 April 2026" in E.RECOMMENDATION_SOURCE
    assert "March 2026" in E.GUIDE_SOURCE
    for kv, code in zip((110, 220, 400), IRELAND, strict=True):
        assert code.source.endswith(f"{kv} kV system")


def test_the_constants():
    assert E.GRID_CODE_VERSION == 18
    assert E.GRID_CODE_ISSUED == date(2026, 10, 27)
    assert E.MPID345_DECISION == "CRU2026145"
    assert E.MPID345_DECISION_PUBLISHED == date(2026, 9, 22)
    assert E.MPID345_EFFECTIVE == E.MPID345_DECISION_PUBLISHED + timedelta(
        weeks=E.MPID345_WEEKS_TO_EFFECT)
    assert (E.RECOVERY_FRACTION, E.RECOVERY_SECONDS, E.RECOVERY_VOLTAGE_PU) == (
        0.90, 0.5, 0.90)
    assert (E.ROCOF_HZ_PER_SECOND, E.ROCOF_WINDOW_SECONDS) == (1.0, 0.5)


# ------------------------------------------------------- the command line

def test_codes_lists_the_irish_codes(capsys):
    assert main(["codes"]) == 0
    out = capsys.readouterr().out
    for key in ("eirgrid-110", "eirgrid-220", "eirgrid-400"):
        assert key in out
    assert "recovery: 90% in 0.5 s" in out


def test_check_runs_against_each_irish_code(tmp_path):
    for key in ("eirgrid-110", "eirgrid-220", "eirgrid-400"):
        out = tmp_path / f"{key}.json"
        assert main(["check", "examples/facility-example.json", "--code", key,
                     "--out", str(out)]) == 0
        report = json.loads(out.read_text())
        assert [(c["depth_pu"], c["duration_s"]) for c in report["cells"]] == [
            (0.5, 0.45), (0.0, 0.15)]
        assert "Version 18" in report["source"]


def test_the_sweep_has_no_error_cells(tmp_path):
    out = tmp_path / "sweep.json"
    assert main(["sweep", "--code", "eirgrid-110", "--out", str(out)]) == 0
    table = json.loads(out.read_text())
    verdicts = {c["verdict"] for row in table["rows"].values()
                for c in row["cells"]}
    assert verdicts <= {RIDES_THROUGH, TRIPS}


# ---------------------------------------------------------- the worked example

@pytest.fixture(scope="module")
def example():
    spec = importlib.util.spec_from_file_location("eirgrid_example", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_example_grades_the_guide_faults(example):
    rows = example.table()
    for row in rows.values():
        assert [test for test, _, _ in row] == ["A1", "A2", "A3", "A4", "A5"]
        assert row[4][1] == NOT_REQUIRED
    assert [v for _, v, _ in rows["ups-battery"][:4]] == [RIDES_THROUGH] * 4
    assert rows["no-ups"][0][1:] == (TRIPS, "power recovery")
    assert rows["no-ups-relay"][0][1:] == (TRIPS, "stays connected")


def test_the_example_script_runs():
    r = subprocess.run([sys.executable, str(EXAMPLE)], cwd=ROOT,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "not the study the guide asks for" in r.stdout
    assert EIRGRID_110.name in r.stdout


# ----------------------------------------------------------- the check script

def test_the_check_script_passes():
    r = subprocess.run([sys.executable, str(SCRIPT)], cwd=ROOT,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ALL EIRGRID ROWS, RANGES, CURVE CORNERS AND CONSTANTS MATCH" in r.stdout
    assert "MISMATCH" not in r.stdout
    assert "FAIL" not in r.stdout


@pytest.fixture
def check(monkeypatch):
    monkeypatch.chdir(ROOT)
    spec = importlib.util.spec_from_file_location("check_eirgrid", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_check_script_reads_six_rows_three_ranges_and_four_labels(check):
    lines = check.source_lines()
    assert [row[0] for row in check.printed_rows(lines)] == [
        r[0] for r in E.FREQUENCY_ROWS]
    assert check.figure_labels(lines) == E.FRT_LABELS
    assert {doc for doc, _, _, _ in lines} == {"gc18", "cru", "rec", "guide"}


def test_the_check_script_catches_a_wrong_row(check, monkeypatch):
    lines = check.source_lines()
    assert check.check_table(lines)
    bands = list(E.FREQUENCY.bands)
    bands[1] = replace(bands[1], minimum_time=90 * 60.0)
    monkeypatch.setattr(check.E, "FREQUENCY", replace(E.FREQUENCY,
                                                       bands=tuple(bands)))
    assert not check.check_table(lines)


def test_the_check_script_catches_a_moved_edge(check, monkeypatch):
    lines = check.source_lines()
    bands = list(E.FREQUENCY.bands)
    bands[5] = replace(bands[5], low=47.6)
    bands[6] = replace(bands[6], high=47.6)
    monkeypatch.setattr(check.E, "FREQUENCY", replace(E.FREQUENCY,
                                                       bands=tuple(bands)))
    assert not check.check_table(lines)


def test_the_check_script_catches_a_wrong_range(check, monkeypatch):
    lines = check.source_lines()
    assert check.check_ranges(lines)
    monkeypatch.setattr(check.E, "CONTINUOUS_RANGE_PU",
                        {**E.CONTINUOUS_RANGE_PU, 220: (0.90, 1.118)})
    assert not check.check_ranges(lines)


@pytest.mark.parametrize("points", [
    ((0.00, 0.00), (0.15, 0.50), (0.50, 0.90)),
    ((0.00, 0.00), (0.15, 0.45), (0.45, 0.90)),
    ((0.00, 0.00), (0.14, 0.50), (0.45, 0.90)),
    ((0.00, 0.00), (0.15, 0.50)),
])
def test_the_check_script_catches_a_wrong_corner(check, monkeypatch, points):
    lines = check.source_lines()
    assert check.check_curve(lines)
    monkeypatch.setattr(check.E, "FRT_POINTS", points)
    assert not check.check_curve(lines)


def test_the_check_script_catches_a_curve_with_a_ramp(check, monkeypatch):
    lines = check.source_lines()
    monkeypatch.setattr(check.E, "FRT_110", replace(E.FRT_110, ramped_from=0.15))
    assert not check.check_curve(lines)


def test_the_check_script_catches_a_wrong_constant(check, monkeypatch):
    lines = check.source_lines()
    assert check.check_constants(lines)
    claims = list(check.CLAIMS)
    claims[3] = (1.0, *claims[3][1:])
    monkeypatch.setattr(check, "CLAIMS", claims)
    assert not check.check_constants(lines)


def test_the_check_script_catches_a_quote_that_is_not_in_the_source(
        check, monkeypatch):
    lines = check.source_lines()
    claims = list(check.CLAIMS)
    claims[5] = (*claims[5][:2], "up to and including 2Hz per second",
                 *claims[5][3:])
    monkeypatch.setattr(check, "CLAIMS", claims)
    assert not check.check_constants(lines)


def test_the_check_script_catches_a_wrong_effective_date(check, monkeypatch):
    lines = check.source_lines()
    monkeypatch.setattr(check.E, "MPID345_EFFECTIVE", date(2026, 10, 20))
    assert not check.check_constants(lines)


def test_the_check_script_catches_a_wrong_guide_fault(check, monkeypatch):
    lines = check.source_lines()
    faults = list(E.GUIDE_THREE_PHASE_FAULTS)
    faults[4] = ("A5", 0.90, 2.000)
    monkeypatch.setattr(check.E, "GUIDE_THREE_PHASE_FAULTS", tuple(faults))
    assert not check.check_constants(lines)


def test_the_check_script_catches_a_code_built_wrongly(check, monkeypatch):
    assert check.check_codes()
    monkeypatch.setattr(check, "EIRGRID_220",
                        replace(EIRGRID_220, recovery_voltage_pu=0.85))
    assert not check.check_codes()


def test_the_extract_is_shipped_and_names_its_sources():
    text = (ROOT / "validate" / "src_eirgrid.txt").read_text(encoding="utf-8")
    for sha in (
        "68d7ac395bd174ca28b10c2869b72bfe34ae7fefd1ad7edc52612167d2042b50",
        "0d7ab0d97cdd03f30e7842bfe9f6c94da5298dc9df2e0bb01343669a00310f45",
        "0331556c4e3de761d5ded0608db12498b39e0573afb88809f7620df249f8a9a7",
        "13b7332c8c18a381f3440cb84d66f3dbff11d57722f0f96bee8b471206f4c089",
    ):
        assert f"sha256 {sha}" in text
    assert "GridCodeVersion18.pdf" in text
    assert "https://www.eirgrid.ie/grid/grid-codes-and-compliance/grid-code" in text


def test_extract_lines_are_looked_up_on_their_stated_page(check):
    lines = [("gc18", "P", 2, "second page words"), ("gc18", "F", 2, "0.15, 0%"),
             ("gc18", "P", 3, "not there"), ("gc18", "P", 9, "past the end"),
             ("cru", "P", 1, "another document")]
    pages = ["first page", "the second page words are here", "third"]
    assert check.missing_from(lines, pages, "gc18") == [(3, "not there"),
                                                        (9, "past the end")]
