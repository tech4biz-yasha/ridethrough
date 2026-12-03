"""The recorder file reader on a 50 Hz system, each case with a known answer.

`tests/test_recording.py` works at 60 Hz. The arithmetic takes the nominal
frequency from the record, so these repeat the main readings at 50 Hz, where
one cycle is 20 ms: 80 samples at 4000 samples a second.
"""

import math
from datetime import datetime

import pytest

from ridethrough import recording as rec

RATE = 4000.0
VOLTS = ("VA", "VB", "VC")
AMPS = ("IA", "IB", "IC")


def made(voltage=((0.0, 1.0),), megawatts=((0.0, 100.0),), rate=RATE,
         duration=1.0, **more):
    return rec.synthetic_recording(
        sample_rate=rate, duration=duration, nominal_frequency=50.0,
        nominal_kv=220.0, voltage_pu=list(voltage), megawatts=list(megawatts),
        start=datetime(2026, 5, 14, 11, 42, 7), name="MADE-UP", **more)


def at(trace, t):
    return trace.values[min(range(len(trace.times)),
                            key=lambda i: abs(trace.times[i] - t))]


def test_one_cycle_is_eighty_samples_at_4000_a_second():
    record = made()
    phasors = rec.phasors(record, "VA")
    assert phasors.times[0] == pytest.approx(79 / RATE)
    assert len(phasors.times) == len(record.times) - 79


def test_a_steady_voltage_reads_one_per_unit_on_both_bases():
    record = made()
    for basis in (rec.PHASE_TO_NEUTRAL, rec.PHASE_TO_PHASE):
        low, high = rec.voltage_per_unit(record, channels=VOLTS,
                                         nominal_kv=220.0, basis=basis)
        assert min(low.values) == pytest.approx(1.0, abs=1e-9)
        assert max(high.values) == pytest.approx(1.0, abs=1e-9)


def test_a_dip_reads_its_depth_one_cycle_after_it_starts():
    record = made(voltage=((0.0, 1.0), (0.3, 0.4), (0.55, 1.0)))
    low, high = rec.voltage_per_unit(record, channels=VOLTS, nominal_kv=220.0,
                                     basis=rec.PHASE_TO_NEUTRAL)
    assert at(low, 0.29) == pytest.approx(1.0, abs=1e-9)
    assert 0.4 < at(low, 0.31) < 1.0            # half a cycle in
    assert at(low, 0.32) == pytest.approx(0.4, abs=1e-9)
    assert at(low, 0.54) == pytest.approx(0.4, abs=1e-9)
    assert at(low, 0.57) == pytest.approx(1.0, abs=1e-9)
    assert at(high, 0.40) == pytest.approx(0.4, abs=1e-9)


def test_a_dip_on_one_phase_shows_on_the_lowest_phase_only():
    one = {"A": [(0.0, 1.0), (0.3, 0.3)], "B": [(0.0, 1.0)], "C": [(0.0, 1.0)]}
    record = rec.synthetic_recording(
        sample_rate=RATE, duration=1.0, nominal_frequency=50.0,
        nominal_kv=220.0, voltage_pu=one, name="MADE-UP")
    low, high = rec.voltage_per_unit(record, channels=VOLTS, nominal_kv=220.0,
                                     basis=rec.PHASE_TO_NEUTRAL)
    assert at(low, 0.5) == pytest.approx(0.3, abs=1e-9)
    assert at(high, 0.5) == pytest.approx(1.0, abs=1e-9)


def test_real_power_reads_what_the_plant_delivers():
    record = made(megawatts=((0.0, 100.0), (0.5, 60.0)))
    power = rec.real_power(record, voltages=VOLTS, currents=AMPS)
    assert at(power, 0.4) == pytest.approx(100.0, abs=1e-6)
    assert at(power, 0.6) == pytest.approx(60.0, abs=1e-6)
    backwards = rec.real_power(record, voltages=VOLTS, currents=AMPS, sign=-1.0)
    assert at(backwards, 0.4) == pytest.approx(-100.0, abs=1e-6)


@pytest.mark.parametrize("hertz", [50.0, 49.0, 50.8, 47.5, 52.0])
def test_frequency_reads_what_the_system_ran_at(hertz):
    record = made(duration=1.5, frequency_hz=[(0.0, hertz)])
    sets = [rec.phasors(record, name) for name in VOLTS]
    measured = rec.frequency(rec.positive_sequence(*sets), cycles=6)
    assert measured.values[-1] == pytest.approx(hertz, abs=0.002)


def test_a_step_in_frequency_is_seen_within_the_cycles_it_is_measured_over():
    record = made(duration=1.5, frequency_hz=[(0.0, 50.0), (0.5, 49.2)])
    sets = [rec.phasors(record, name) for name in VOLTS]
    measured = rec.frequency(rec.positive_sequence(*sets), cycles=6)
    assert at(measured, 0.45) == pytest.approx(50.0, abs=0.002)
    assert at(measured, 0.5 + 7 * 0.02) == pytest.approx(49.2, abs=0.01)


def test_a_comtrade_file_keeps_fifty_hertz(tmp_path):
    record = made(voltage=((0.0, 1.0), (0.3, 0.4), (0.55, 1.0)))
    rec.write_comtrade(record, tmp_path / "event.cfg")
    lines = (tmp_path / "event.cfg").read_text(encoding="utf-8").split("\n")
    assert "50" in lines
    back = rec.read_comtrade(tmp_path / "event.cfg")
    assert back.nominal_frequency == 50.0
    assert back.sample_rate == RATE
    low, _ = rec.voltage_per_unit(back, channels=VOLTS, nominal_kv=220.0,
                                  basis=rec.PHASE_TO_NEUTRAL)
    assert at(low, 0.4) == pytest.approx(0.4, abs=1e-3)
    assert at(low, 0.8) == pytest.approx(1.0, abs=1e-3)


@pytest.mark.parametrize("rate, per_cycle", [(3200.0, 64), (6400.0, 128),
                                             (1000.0, 20)])
def test_other_sample_rates_that_divide_into_fifty_hertz(rate, per_cycle):
    record = made(rate=rate)
    phasors = rec.phasors(record, "VA")
    assert phasors.times[0] == pytest.approx((per_cycle - 1) / rate)
    size = rec.rms(phasors)
    assert size.values[-1] == pytest.approx(220.0 / math.sqrt(3.0), abs=1e-6)


def test_a_record_too_coarse_for_fifty_hertz_is_refused():
    record = made(rate=350.0)
    with pytest.raises(ValueError, match="at least 8 samples per cycle"):
        rec.phasors(record, "VA")
