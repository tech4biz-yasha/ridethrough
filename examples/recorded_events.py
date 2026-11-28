"""Two made-up recorded events at a generator, graded against PRC-029-2.

Nothing here is a measurement of any real plant. The script builds two
events, writes each one as a COMTRADE file with a JSON description beside
it, the way a real recorder file would arrive, and grades both.

    python examples/recorded_events.py            # print both reports
    python examples/recorded_events.py some/dir   # and leave the files there

With the files kept, the command line gives the same reports:

    ridethrough event some/dir/rides_through.json
    ridethrough event some/dir/stops_in_the_sag.json --html report.html

Both events are a 230 kV solar plant delivering 100 MW when all three
phases fall to 0.45 per unit for 0.20 seconds. PRC-029-2 Table 2 asks a
plant to ride through 1.20 seconds at that depth. In the first event Real
Power falls with the voltage and comes straight back. In the second the
plant stops exchanging current 80 milliseconds into the sag and stays off.
"""

from __future__ import annotations

import json
import signal
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from ridethrough import recording as rec
from ridethrough.event import grade_event, load_event
from ridethrough.event_report import as_text, tally

SAG = [(0.0, 1.0), (0.30, 0.45), (0.50, 1.0)]
EVENTS = {
    "rides_through": {
        "name": "Made-up solar plant, 230 kV: rides through",
        "megawatts": [(0.0, 100.0), (0.30, 45.0), (0.50, 100.0)],
    },
    "stops_in_the_sag": {
        "name": "Made-up solar plant, 230 kV: stops in the sag",
        "megawatts": [(0.0, 100.0), (0.30, 45.0), (0.38, 0.0)],
    },
}


def describe(name: str, stem: str) -> dict:
    """The event description: what the record cannot know."""
    return {
        "name": name,
        "table": "other",
        "nominal_kv": 230.0,
        "basis": "phase-to-neutral",
        "record": {"comtrade": f"{stem}.cfg"},
        "voltages": ["VA", "VB", "VC"],
        "currents": ["IA", "IB", "IC"],
        "frequency_cycles": 6,
        "rocof_period_seconds": 0.1,
        "angle_period_seconds": 0.05,
        "power_tolerance_percent": 5,
        "no_current_below_percent": 5,
        "frequency_dead_band_hz": 0.036,
    }


def build(folder: Path) -> list[Path]:
    """Write both events into `folder` and return their descriptions."""
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for stem, event in EVENTS.items():
        record = rec.synthetic_recording(
            sample_rate=3840.0, duration=2.5, nominal_frequency=60.0,
            nominal_kv=230.0, voltage_pu=SAG, megawatts=event["megawatts"],
            start=datetime(2026, 3, 9, 14, 5, 6), name="MADE-UP SOLAR")
        rec.write_comtrade(record, folder / f"{stem}.cfg")
        path = folder / f"{stem}.json"
        path.write_text(json.dumps(describe(event["name"], stem), indent=2) + "\n",
                        encoding="utf-8")
        written.append(path)
    return written


def main(argv: list[str]) -> int:
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(argv[0]) if argv else Path(scratch)
        for path in build(folder):
            report = grade_event(*load_event(path))
            print(as_text(report))
        if argv:
            print(f"The files are in {folder}/")
    print(f"Last report: {tally(report)}.")
    return 0


if __name__ == "__main__":
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    raise SystemExit(main(sys.argv[1:]))
