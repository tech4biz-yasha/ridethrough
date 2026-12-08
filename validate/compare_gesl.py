"""Run ridethrough's reader on point-on-wave records from the Grid Event
Signature Library and compare it with the same device's PMU values.

GESL data is not kept in this repository, so this script needs your own
download and is not run in CI. docs/GESL.md says which records were used
and what this script printed for them.

    python validate/compare_gesl.py DIR
    python validate/compare_gesl.py DIR --json results.json

DIR holds one folder per record, as a GESL download unzips:
sigId-NNNN/sigId-NNNN-PoW.csv, sigId-NNNN-PMU.csv and
sigId-NNNN-Metadata.csv. Records without a point-on-wave file are skipped.
The column names are those of GESL Provider 12: a time column `Time`, and
for each side (PV and BESS) point-on-wave columns such as `PVVA` and `PVIA`
and PMU columns such as `PV.va_m`, `PV.va_a`, `PV.ia_m`, `PV.ia_a` and
`PV.f`.

For each record the script:

1. reads the point-on-wave file with `recording.read_csv` and works out,
   for each side, one-cycle RMS voltage on each phase, frequency over
   FREQUENCY_CYCLES cycles from the positive sequence, and Real Power;
2. finds the time offset, in steps of OFFSET_STEP, at which the changes in
   the PV side's RMS voltages from one PMU frame to the next best match the
   PMU's, since both files start their time at 0 and neither states the
   offset between them;
3. sorts each PMU frame into steady (every phase above 0.5 and our RMS
   within STEADY_BAND over 1.5 cycles either side) or changing, and marks
   the frames before the disturbance starts;
4. reports, for each side, the largest voltage difference on steady and on
   changing frames, the frequency difference before the disturbance, and
   the Real Power difference before the disturbance where the PMU's Real
   Power is at least ACTIVE_POWER.

The PMU and the point-on-wave come from the same device, so this compares
ridethrough's arithmetic with the device's on the same samples, not with a
second instrument.
"""

from __future__ import annotations

import argparse
import cmath
import csv
import json
import math
import statistics
import sys
import warnings
from pathlib import Path

from ridethrough import recording as rec

SIDES = ("PV", "BESS")
PHASES = "abc"
NOMINAL_HZ = 60.0
FREQUENCY_CYCLES = 3
OFFSET_STEP = 0.0005          # seconds
OFFSET_RANGE = (0.0, 0.080)   # seconds, PMU stamp to ridethrough stamp
STEADY_BAND = 0.01            # per unit
STEADY_SPAN_CYCLES = 1.5
START_MOVE = 0.02             # per unit, from the first value, starts the disturbance
START_MARGIN = 0.02           # seconds kept clear before the start
ACTIVE_POWER = 0.5            # in the files' own units


def records(folder: Path) -> list[tuple[int, Path, Path, Path | None]]:
    found = []
    for pow_file in sorted(folder.glob("sigId-*/sigId-*-PoW.csv")):
        sid = int(pow_file.name.split("-")[1])
        pmu_file = pow_file.with_name(f"sigId-{sid}-PMU.csv")
        meta = pow_file.with_name(f"sigId-{sid}-Metadata.csv")
        if pmu_file.exists():
            found.append((sid, pow_file, pmu_file, meta if meta.exists() else None))
    return found


def description(meta: Path | None) -> str:
    if meta is None:
        return ""
    with meta.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.reader(handle, skipinitialspace=True))
    if len(rows) < 2:
        return ""
    head = [h.strip() for h in rows[0]]
    return rows[1][head.index("Description")].strip() if "Description" in head else ""


def pmu_frames(path: Path) -> list[dict]:
    """The PMU rows that have a time, as the CSV readers treat them."""
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return [r for r in csv.DictReader(handle) if (r.get("Time") or "").strip()]


def measure(path: Path, side: str, hz: float) -> dict:
    channels = {f"V{p}": f"{side}V{p}" for p in "ABC"}
    channels |= {f"I{p}": f"{side}I{p}" for p in "ABC"}
    units = {name: ("V" if name[0] == "V" else "A") for name in channels}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        record = rec.read_csv(path, time="Time", channels=channels,
                              nominal_frequency=hz, units=units)
    a, b, c = (rec.phasors(record, f"V{p}") for p in "ABC")
    return {
        "volts": [rec.rms(x) for x in (a, b, c)],
        "hertz": rec.frequency(rec.positive_sequence(a, b, c), cycles=FREQUENCY_CYCLES),
        # real_power gives megawatts from volts and amps; the files are in
        # their own units, so this puts the result back in them.
        "power": rec.real_power(record, voltages=("VA", "VB", "VC"),
                                currents=("IA", "IB", "IC")),
        "rate": record.sample_rate or rec.average_rate(record.times),
        "samples": len(record.times),
        "length": record.duration,
    }


def _pmu_power(row: dict, side: str) -> float:
    def phasor(name):
        return cmath.rect(float(row[f"{side}.{name}_m"]),
                          math.radians(float(row[f"{side}.{name}_a"])))
    return sum((phasor(f"v{p}") * phasor(f"i{p}").conjugate()).real for p in PHASES)


def best_offset(volts, frames: list[dict], side: str = "PV") -> float:
    """The offset from PMU stamp to ridethrough stamp at which the changes in
    voltage from one PMU frame to the next best match ours, over the frames
    that every offset tried can use. Matching changes rather than values
    keeps a steady difference between the two from moving the offset."""
    first, last = volts[0].times[0], volts[0].times[-1]
    lo, hi = OFFSET_RANGE
    usable = [r for r in frames
              if float(r["Time"]) + lo >= first and float(r["Time"]) + hi <= last]
    if len(usable) < 2:
        raise ValueError("no PMU frame lies inside the point-on-wave record")
    stamps = [float(r["Time"]) for r in usable]
    theirs = [[float(r[f"{side}.v{p}_m"]) for r in usable] for p in PHASES]
    best = None
    for k in range(round((hi - lo) / OFFSET_STEP) + 1):
        offset = lo + k * OFFSET_STEP
        miss = 0.0
        for trace, given in zip(volts, theirs, strict=True):
            ours = [trace.at(t + offset) for t in stamps]
            miss += sum(abs((ours[j + 1] - ours[j]) - (given[j + 1] - given[j]))
                        for j in range(len(ours) - 1))
        if best is None or miss < best[0] - 1e-12:
            best = (miss, offset)
    return best[1]


def disturbance_start(volts) -> float:
    starts = []
    for trace in volts:
        first = trace.values[0]
        moved = [t for t, v in zip(trace.times, trace.values, strict=True)
                 if abs(v - first) > START_MOVE]
        starts.append(moved[0] if moved else math.inf)
    return min(starts)


def compare(sid: int, pow_file: Path, pmu_file: Path, meta: Path | None,
            hz: float = NOMINAL_HZ) -> dict:
    frames = pmu_frames(pmu_file)
    sides = {side: measure(pow_file, side, hz) for side in SIDES}
    offset = best_offset(sides["PV"]["volts"], frames)
    cycle = 1.0 / hz
    result = {"id": sid, "description": description(meta),
              "offset_ms": round(offset * 1000, 1),
              "samples": sides["PV"]["samples"],
              "length_s": round(sides["PV"]["length"], 4),
              "average_rate": round(sides["PV"]["rate"], 3)}
    for side, got in sides.items():
        volts, hertz, power = got["volts"], got["hertz"], got["power"]
        start = disturbance_start(volts)
        first, last = hertz.times[0], volts[0].times[-1]
        steady, changing, freq, watts = [], [], [], []
        for row in frames:
            t = float(row["Time"]) + offset
            if t < first or t > last:
                continue
            ours = [trace.at(t) for trace in volts]
            diff = [abs(o - float(row[f"{side}.v{p}_m"]))
                    for o, p in zip(ours, PHASES, strict=True)]
            span = [[trace.at(t + d * cycle / 8) for d in range(-12, 13)]
                    for trace in volts]
            if min(ours) > 0.5 and all(max(s) - min(s) < STEADY_BAND for s in span):
                steady += diff
            else:
                changing += diff
            if t <= start - START_MARGIN:
                freq.append(abs(hertz.at(t) - float(row[f"{side}.f"])))
                theirs = _pmu_power(row, side)
                if abs(theirs) >= ACTIVE_POWER:
                    watts.append(abs(power.at(t) * 1e6 - theirs) / abs(theirs))
        result[side] = {
            "steady_frames": len(steady) // 3,
            "steady_max": max(steady) if steady else None,
            "steady_values": steady,
            "changing_frames": len(changing) // 3,
            "changing_max": max(changing) if changing else None,
            "before_frames": len(freq),
            "frequency_max": max(freq) if freq else None,
            "frequency_values": freq,
            "power_frames": len(watts),
            "power_max": max(watts) if watts else None,
        }
    return result


def summary(results: list[dict]) -> dict:
    out = {}
    for side in SIDES:
        steady = [v for r in results for v in r[side]["steady_values"]]
        freq = [v for r in results for v in r[side]["frequency_values"]]
        out[side] = {
            "steady_frames": sum(r[side]["steady_frames"] for r in results),
            "steady_median": statistics.median(steady) if steady else None,
            "steady_max": max(steady) if steady else None,
            "before_frames": sum(r[side]["before_frames"] for r in results),
            "frequency_median": statistics.median(freq) if freq else None,
            "frequency_max": max(freq) if freq else None,
        }
    return out


def _f(value, digits=4):
    return "-" if value is None else f"{value:.{digits}f}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--hz", type=float, default=NOMINAL_HZ)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    found = records(args.folder)
    if not found:
        print(f"no records with point-on-wave and PMU files under {args.folder}")
        return 1
    results = [compare(*item, hz=args.hz) for item in found]
    print("record  offset   samples  avg rate   side  steady(max dV, frames)  "
          "changing(max dV)  before(max df Hz)  power(max share)  description")
    for r in results:
        for side in SIDES:
            s = r[side]
            print(f"{r['id']:6d}  {r['offset_ms']:5.1f} ms  {r['samples']:6d}  "
                  f"{r['average_rate']:8.3f}  {side:4s}  "
                  f"{_f(s['steady_max'])} ({s['steady_frames']:2d})            "
                  f"{_f(s['changing_max'], 3)}             "
                  f"{_f(s['frequency_max'], 3)}              "
                  f"{_f(s['power_max'], 4)} ({s['power_frames']})   "
                  f"{r['description']}")
    total = summary(results)
    for side in SIDES:
        t = total[side]
        print(f"all {side}: steady frames {t['steady_frames']}, |dV| median "
              f"{_f(t['steady_median'])} max {_f(t['steady_max'])} pu; before the "
              f"disturbance {t['before_frames']} frames, |df| median "
              f"{_f(t['frequency_median'])} max {_f(t['frequency_max'])} Hz")
    if args.json:
        out = {"records": results, "summary": total}
        args.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
