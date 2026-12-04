"""Reactive power in the CEA report: measured from a record, and shown
before, during and after each dip and during each over voltage. Nothing in
it is graded.

The first group builds records whose reactive power is known, because the
currents are made from it, and checks what `reactive_power` measures. The
second builds the measured quantities on a 5 ms grid, as
test_cea_event.py does, and checks the rows. At 50 Hz one cycle is 20 ms.
"""

import cmath
import json
import math
from datetime import date, datetime

import pytest

from ridethrough import cea_event as ce
from ridethrough import cea_report as cr
from ridethrough import event as ev
from ridethrough import recording as rec
from ridethrough.grade import Trace

STEP = 0.005
ROOT3 = math.sqrt(3.0)
TURN = {"A": 0.0, "B": -2.0 * math.pi / 3.0, "C": 2.0 * math.pi / 3.0}


def steps_at(steps, t):
    value = steps[0][1]
    for when, level in steps:
        if when <= t + 1e-12:
            value = level
    return value


def built(*, duration=2.0, voltage=((0.0, 1.0),), megawatts=((0.0, 100.0),),
          megavars=((0.0, 0.0),), hertz=50.0, kv=220.0, rate=4000.0,
          per_phase=None):
    """A three-phase record whose currents carry the stated Real and
    reactive power, split equally over the phases. `per_phase` maps A, B
    and C to their own voltage steps."""
    count = int(round(duration * rate)) + 1
    times = tuple(i / rate for i in range(count))
    levels = per_phase or {p: voltage for p in "ABC"}
    volts = {p: [] for p in "ABC"}
    amps = {p: [] for p in "ABC"}
    for t in times:
        theta = 2.0 * math.pi * hertz * t
        power = complex(steps_at(megawatts, t), steps_at(megavars, t)) * 1e6
        for p in "ABC":
            v = cmath.rect(steps_at(levels[p], t) * kv * 1e3 / ROOT3, TURN[p])
            i = (power / 3.0 / v).conjugate() if abs(v) > 0 else 0j
            turning = cmath.exp(1j * theta)
            volts[p].append(math.sqrt(2.0) * (v * turning).real / 1e3)
            amps[p].append(math.sqrt(2.0) * (i * turning).real / 1e3)
    channels = tuple(
        [rec.Channel(f"V{p}", tuple(volts[p]), "kV", p) for p in "ABC"]
        + [rec.Channel(f"I{p}", tuple(amps[p]), "kA", p) for p in "ABC"])
    return rec.Recording(name="built", times=times, channels=channels,
                         nominal_frequency=50.0, sample_rate=rate,
                         start=datetime(2026, 5, 14, 11, 42, 7))


def measure(recording, **more):
    return ce.reactive_power(recording, voltages=("VA", "VB", "VC"),
                             currents=("IA", "IB", "IC"), **more)


def mean(trace, a, b):
    values = [v for t, v in zip(trace.times, trace.values, strict=True)
              if a <= t <= b]
    return sum(values) / len(values)


# ------------------------------------------------ measured from a record

def test_reactive_power_delivered_is_positive():
    megavars, kiloamps = measure(built(megavars=((0.0, 30.0),)))
    assert mean(megavars, 0.1, 1.9) == pytest.approx(30.0, abs=1e-6)
    # 30 MVAr at 220 kV is 30e6 / (√3 · 220e3) A.
    assert mean(kiloamps, 0.1, 1.9) == pytest.approx(
        30e6 / (ROOT3 * 220e3) / 1e3, abs=1e-9)


def test_reactive_power_absorbed_is_negative():
    megavars, kiloamps = measure(built(megavars=((0.0, -12.5),)))
    assert mean(megavars, 0.1, 1.9) == pytest.approx(-12.5, abs=1e-6)
    assert mean(kiloamps, 0.1, 1.9) < 0


def test_real_power_alone_gives_no_reactive_power():
    megavars, _ = measure(built(megawatts=((0.0, 80.0),)))
    assert max(abs(v) for v in megavars.values) < 1e-6


def test_current_transformers_the_other_way_turn_the_sign():
    megavars, _ = measure(built(megavars=((0.0, 30.0),)), sign=-1.0)
    assert mean(megavars, 0.1, 1.9) == pytest.approx(-30.0, abs=1e-6)


def test_reactive_current_follows_the_voltage_down():
    # The same 30 MVAr at 0.4 pu takes two and a half times the current.
    record = built(voltage=((0.0, 1.0), (1.0, 0.4)), megavars=((0.0, 30.0),))
    _, kiloamps = measure(record)
    assert mean(kiloamps, 1.1, 1.9) == pytest.approx(
        2.5 * mean(kiloamps, 0.1, 0.9), rel=1e-9)


def test_the_step_settles_within_one_cycle():
    megavars, _ = measure(built(megavars=((0.0, 0.0), (1.0, 40.0))))
    after = [v for t, v in zip(megavars.times, megavars.values, strict=True)
             if 1.02 - 1e-9 <= t <= 1.9]
    assert min(after) == pytest.approx(40.0, abs=1e-6)


def test_unbalanced_voltages_give_the_positive_sequence():
    phases = {"A": ((0.0, 1.0),), "B": ((0.0, 0.6),), "C": ((0.0, 0.8),)}
    record = built(per_phase=phases, megawatts=((0.0, 60.0),),
                   megavars=((0.0, 24.0),))
    megavars, kiloamps = measure(record)
    # Worked out from the phasors the record was built from.
    a = cmath.exp(2j * math.pi / 3.0)
    base = 220e3 / ROOT3
    v = {p: cmath.rect(steps_at(phases[p], 0.0) * base, TURN[p]) for p in "ABC"}
    i = {p: (complex(60e6, 24e6) / 3.0 / v[p]).conjugate() for p in "ABC"}
    v1 = (v["A"] + a * v["B"] + a * a * v["C"]) / 3.0
    i1 = (i["A"] + a * i["B"] + a * a * i["C"]) / 3.0
    q1 = 3.0 * (v1 * i1.conjugate()).imag
    assert mean(megavars, 0.1, 1.9) == pytest.approx(q1 / 1e6, rel=1e-9)
    assert mean(kiloamps, 0.1, 1.9) == pytest.approx(
        q1 / 3.0 / abs(v1) / 1e3, rel=1e-9)


def test_away_from_nominal_it_is_measured_at_the_stated_frequency():
    record = built(hertz=49.5, megavars=((0.0, 30.0),))
    megavars, _ = measure(record, at_frequency=49.5)
    assert mean(megavars, 0.1, 1.9) == pytest.approx(30.0, abs=1e-6)


def test_it_needs_three_voltages_and_three_currents():
    with pytest.raises(ValueError, match="three voltage and the three"):
        ce.reactive_power(built(), voltages=("VA", "VB", "VC"),
                          currents=("IA", "IB"))


# ------------------------------------------------- shown in the report

def held(levels, end=4.0):
    times = [i * STEP for i in range(int(round(end / STEP)) + 1)]
    return Trace(times, [steps_at(levels, t) for t in times])


DIP = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0))


def quantities(*, voltage=DIP, high=None, megavars=((0.0, 0.0),), end=4.0,
               reactive=True):
    low = held(voltage, end)
    amps = held(((0.0, 1.0),), end)
    kwargs = dict(low=low, high=held(high, end) if high else low,
                  sequence=low, nominal_frequency=50.0,
                  frequency=held(((0.0, 50.0),), end), frequency_cycles=6,
                  power=held(((0.0, 100.0),), end), current_low=amps,
                  current_high=amps)
    if not reactive:
        return ev.Quantities(**kwargs)
    mvar = held(megavars, end)
    # 1 kA of reactive current for each 100 MVAr, enough to tell them apart.
    return ce.CeaQuantities(**kwargs, reactive=mvar,
                            reactive_current=Trace(mvar.times, [
                                v / 100.0 for v in mvar.values]))


def facts(**changes):
    settings = dict(name="made up", plant="inverter",
                    commissioned=date(2022, 3, 1), nominal_kv=220.0,
                    no_current_below=0.05, voltage_restored=0.90,
                    frequency_dead_band=0.03)
    settings.update(changes)
    return ce.CeaFacts(**settings)


def report(**record):
    return ce.grade_cea_event(quantities(**record), facts())


def test_a_dip_shows_before_during_and_after():
    shown = report(megavars=((0.0, 10.0), (1.0, 40.0), (1.2, 0.0))).reactive
    assert shown == (
        ("Before the dip at 1.000 s", "0.000 to 0.980 s",
         "+10.0 MVAr, +0.100 kA at 1.000 pu, delivering", ""),
        ("During the dip at 1.000 s", "1.020 to 1.180 s",
         "+40.0 MVAr, +0.400 kA at 0.500 pu, delivering",
         "+30.0 MVAr, +0.300 kA, voltage -0.500 pu"),
        ("After the dip at 1.000 s", "1.220 to 2.200 s",
         "+0.0 MVAr, +0.000 kA at 1.000 pu, about none",
         "-10.0 MVAr, -0.100 kA, voltage +0.000 pu"),
    )


def test_an_over_voltage_shows_absorbing_and_nothing_after():
    swell = ((0.0, 1.0), (1.0, 1.15), (1.5, 1.0))
    shown = report(voltage=((0.0, 1.0),), high=swell,
                   megavars=((0.0, 0.0), (1.0, -20.0), (1.5, 0.0))).reactive
    assert [row[0] for row in shown] == [
        "Before the over voltage at 1.000 s",
        "During the over voltage at 1.000 s"]
    assert shown[1][2] == "-20.0 MVAr, -0.200 kA at 1.000 pu, absorbing"
    assert shown[1][3].startswith("-20.0 MVAr, -0.200 kA")


def test_a_dip_under_three_cycles_is_too_short_to_show():
    short = ((0.0, 1.0), (1.0, 0.5), (1.05, 1.0))
    shown = report(voltage=short).reactive
    assert shown[1] == ("During the dip at 1.000 s", "1.000 to 1.050 s",
                        "too short to show: under three cycles", "")


def test_three_cycles_is_long_enough():
    exact = ((0.0, 1.0), (1.0, 0.5), (1.06, 1.0))
    assert report(voltage=exact).reactive[1][1] == "1.020 to 1.040 s"


def test_after_a_dip_stops_a_cycle_before_the_next():
    two = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (1.5, 0.5), (1.7, 1.0))
    shown = report(voltage=two).reactive
    assert shown[2][:2] == ("After the dip at 1.000 s", "1.220 to 1.480 s")
    # The second dip's before runs from a cycle after the first ends.
    assert shown[3][:2] == ("Before the dip at 1.500 s", "1.220 to 1.480 s")


def test_a_dip_with_no_steady_cycle_before_it_says_so():
    close = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (1.23, 0.5), (1.5, 1.0))
    shown = report(voltage=close).reactive
    second = [row for row in shown if row[0].endswith("dip at 1.230 s")]
    assert [row[0] for row in second] == ["During the dip at 1.230 s",
                                          "After the dip at 1.230 s"]
    assert second[0][3] == "no stretch of one cycle before it to compare with"


def test_after_a_dip_under_one_cycle_says_so():
    close = ((0.0, 1.0), (1.0, 0.5), (1.2, 1.0), (1.23, 0.5), (1.5, 1.0))
    shown = report(voltage=close).reactive
    assert shown[2] == ("After the dip at 1.000 s", "",
                        "under one cycle before the next dip or over voltage "
                        "or the end of the record", "")


def test_a_record_that_ends_in_the_dip_has_no_after():
    shown = report(voltage=((0.0, 1.0), (1.0, 0.5)), end=2.0).reactive
    assert shown[-1] == ("After the dip at 1.000 s", "",
                         "the record ends during the dip", "")


def test_after_a_dip_stops_at_the_end_of_the_record():
    shown = report(end=1.8).reactive
    assert shown[2][1] == "1.220 to 1.800 s"


def test_a_value_that_prints_as_zero_has_no_sign():
    shown = report(megavars=((0.0, 0.04), (1.0, -0.04))).reactive
    assert shown[0][2].startswith("+0.0 MVAr")
    assert shown[1][2].startswith("+0.0 MVAr")
    assert shown[1][2].endswith("about none")


def test_no_dip_and_no_over_voltage_shows_nothing():
    got = report(voltage=((0.0, 1.0),))
    assert got.reactive == ()
    assert got.reactive_note.startswith("Not shown: the record has no dip")


def test_without_currents_it_says_why():
    got = ce.grade_cea_event(quantities(reactive=False), facts())
    assert got.reactive == ()
    assert got.reactive_note == ("Not shown: the record has no current "
                                 "channels, so it gives no reactive power.")


def test_the_note_gives_the_sign_and_says_nothing_is_graded():
    note = report().reactive_note
    assert "Positive means the plant delivers reactive power" in note
    assert "none of this is graded" in note
    assert "No K factor is shown" in note


def test_reactive_power_changes_no_finding():
    quiet = report(megavars=((0.0, 0.0),))
    loud = report(megavars=((0.0, 50.0), (1.0, -50.0), (1.2, 50.0)))
    assert quiet.findings == loud.findings
    assert cr.outcome_line(quiet) == cr.outcome_line(loud)


def test_a_plant_not_graded_shows_no_reactive_power():
    got = ce.grade_cea_event(quantities(),
                             facts(commissioned=date(2019, 8, 8)))
    assert not got.graded
    assert got.reactive == () and got.reactive_note == ""
    assert cr.REACTIVE not in cr.as_text(got)
    assert cr.REACTIVE not in cr.as_markdown(got)
    assert cr.REACTIVE not in cr.as_html(got)


def test_all_three_reports_carry_the_section():
    got = report(megavars=((0.0, 10.0), (1.0, 40.0), (1.2, 0.0)))
    text = cr.as_text(got)
    assert cr.REACTIVE in text
    assert ("  During the dip at 1.000 s, 1.020 to 1.180 s: +40.0 MVAr, "
            "+0.400 kA") in text
    assert ("Change from before: +30.0 MVAr, +0.300 kA, voltage -0.500 "
            "pu.") in " ".join(text.split())
    markdown = cr.as_markdown(got)
    assert f"## {cr.REACTIVE}" in markdown
    assert "| What | When | Measured | Change from before |" in markdown
    page = cr.as_html(got)
    assert f"<h2>{cr.REACTIVE}</h2>" in page
    assert "<td>During the dip at 1.000 s</td>" in page


# ---------------------------------------------- through an event file

def written(tmp_path, **record):
    rec.write_comtrade(built(**record), tmp_path / "e.cfg")
    description = {
        "standard": "cea-2019", "name": "made up", "plant": "inverter",
        "commissioned": "2022-03-01", "nominal_kv": 220.0,
        "basis": "phase-to-neutral", "record": {"comtrade": "e.cfg"},
        "voltages": ["VA", "VB", "VC"], "currents": ["IA", "IB", "IC"],
        "frequency_cycles": 6, "no_current_below_percent": 5,
        "voltage_restored_pu": 0.9, "frequency_dead_band_hz": 0.03}
    path = tmp_path / "e.json"
    path.write_text(json.dumps(description))
    return path, description


def test_an_event_file_with_currents_shows_reactive_power(tmp_path):
    path, _ = written(tmp_path, duration=2.5,
                      voltage=((0.0, 1.0), (0.5, 0.6), (0.8, 1.0)),
                      megavars=((0.0, 5.0), (0.5, 35.0), (0.8, 5.0)))
    quantities, stated = ce.load_cea_event(path)
    assert isinstance(quantities, ce.CeaQuantities)
    shown = ce.grade_cea_event(quantities, stated).reactive
    assert shown[0][2].startswith("+5.0 MVAr")
    assert shown[1][2].startswith("+35.0 MVAr")
    assert shown[1][2].endswith("at 0.600 pu, delivering")
    assert shown[2][2].startswith("+5.0 MVAr")


def test_an_event_file_without_currents_says_why(tmp_path):
    path, description = written(tmp_path)
    del description["currents"]
    path.write_text(json.dumps(description))
    quantities, stated = ce.load_cea_event(path)
    assert quantities.reactive is None
    assert ce.grade_cea_event(quantities, stated).reactive_note.startswith(
        "Not shown: the record has no current channels")


def test_an_event_file_with_the_current_turned_turns_the_sign(tmp_path):
    path, description = written(tmp_path, duration=2.5,
                                voltage=((0.0, 1.0), (0.5, 0.6), (0.8, 1.0)),
                                megavars=((0.0, 5.0), (0.5, 35.0), (0.8, 5.0)))
    description["current_sign"] = -1
    path.write_text(json.dumps(description))
    shown = ce.grade_cea_event(*ce.load_cea_event(path)).reactive
    assert shown[1][2].startswith("-35.0 MVAr")
