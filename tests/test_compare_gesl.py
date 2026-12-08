"""validate/compare_gesl.py on made-up records laid out as GESL Provider 12
lays out its downloads.

GESL data is not kept in this repository, so these files are invented: a
point-on-wave record with a dip, and a PMU file whose values are taken from
ridethrough itself at a known time offset. The script should find that
offset and report the differences it was given, and no others.
"""

import csv
import importlib.util
import json
import math
from pathlib import Path

import pytest

from ridethrough import recording as rec

SCRIPT = Path(__file__).resolve().parents[1] / "validate" / "compare_gesl.py"
ROOT2 = math.sqrt(2.0)
TURN = {"A": 0.0, "B": -2.0 * math.pi / 3.0, "C": 2.0 * math.pi / 3.0}
POW_HEAD = ["Time"] + [f"{s}{q}" for s in ("PV", "BESS") for q in (
    "freq", "freq_inst", "IA", "IB", "IC", "IN", "VA", "VB", "VC")]


@pytest.fixture(scope="module")
def gesl():
    spec = importlib.util.spec_from_file_location("compare_gesl", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def volts_at(t, phase, depth=0.6, until=0.55):
    """Phase A dips to `depth` from 0.40 s to `until`; the rest stay at 1."""
    size = depth if (phase == "A" and 0.40 <= t < until) else 1.0
    return ROOT2 * size * math.cos(2 * math.pi * 60.0 * t + TURN[phase])


def write_pow(path, *, amps, depth=0.6, until=0.55):
    rows = []
    for k in range(960):
        t = k / 960.0
        cells = {"Time": repr(t)}
        for side in ("PV", "BESS"):
            cells |= {f"{side}freq": "60", f"{side}freq_inst": "60", f"{side}IN": "0"}
            for p in "ABC":
                cells[f"{side}V{p}"] = repr(volts_at(t, p, depth, until))
                cells[f"{side}I{p}"] = repr(ROOT2 * amps[side] * math.cos(
                    2 * math.pi * 60.0 * t + TURN[p]))
        rows.append(cells)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=POW_HEAD)
        writer.writeheader()
        writer.writerows(rows)


def write_pmu(path, pow_path, *, offset, nudge=0.0, late_hertz=0.0, untimed=3):
    """PMU frames at 30 a second, each holding ridethrough's own values at
    the frame's time plus `offset`, with `nudge` added to phase a's voltage
    magnitude and `late_hertz` added to frequency from 0.45 s on. Ends with
    rows that have no time, as GESL files do."""
    head, rows = ["Time"], []
    measured = {}
    for side in ("PV", "BESS"):
        channels = {f"{q}{p}": f"{side}{q}{p}" for q in "VI" for p in "ABC"}
        record = rec.read_csv(pow_path, time="Time", channels=channels,
                              nominal_frequency=60.0)
        phasors = {name: rec.phasors(record, name) for name in channels}
        positive = rec.positive_sequence(*(phasors[f"V{p}"] for p in "ABC"))
        measured[side] = (phasors, rec.frequency(positive, cycles=3))
        head += [f"{side}.f"] + [f"{side}.{q.lower()}{p.lower()}_{m}"
                                 for q in "VI" for p in "ABC" for m in "ma"]
    for k in range(30):
        t = k / 30.0
        row = {"Time": f"{t:.3f}"}
        for side, (phasors, hertz) in measured.items():
            late = late_hertz if t >= 0.45 else 0.0
            inside = t + offset >= hertz.times[0]
            row[f"{side}.f"] = repr((hertz.at(t + offset) if inside else 60.0) + late)
            for name, found in phasors.items():
                key = f"{side}.{name[0].lower()}{name[1].lower()}"
                if t + offset < found.times[0]:
                    size, turn = 1.0, 0.0
                else:
                    size = rec.rms(found).at(t + offset)
                    turn = rec.angle_degrees(found).at(t + offset)
                extra = nudge if key == f"{side}.va" else 0.0
                row[f"{key}_m"] = repr(size + extra)
                row[f"{key}_a"] = repr(turn)
        rows.append(row)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=head)
        writer.writeheader()
        writer.writerows(rows)
        for _ in range(untimed):
            handle.write("," * (len(head) - 1) + "\n")


def make(folder, sid, *, offset, nudge=0.0, late_hertz=0.0, amps=None,
         depth=0.6, until=0.55, description="Made up dip"):
    place = folder / f"sigId-{sid}"
    place.mkdir(parents=True)
    pow_path = place / f"sigId-{sid}-PoW.csv"
    write_pow(pow_path, amps=amps or {"PV": 0.8, "BESS": 0.1}, depth=depth, until=until)
    write_pmu(place / f"sigId-{sid}-PMU.csv", pow_path, offset=offset, nudge=nudge,
              late_hertz=late_hertz)
    (place / f"sigId-{sid}-Metadata.csv").write_text(
        "ID, Data Source, Description, Sensor\n"
        f'{sid}, Provider X,"{description}", PMU; PoW\n', encoding="utf-8")
    return place


@pytest.fixture(scope="module")
def made(tmp_path_factory, gesl):
    folder = tmp_path_factory.mktemp("gesl")
    make(folder, 1, offset=0.031)
    make(folder, 2, offset=0.045, nudge=0.01, late_hertz=0.5)
    make(folder, 4, offset=0.045)
    make(folder, 5, offset=0.031, depth=0.3, until=0.80)
    pmu_only = folder / "sigId-3"
    pmu_only.mkdir()
    (pmu_only / "sigId-3-PMU.csv").write_text("Time,PV.va_m\n0,1\n", encoding="utf-8")
    pow_only = folder / "sigId-6"
    pow_only.mkdir()
    write_pow(pow_only / "sigId-6-PoW.csv", amps={"PV": 0.8, "BESS": 0.1})
    return folder, {r[0]: gesl.compare(*r) for r in gesl.records(folder)}


def test_records_without_both_files_are_skipped(gesl, made):
    folder, results = made
    assert [r[0] for r in gesl.records(folder)] == [1, 2, 4, 5]
    assert sorted(results) == [1, 2, 4, 5]


def test_the_planted_offset_is_found_to_within_a_millisecond(made):
    # The PMU times are written to the millisecond, as GESL writes them, so
    # neighbouring offsets can match equally well.
    _, results = made
    assert abs(results[1]["offset_ms"] - 31.0) <= 1.0
    assert abs(results[2]["offset_ms"] - 45.0) <= 1.0


def test_a_steady_difference_does_not_move_the_offset(made):
    # Records 2 and 4 are the same but for 0.01 added to every phase a
    # voltage magnitude in record 2's PMU file.
    _, results = made
    assert results[2]["offset_ms"] == results[4]["offset_ms"]


def test_with_nothing_planted_nothing_differs(made):
    _, results = made
    for side in ("PV", "BESS"):
        got = results[1][side]
        assert got["steady_frames"] > 10
        assert got["changing_frames"] > 0
        assert got["steady_max"] < 1e-9
        assert got["changing_max"] < 1e-9
        assert got["frequency_max"] < 1e-9
        assert got["before_frames"] > 5


def test_frames_are_counted_as_worked_out_by_hand(made):
    # 28 frames lie inside the record at 31 ms; the 4 whose time plus the
    # offset falls within 1.5 cycles of a dip edge are changing; the 9 up to
    # 20 ms before the dip, at 0.40 s, come before the disturbance.
    _, results = made
    for side in ("PV", "BESS"):
        got = results[1][side]
        assert (got["steady_frames"], got["changing_frames"]) == (24, 4)
        assert got["before_frames"] == 9
    assert results[1]["PV"]["power_frames"] == 9


def test_flat_frames_below_half_are_changing(made):
    # Record 5 holds phase A at 0.3 from 0.40 s to 0.80 s. Every frame whose
    # time plus the offset lies from 1.5 cycles before the first edge to 1.5
    # cycles after the second settles, 14 of them, is changing.
    _, results = made
    got = results[5]["PV"]
    assert (got["steady_frames"], got["changing_frames"]) == (14, 14)


def test_frequency_after_the_disturbance_starts_is_left_out(made):
    # Record 2's PMU frequency is 0.5 Hz off from 0.45 s on.
    _, results = made
    assert results[2]["PV"]["frequency_max"] < 1e-9


def test_a_planted_difference_is_reported_as_it_was_planted(made):
    _, results = made
    assert results[2]["PV"]["steady_max"] == pytest.approx(0.01, abs=1e-9)
    assert results[2]["BESS"]["steady_max"] == pytest.approx(0.01, abs=1e-9)


def test_power_is_compared_only_where_it_is_active(made, gesl):
    _, results = made
    pv, bess = results[1]["PV"], results[1]["BESS"]
    assert 3 * 0.8 >= gesl.ACTIVE_POWER > 3 * 0.1
    assert pv["power_frames"] == pv["before_frames"]
    assert pv["power_max"] < 1e-9
    assert bess["power_frames"] == 0
    assert bess["power_max"] is None


def test_the_description_and_record_shape_are_read(made):
    _, results = made
    assert results[1]["description"] == "Made up dip"
    assert results[1]["samples"] == 960
    assert results[1]["average_rate"] == pytest.approx(960.0)


def test_the_disturbance_starts_within_a_cycle_of_the_dip(gesl, made):
    folder, _ = made
    got = gesl.measure(folder / "sigId-1" / "sigId-1-PoW.csv", "PV", 60.0)
    start = gesl.disturbance_start(got["volts"])
    assert 0.40 <= start <= 0.40 + 1 / 60


def test_frames_before_the_disturbance_end_before_it(gesl, made):
    _, results = made
    last = (0.40 + 1 / 60 - gesl.START_MARGIN)
    assert results[1]["PV"]["before_frames"] <= math.floor((last - 0.0) * 30) + 1


def test_the_command_prints_and_writes_json(gesl, made, tmp_path, capsys):
    folder, _ = made
    out = tmp_path / "out.json"
    assert gesl.main([str(folder), "--json", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "Made up dip" in printed
    assert "all PV: steady frames" in printed
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert [r["id"] for r in saved["records"]] == [1, 2, 4, 5]
    assert saved["summary"]["PV"]["steady_max"] == pytest.approx(0.01, abs=1e-9)


def test_an_empty_folder_says_so(gesl, tmp_path, capsys):
    assert gesl.main([str(tmp_path)]) == 1
    assert "no records" in capsys.readouterr().out


def test_a_missing_description_is_empty(gesl, tmp_path):
    assert gesl.description(None) == ""
    meta = tmp_path / "m.csv"
    meta.write_text("ID, Data Source, Description\n7, P, \n", encoding="utf-8")
    assert gesl.description(meta) == ""
    meta.write_text("ID, Data Source\n7, P\n", encoding="utf-8")
    assert gesl.description(meta) == ""


def test_the_description_is_found_by_its_heading(gesl, tmp_path):
    meta = tmp_path / "m.csv"
    meta.write_text('Description, ID, Data Source\n"Fault, then trip", 7, P\n',
                    encoding="utf-8")
    assert gesl.description(meta) == "Fault, then trip"


def test_a_pmu_file_outside_the_record_is_refused(gesl, made):
    folder, _ = made
    got = gesl.measure(folder / "sigId-1" / "sigId-1-PoW.csv", "PV", 60.0)
    with pytest.raises(ValueError, match="no PMU frame"):
        gesl.best_offset(got["volts"], [{"Time": "5.0"}])
