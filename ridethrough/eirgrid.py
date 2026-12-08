"""EirGrid's ride-through rules for demand facilities in Ireland, as data.

Every value here is transcribed from the EirGrid Grid Code, Version 18,
issue date 27 October 2026, clauses CC.7.4.2 and CC.7.4.3. Clauses
CC.7.4.3.1 and CC.7.4.3.2 came in by Grid Code Modification MPID 345, which
the Commission for Regulation of Utilities approved in decision paper
CRU2026145, published on 22 September 2026, to come into effect five weeks
from the date of that decision.

Two other EirGrid documents are used, and only where named: the MPID 345
Recommendation Paper, which EirGrid submitted to the CRU on 1 April 2026,
for what "remain connected" means, and the Fault Ride Through (FRT) /
Active Power Recovery (APR) Study Assessment Guide for Demand Facilities of
March 2026, for the test faults EirGrid asks a facility to study.

Who each clause binds. In Version 18, CC.7.4.2 sits inside a border marked
with the symbol that Table 1, Demarcation of Requirements, gives to DCC
Units. CC.7.4.3.1 and CC.7.4.3.2 sit outside it, and unmarked requirements
apply to all relevant Users. The CRU's decision paper says MPID 345 applies
to all current and future transmission-connected Demand Facilities. So the
frequency table and the continuous voltage ranges here are DCC Unit
requirements, and the fault ride-through curve and the recovery after it
bind every transmission-connected Demand Facility.

`validate/check_eirgrid.py` asserts the table, the curve and each constant
against an extract of those documents in `validate/src_eirgrid.txt`.
"""

from __future__ import annotations

from datetime import date

from .envelope import CONTINUOUS, NOT_REQUIRED, Band, Envelope, VoltageProfile

SOURCE = (
    "EirGrid Grid Code, Version 18, issue date 27 October 2026, clauses "
    "CC.7.4.2 and CC.7.4.3, as modified by MPID 345, approved by the CRU in "
    "decision paper CRU2026145 of 22 September 2026"
)
DECISION_SOURCE = (
    "Commission for Regulation of Utilities, Grid Code Modification MPID 345 "
    "and Compliance and Derogation Framework Decision Paper, CRU2026145, "
    "published 22 September 2026"
)
RECOMMENDATION_SOURCE = (
    "EirGrid, Grid Code Modification Recommendation Form, MPID 345 Fault "
    "Ride Through, Rate of Change of Frequency and Post Fault Active Power "
    "Recovery for Demand Facilities, submitted to the CRU on 1 April 2026"
)
GUIDE_SOURCE = (
    "EirGrid, Fault Ride Through (FRT) / Active Power Recovery (APR) Study "
    "Assessment Guide for Demand Facilities, March 2026"
)

GRID_CODE_VERSION = 18
GRID_CODE_ISSUED = date(2026, 10, 27)

MPID345_DECISION = "CRU2026145"
MPID345_DECISION_PUBLISHED = date(2026, 9, 22)
MPID345_WEEKS_TO_EFFECT = 5
MPID345_EFFECTIVE = date(2026, 10, 27)

# CC.7.4.2.2: the range of Transmission System Voltage at the Connection
# Point within which a facility shall operate for an unlimited time, by
# system voltage. The per unit figures are the ones printed. The kV figures
# are printed beside them, and validate/check_eirgrid.py checks the two
# agree to the three places the per unit figures are printed to.
CONTINUOUS_RANGE_PU = {
    110: (0.90, 1.118),
    220: (0.90, 1.114),
    400: (0.90, 1.05),
}
CONTINUOUS_RANGE_KV = {
    110: (99.0, 123.0),
    220: (198.0, 245.0),
    400: (360.0, 420.0),
}

# Figure CC.7.4.3.2, the voltage-against-time profile at the Connection
# Point. The drawing has no text behind it. Its four labels, read by eye,
# are the ones below: the floor is 0 pu from fault inception to 0.15 s,
# 0.50 pu from 0.15 s to 0.45 s, and 0.90 pu after that, with a vertical
# step at each corner and no ramp. The drawing ends at 2.000 s, still at
# 0.90 pu, which is the bottom of every continuous range above.
FRT_LABELS = ("0.15, 0%", "0.15, 50%", "0.45, 50%", "0.45, 90%")
FRT_POINTS = ((0.00, 0.00), (0.15, 0.50), (0.45, 0.90))


def frt_profile(kv: int) -> VoltageProfile:
    """Figure CC.7.4.3.2 for a facility on the `kv` system.

    The curve is the same at every voltage. The continuous range is not,
    and the grader uses it to tell where a disturbance begins and whether
    a run left the range at all.
    """
    low, high = CONTINUOUS_RANGE_PU[kv]
    return VoltageProfile(
        name=f"EirGrid Figure CC.7.4.3.2, {kv} kV system",
        source=SOURCE + ", Figure CC.7.4.3.2 and CC.7.4.2.2",
        unit="pu",
        points=FRT_POINTS,
        continuous_low=low,
        continuous_high=high,
    )


FRT_110 = frt_profile(110)
FRT_220 = frt_profile(220)
FRT_400 = frt_profile(400)

# Table CC.7.4.2.1, Minimum Time Periods for Demand Facilities, Closed
# Distribution Systems and Distribution Systems to Remain Operational
# without Disconnecting. Six rows, as printed:
#
#     47 - 47.5 Hz     20 seconds
#     47.5 - 48.5 Hz   90 minutes
#     48.5 - 49 Hz     90 minutes
#     49 - 51 Hz       Unlimited
#     51 - 51.5 Hz     90 minutes
#     51.5 - 52 Hz     60 minutes
#
# Neighbouring rows share an end. A shared end is given here to the row
# nearer 50 Hz, which is the longer time, and frequency below 47 Hz or above
# 52 Hz is outside the table. Both are readings, and both are carried as an
# open question on the codes.
FREQUENCY_ROWS = (
    ("47 – 47.5 Hz", 47.0, 47.5, 20.0),
    ("47.5 – 48.5 Hz", 47.5, 48.5, 90 * 60.0),
    ("48.5 – 49 Hz", 48.5, 49.0, 90 * 60.0),
    ("49 – 51 Hz", 49.0, 51.0, CONTINUOUS),
    ("51 – 51.5 Hz", 51.0, 51.5, 90 * 60.0),
    ("51.5 – 52 Hz", 51.5, 52.0, 60 * 60.0),
)

FREQUENCY = Envelope(
    name="EirGrid Table CC.7.4.2.1 frequency",
    source=SOURCE + ", CC.7.4.2.1, Table CC.7.4.2.1",
    quantity="system frequency",
    unit="Hz",
    continuous_low=49.0,
    continuous_high=51.0,
    bands=(
        Band(52.0, float("inf"), NOT_REQUIRED, inclusive_low=False,
             note="Outside Table CC.7.4.2.1"),
        Band(51.5, 52.0, 60 * 60.0, inclusive_low=False, inclusive_high=True),
        Band(51.0, 51.5, 90 * 60.0, inclusive_low=False, inclusive_high=True),
        Band(49.0, 51.0, CONTINUOUS, inclusive_high=True, note="Unlimited"),
        Band(48.5, 49.0, 90 * 60.0),
        Band(47.5, 48.5, 90 * 60.0),
        Band(47.0, 47.5, 20.0),
        Band(0.0, 47.0, NOT_REQUIRED, note="Outside Table CC.7.4.2.1"),
    ),
)

# CC.7.4.3.2: following clearance of the Fault Disturbance, return to at
# least this fraction of prefault Active Power Demand within this many
# seconds of the Transmission System Voltage recovering to this fraction of
# the nominal Voltage.
RECOVERY_FRACTION = 0.90
RECOVERY_SECONDS = 0.5
RECOVERY_VOLTAGE_PU = 0.90

# CC.7.4.3.1: remain connected during a rate of change of Transmission
# System Frequency up to and including this, as measured over a rolling
# window this long. Declared out of scope on the codes, with the reason.
ROCOF_HZ_PER_SECOND = 1.0
ROCOF_WINDOW_SECONDS = 0.5

# Study Assessment Guide, Table 11: the five three-phase test faults, as
# (test ID, retained voltage in the faulted phases in pu, duration in
# seconds). Table 11 sets the prefault voltage at 0.9 pu, and Table 12
# repeats the faults at 1.118 pu. This package's facility model starts
# from 1.0 pu, so running these faults through it is not the study the
# guide asks for.
GUIDE_THREE_PHASE_FAULTS = (
    ("A1", 0.00, 0.150),
    ("A2", 0.50, 0.150),
    ("A3", 0.50, 0.450),
    ("A4", 0.85, 0.450),
    ("A5", 0.89, 2.000),
)
GUIDE_PREFAULT_PU = (0.9, 1.118)
