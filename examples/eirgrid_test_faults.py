"""EirGrid's three-phase test faults, run through the facility model.

    python examples/eirgrid_test_faults.py

EirGrid's Fault Ride Through (FRT) / Active Power Recovery (APR) Study
Assessment Guide for Demand Facilities, March 2026, lists the faults a
facility in Ireland is asked to study. Table 11 gives five three-phase ones,
A1 to A5, each a retained voltage held for a duration. This script runs
each through every archetype in this package and grades the result against
the EirGrid code for a 110 kV connection.

This is not the study the guide asks for. The guide sets the prefault
voltage at 0.9 pu in Table 11 and at 1.118 pu in Table 12, and asks for
unbalanced faults and an auto-reclosing case as well. The facility model
here starts from 1.0 pu and takes a balanced sag. The archetypes are
configurations, not sites, and nothing here is a measurement.

A5 holds 0.89 pu for 2 seconds. Figure CC.7.4.3.2 of the Grid Code asks
for 0.90 pu from 0.45 seconds on, so the Grid Code does not require that
fault to be ridden through, and this package grades it as not required.
That gap between the guide and the Grid Code is carried as an open
question on the code.
"""

import signal

from ridethrough import ARCHETYPES, EIRGRID_110, grade, rectangular_sag, simulate
from ridethrough.eirgrid import GUIDE_SOURCE, GUIDE_THREE_PHASE_FAULTS
from ridethrough.grade import NOT_REQUIRED, RIDES_THROUGH, TRIPS

RATED_W = 50e6
START_S = 0.5
SHORT = {RIDES_THROUGH: "pass", TRIPS: "TRIP", NOT_REQUIRED: "n/r"}


def run(make, depth, seconds):
    """One archetype against one fault, graded against the 110 kV code."""
    traces = simulate(
        make(RATED_W),
        rectangular_sag(depth, seconds, START_S),
        duration_s=max(5.0, seconds + 3.0),
    )
    return grade(
        traces.voltage,
        traces.connected,
        traces.active_power,
        traces.current,
        traces.pre_disturbance_power,
        traces.max_normal_current,
        code=EIRGRID_110,
    )


def table():
    """{archetype: [(test ID, verdict, trip driver), ...]}."""
    rows = {}
    for key, make in sorted(ARCHETYPES.items()):
        rows[key] = []
        for test, depth, seconds in GUIDE_THREE_PHASE_FAULTS:
            result = run(make, depth, seconds)
            rows[key].append((test, result.verdict, result.trip_driver))
    return rows


def main():
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    print(f"faults: {GUIDE_SOURCE}, Table 11")
    for test, depth, seconds in GUIDE_THREE_PHASE_FAULTS:
        print(f"  {test}  three-phase, {depth:.2f} pu for {seconds * 1000:.0f} ms")
    print(f"code:   {EIRGRID_110.name}")
    print()
    tests = [test for test, _, _ in GUIDE_THREE_PHASE_FAULTS]
    print(f"{'archetype':24s}  " + "  ".join(f"{t:>4s}" for t in tests))
    print("-" * (26 + 6 * len(tests) - 2))
    drivers = set()
    for key, row in table().items():
        print(f"{key:24s}  "
              + "  ".join(f"{SHORT[verdict]:>4s}" for _, verdict, _ in row))
        drivers.update(driver for _, _, driver in row if driver)
    print()
    print("Trip drivers seen: " + (", ".join(sorted(drivers)) or "none"))
    print()
    print("Modelled, not measured. The model starts from 1.0 pu, not from the")
    print("0.9 pu and 1.118 pu prefault voltages the guide sets, and takes a")
    print("balanced sag, so this is not the study the guide asks for.")


if __name__ == "__main__":
    main()
