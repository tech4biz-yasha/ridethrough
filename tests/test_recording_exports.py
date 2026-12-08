"""Files shaped the way some recorders and data libraries export them.

Two shapes, each made up here: a CSV that ends with rows carrying no time,
and a record whose time steps are uneven because the recorder takes a set
number of samples in each measured cycle, so its steps follow the grid
frequency.
"""

import math
import warnings
from dataclasses import replace
from datetime import datetime

import pytest

from ridethrough import event as ev
from ridethrough import recording as rec

ROOT2 = math.sqrt(2.0)
TURN = {"A": 0.0, "B": -2.0 * math.pi / 3.0, "C": 2.0 * math.pi / 3.0}


def write(folder, text, name="export.csv"):
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def quiet(call, *args, **kwargs):
    """Run a call and fail if it warns."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        return call(*args, **kwargs)


# ------------------------------------------------------- rows with no time

STREAMS = ("t,A.v,B.v\n"
           "0.000,1.0,2.0\n"
           "0.001,1.1,2.1\n"
           "0.002,1.2,2.2\n"
           ",,2.3\n"
           ",,2.4\n")


def test_rows_with_no_time_at_the_end_are_left_out_with_a_warning(tmp_path):
    path = write(tmp_path, STREAMS)
    with pytest.warns(UserWarning, match="left out 2 rows at the end with no time"):
        got = rec.read_csv(path, time="t", channels=["A.v"], nominal_frequency=60.0)
    assert got.times == pytest.approx((0.0, 0.001, 0.002))
    assert got.channel("A.v").values == pytest.approx((1.0, 1.1, 1.2))


def test_a_column_that_runs_on_past_the_time_column_is_cut_at_the_last_time(
        tmp_path):
    path = write(tmp_path, STREAMS)
    with pytest.warns(UserWarning, match="left out 2 rows"):
        trace = rec.read_trace_csv(path, time="t", value="B.v")
    assert trace.times == pytest.approx([0.0, 0.001, 0.002])
    assert trace.values == pytest.approx([2.0, 2.1, 2.2])


def test_the_warning_points_at_the_caller(tmp_path):
    path = write(tmp_path, STREAMS)
    for read in (lambda: rec.read_trace_csv(path, time="t", value="A.v"),
                 lambda: rec.read_csv(path, time="t", channels=["A.v"],
                                      nominal_frequency=60.0)):
        with pytest.warns(UserWarning, match="left out 2 rows") as caught:
            read()
        assert caught[0].filename == __file__


def test_one_row_left_out_is_counted_as_one(tmp_path):
    path = write(tmp_path, "t,v\n0,1\n1,2\n,3\n")
    with pytest.warns(UserWarning, match="left out 1 row at the end with no time"):
        trace = rec.read_trace_csv(path, time="t", value="v")
    assert trace.values == pytest.approx([1.0, 2.0])


def test_rows_with_only_empty_cells_at_the_end_are_left_out(tmp_path):
    path = write(tmp_path, "t,v\n0,1\n1,2\n,\n , \n")
    with pytest.warns(UserWarning, match="left out 2 rows"):
        trace = rec.read_trace_csv(path, time="t", value="v")
    assert trace.values == pytest.approx([1.0, 2.0])


def test_a_row_with_no_time_before_the_end_stops_the_read(tmp_path):
    path = write(tmp_path, "t,v\n0,1\n,2\n2,3\n")
    with pytest.raises(ValueError, match=r"line 3 has no value in column 't'"):
        rec.read_trace_csv(path, time="t", value="v")
    with pytest.raises(ValueError, match=r"line 3 has no value in column 't'"):
        rec.read_csv(path, time="t", channels=["v"], nominal_frequency=60.0)


def test_a_timed_row_with_no_value_stops_the_read_and_names_the_column(tmp_path):
    path = write(tmp_path, "t,a,b\n0,1,5\n1,,6\n2,3,7\n")
    with pytest.raises(ValueError, match=r"line 3 has no value in column 'a'"):
        rec.read_csv(path, time="t", channels={"VA": "a"}, nominal_frequency=60.0)
    with pytest.raises(ValueError, match=r"line 3 has no value in column 'a'"):
        rec.read_trace_csv(path, time="t", value="a")


def test_a_short_row_counts_as_having_no_value(tmp_path):
    path = write(tmp_path, "t,a,b\n0,1,5\n1,2\n2,3,7\n")
    with pytest.raises(ValueError, match=r"line 3 has no value in column 'b'"):
        rec.read_trace_csv(path, time="t", value="b")
    assert quiet(rec.read_trace_csv, path, time="t", value="a").values == [1, 2, 3]


def test_line_numbers_count_the_lines_of_the_file(tmp_path):
    path = write(tmp_path, "t,v\n0,1\n\n1,\n2,3\n")
    with pytest.raises(ValueError, match=r"line 4 has no value in column 'v'"):
        rec.read_trace_csv(path, time="t", value="v")


def test_columns_not_asked_for_may_be_empty(tmp_path):
    path = write(tmp_path, "t,a,b\n0,1,\n1,2,\n2,3,\n")
    trace = quiet(rec.read_trace_csv, path, time="t", value="a")
    assert trace.values == [1.0, 2.0, 3.0]


def test_too_few_timed_rows_is_still_too_few(tmp_path):
    path = write(tmp_path, "t,v\n0,1\n,2\n,3\n")
    with pytest.warns(UserWarning, match="left out 2 rows"), \
            pytest.raises(ValueError, match="fewer than two rows"):
        rec.read_trace_csv(path, time="t", value="v")


def test_a_missing_time_column_is_named_before_rows_are_looked_at(tmp_path):
    path = write(tmp_path, "t,v\n0,1\n1,2\n,3\n")
    with pytest.raises(KeyError, match="no column 'time'"):
        quiet(rec.read_trace_csv, path, time="time", value="v")


def test_a_clean_file_reads_without_a_warning(tmp_path):
    path = write(tmp_path, "t,v\n0,1\n0.001,2\n0.002,3\n")
    got = quiet(rec.read_csv, path, time="t", channels=["v"], nominal_frequency=60.0)
    assert got.sample_rate == pytest.approx(1000.0)


# --------------------------------------------------------- uneven time steps

def tracking(frequency_steps, *, cycles, per_cycle=16, nominal=60.0,
             volts=100.0, amps=None, jitter=None):
    """Three phases sampled `per_cycle` times in each cycle of the frequency
    the grid is at, which is held at each (start time, hertz) step in turn.
    `jitter` moves sample k by jitter(k) seconds. Currents, when asked for,
    are in phase with their voltages."""
    times, angles = [], []
    t, theta = 0.0, 0.0
    for _ in range(cycles * per_cycle + 1):
        hertz = [f for start, f in frequency_steps if t >= start - 1e-12][-1]
        times.append(t)
        angles.append(theta)
        step = 1.0 / (per_cycle * hertz)
        t += step
        theta += 2.0 * math.pi * hertz * step
    if jitter:
        moved = [x + jitter(k) for k, x in enumerate(times)]
        angles = [a + 2.0 * math.pi * nominal * (m - x)
                  for a, m, x in zip(angles, moved, times, strict=True)]
        times = moved
    channels = [rec.Channel(f"V{p}", tuple(ROOT2 * volts * math.cos(a + TURN[p])
                                           for a in angles), "kV", p)
                for p in "ABC"]
    if amps is not None:
        channels += [rec.Channel(f"I{p}", tuple(ROOT2 * amps * math.cos(a + TURN[p])
                                                for a in angles), "kA", p)
                     for p in "ABC"]
    return rec.Recording(name="tracking", times=tuple(t - times[0] for t in times),
                         channels=tuple(channels), nominal_frequency=nominal,
                         sample_rate=None, start=datetime(2026, 3, 9, 14, 5, 6))


def steps_of(times):
    step = (times[-1] - times[0]) / (len(times) - 1)
    return [abs(b - a - step) / step for a, b in zip(times, times[1:], strict=False)]


def test_even_steps_give_the_same_rate_both_ways():
    record = rec.synthetic_recording(sample_rate=3840.0, duration=0.1,
                                     nominal_frequency=60.0, nominal_kv=230.0,
                                     voltage_pu=[(0.0, 1.0)])
    assert rec.average_rate(record.times) == pytest.approx(record.sample_rate)


def test_the_average_rate_holds_steps_within_the_limit_and_no_further():
    base = [k / 960.0 for k in range(97)]
    inside, outside = list(base), list(base)
    inside[40] += 0.049 / 960.0
    outside[40] += 0.051 / 960.0
    assert max(steps_of(inside)) == pytest.approx(0.049, rel=1e-6)
    assert rec.average_rate(inside) == pytest.approx(960.0)
    assert rec.average_rate(outside) is None
    assert rec.UNEVEN_STEP_LIMIT == 0.05


@pytest.mark.parametrize("times", [
    [k / 960.0 for k in range(97) if k != 40],            # a missing sample
    [0.0, 0.001, 0.0005, 0.002],                          # a step back
    [0.0, 0.0, 0.0],                                      # no time passes
    [0.0],                                                # one sample
    [k / 960.0 for k in range(49)] + [48 / 960.0 + k / 480.0 for k in range(1, 49)],
])
def test_gaps_steps_back_and_changes_of_rate_have_no_average_rate(times):
    assert rec.average_rate(times) is None


def test_an_uneven_record_keeps_no_sample_rate_and_is_still_measured():
    record = tracking([(0.0, 60.0), (0.1, 61.5)], cycles=12)
    assert rec._uniform_rate(record.times) is None
    assert max(steps_of(record.times)) < rec.UNEVEN_STEP_LIMIT
    found = rec.phasors(record, "VA")
    assert found.samples_per_cycle == 16
    assert record.sample_rate is None


def test_each_sample_is_fitted_at_its_own_time():
    # A 60 Hz wave sampled with steps up to about 3% off the average reads its
    # RMS exactly, as it would with even steps.
    record = tracking([(0.0, 60.0)], cycles=10,
                      jitter=lambda k: 0.02 / 960.0 * math.sin(1.7 * k) if k else 0.0)
    assert 0.02 < max(steps_of(record.times)) < 0.05
    for name in ("VA", "VB", "VC"):
        size = rec.rms(rec.phasors(record, name))
        assert size.minimum() == pytest.approx(100.0, rel=1e-9)
        assert size.maximum() == pytest.approx(100.0, rel=1e-9)


def test_a_recorder_that_follows_frequency_reads_it_and_its_power():
    record = tracking([(0.0, 60.0), (0.2, 61.5)], cycles=40, amps=0.5)
    a, b, c = (rec.phasors(record, name) for name in ("VA", "VB", "VC"))
    hertz = rec.frequency(rec.positive_sequence(a, b, c), cycles=6)
    assert hertz.at(0.15) == pytest.approx(60.0, abs=1e-6)
    assert hertz.at(0.60) == pytest.approx(61.5, abs=1e-6)
    # Each phase, fitted at 60 Hz over one 61.5 Hz cycle, swings as on any
    # record away from nominal; the positive sequence does not.
    late = [v for t, v in zip(rec.rms(a).times, rec.rms(a).values, strict=True)
            if t > 0.4]
    assert min(late) == pytest.approx(98.754, abs=1e-3)
    assert max(late) == pytest.approx(101.251, abs=1e-3)
    turning = rec.rms(rec.positive_sequence(a, b, c))
    assert turning.at(0.6) == pytest.approx(100.001, abs=1e-3)
    power = rec.real_power(record, voltages=("VA", "VB", "VC"),
                           currents=("IA", "IB", "IC"))
    assert power.minimum() == pytest.approx(150.0, rel=1e-9)
    assert power.maximum() == pytest.approx(150.0, rel=1e-9)


def test_steps_beyond_the_limit_are_still_refused():
    record = tracking([(0.0, 60.0)], cycles=6)
    holed = replace(record, times=record.times[:40] + record.times[41:],
                    channels=tuple(replace(ch, values=ch.values[:40] + ch.values[41:])
                                   for ch in record.channels))
    with pytest.raises(ValueError, match="one sample rate, or with every time step "
                                         "within 5% of the average step"):
        rec.phasors(holed, "VA")


def test_writing_still_refuses_an_uneven_record(tmp_path):
    record = tracking([(0.0, 60.0), (0.1, 61.5)], cycles=12)
    with pytest.raises(ValueError, match="one sample rate"):
        rec.write_comtrade(record, tmp_path / "out.cfg")


def csv_of(record, path):
    names = [ch.name for ch in record.channels]
    lines = ["Time," + ",".join(names)]
    for k, t in enumerate(record.times):
        cells = [repr(t)] + [repr(ch.values[k]) for ch in record.channels]
        lines.append(",".join(cells))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_reading_an_uneven_csv_warns_once_and_gives_the_spread(tmp_path):
    record = tracking([(0.0, 60.0), (0.1, 61.5)], cycles=12)
    path = csv_of(record, tmp_path / "tracking.csv")
    worst = max(steps_of(record.times))
    with pytest.warns(UserWarning) as caught:
        got = rec.read_csv(path, time="Time", channels=["VA"], nominal_frequency=60.0)
    said = [str(w.message) for w in caught]
    assert len(said) == 1
    assert f"up to {worst:.1%} from the average of" in said[0]
    assert "measurements count a cycle at that average" in said[0]
    assert got.sample_rate is None
    assert caught[0].filename == __file__


def test_a_spread_over_a_tenth_of_a_percent_is_given(tmp_path):
    record = tracking([(0.0, 60.0)], cycles=6,
                      jitter=lambda k: 0.004 / 960.0 * math.sin(1.7 * k) if k else 0.0)
    worst = max(steps_of(record.times))
    assert 0.001 < worst < 0.01
    path = csv_of(record, tmp_path / "jitter.csv")
    with pytest.warns(UserWarning, match=f"uneven, up to {worst:.1%} from"):
        rec.read_csv(path, time="Time", channels=["VA"], nominal_frequency=60.0)


def test_a_spread_under_a_tenth_of_a_percent_is_said_so(tmp_path):
    record = tracking([(0.0, 60.0)], cycles=6,
                      jitter=lambda k: 0.0004 / 960.0 * math.sin(1.7 * k) if k else 0.0)
    assert 0.0 < max(steps_of(record.times)) < 0.001
    path = csv_of(record, tmp_path / "jitter.csv")
    with pytest.warns(UserWarning, match=r"uneven, less than 0\.1% from the average"):
        got = rec.read_csv(path, time="Time", channels=["VA"], nominal_frequency=60.0)
    assert rec.rms(rec.phasors(got, "VA")).minimum() == pytest.approx(100.0, rel=1e-9)


def test_an_uneven_comtrade_file_is_read_and_measured(tmp_path):
    record = tracking([(0.0, 60.0), (0.1, 61.5)], cycles=12)
    count = len(record.times)
    cfg = ("SUB_A,DFR_1,1999\n1,1A,0D\n"
           "1,VA,A,,kV,0.001,0,0,-999999,999999,1,1,P\n"
           f"60\n0\n0,{count}\n09/03/2026,14:05:06.000000\n"
           "09/03/2026,14:05:06.000000\nASCII\n1\n")
    va = record.channel("VA").values
    dat = "".join(f"{k + 1},{round(t * 1e6)},{round(v * 1000)}\n"
                  for k, (t, v) in enumerate(zip(record.times, va, strict=True)))
    (tmp_path / "e.cfg").write_text(cfg, encoding="utf-8")
    (tmp_path / "e.dat").write_text(dat, encoding="utf-8")
    with pytest.warns(UserWarning, match="time steps are uneven") as caught:
        got = rec.read_comtrade(tmp_path / "e.cfg")
    assert caught[0].filename == __file__
    assert got.sample_rate is None
    size = rec.rms(rec.phasors(got, "VA"))
    assert size.at(0.05) == pytest.approx(100.0, rel=1e-3)


def test_the_event_report_says_the_rate_is_an_average():
    record = tracking([(0.0, 60.0), (0.1, 61.5)], cycles=30, amps=0.5)
    found = ev.measure(record, voltages=("VA", "VB", "VC"),
                       nominal_kv=100.0 * math.sqrt(3.0), basis=rec.PHASE_TO_NEUTRAL,
                       frequency_cycles=6, currents=("IA", "IB", "IC"))
    length = dict(found.described)["Length"]
    rate = rec.average_rate(record.times)
    assert length == (f"{record.duration:.3f} s at an average of {rate:g} samples "
                      "a second, with uneven steps")


def test_an_even_record_is_described_as_before():
    record = rec.synthetic_recording(sample_rate=3840.0, duration=0.5,
                                     nominal_frequency=60.0, nominal_kv=230.0,
                                     voltage_pu=[(0.0, 1.0)], megawatts=[(0.0, 100.0)])
    found = ev.measure(record, voltages=("VA", "VB", "VC"), nominal_kv=230.0,
                       basis=rec.PHASE_TO_NEUTRAL, frequency_cycles=6,
                       currents=("IA", "IB", "IC"))
    assert dict(found.described)["Length"] == "0.500 s at 3840 samples a second"
