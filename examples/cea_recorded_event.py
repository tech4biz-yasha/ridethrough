"""A made-up recorded event at a solar plant in India, graded against the
CEA connectivity regulations.

Nothing here is a measurement of any real plant. The script builds one
event, writes it as a COMTRADE file with a JSON description beside it, the
way a real recorder file would arrive, and grades it.

    python examples/cea_recorded_event.py            # print the report
    python examples/cea_recorded_event.py some/dir   # and leave the files there

With the files kept, the command line gives the same report:

    ridethrough event some/dir/restores_late.json --html report.html

The event is a 220 kV solar plant, commissioned in 2022 and delivering
100 MW, when all three phases fall to 0.40 per unit for 0.25 seconds. The
curve in clause B2(3) asks a plant to stay connected at that depth for that
long, and this one does. Its Real Power then comes back to 90% of the
pre-fault level 1.6 seconds after the voltage is restored, where the
proviso to B2(3) gives 1 second. The record runs for 11 seconds, long
enough to take in the 10 seconds the curve covers from the start of the
dip. The plant holds its reactive power at zero throughout, so the
reactive power section of the report reads about none.
"""

from __future__ import annotations

import json
import signal
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from ridethrough import recording as rec
from ridethrough.cea_event import STANDARD, grade_cea_event, load_cea_event
from ridethrough.cea_report import as_text, outcome_line

STEM = "restores_late"
NAME = "Made-up solar plant, 220 kV: stays connected, restores late"
DIP = [(0.0, 1.0), (0.30, 0.40), (0.55, 1.0)]
MEGAWATTS = [(0.0, 100.0), (0.30, 40.0), (0.55, 60.0), (2.15, 100.0)]


def describe() -> dict:
    """The event description: what the record cannot know."""
    return {
        "standard": STANDARD,
        "name": NAME,
        "plant": "inverter",
        "commissioned": "2022-03-01",
        "nominal_kv": 220.0,
        "basis": "phase-to-neutral",
        "record": {"comtrade": f"{STEM}.cfg"},
        "voltages": ["VA", "VB", "VC"],
        "currents": ["IA", "IB", "IC"],
        "frequency_cycles": 6,
        "no_current_below_percent": 5,
        "voltage_restored_pu": 0.90,
        "frequency_dead_band_hz": 0.03,
    }


def build(folder: Path) -> Path:
    """Write the event into `folder` and return its description."""
    folder.mkdir(parents=True, exist_ok=True)
    record = rec.synthetic_recording(
        sample_rate=4000.0, duration=11.0, nominal_frequency=50.0,
        nominal_kv=220.0, voltage_pu=DIP, megawatts=MEGAWATTS,
        start=datetime(2026, 5, 14, 11, 42, 7), name="MADE-UP SOLAR")
    rec.write_comtrade(record, folder / f"{STEM}.cfg")
    path = folder / f"{STEM}.json"
    path.write_text(json.dumps(describe(), indent=2) + "\n", encoding="utf-8")
    return path


def main(argv: list[str]) -> int:
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(argv[0]) if argv else Path(scratch)
        report = grade_cea_event(*load_cea_event(build(folder)))
        print(as_text(report))
        if argv:
            print(f"The files are in {folder}/")
    print(f"Outcome: {outcome_line(report)}.")
    return 0


if __name__ == "__main__":
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    raise SystemExit(main(sys.argv[1:]))
