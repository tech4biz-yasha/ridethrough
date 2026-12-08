"""The CEA's 2026 draft ride-through rules for inverter-interfaced bulk
consumers, as data.

Every value here is transcribed from the Draft Central Electricity Authority
(Technical Standards for Connectivity to the Grid) Regulations, 2026,
published for comment in the Gazette of India, Extraordinary, Part III,
Section 4, No. 485, dated 31 July 2026, Gazette ID CG-DL-E-04082026-275152.
Chapter IV, regulations 131 to 168, pages 82 to 87, carries the
requirements for bulk consumers.

These are draft regulations. They are not in force, and they may change
before the Authority makes them. When made, they supersede the Central
Electricity Authority (Technical Standards for Connectivity to the Grid)
Regulations, 2007 and their amendments, which `cea.py` carries for
generating stations.

Who the ride-through part binds. Regulation 133 applies the voltage
disturbance, frequency and voltage phase angle ride-through requirements to
inverter-interfaced bulk consumers of 50 MW or above at the point of
interconnection. A bulk consumer takes supply at 33 kV or above, and an
inverter-interfaced one "receives power through electronic based converters
for feeding the loads". The draft does not name any kind of site. Whether a
particular data centre is one is a reading, and the codes carry it as an
open question.

`validate/check_cea2026.py` asserts the curves and each constant against an
extract of the Gazette in `validate/src_cea_2026_draft.txt`.
"""

from __future__ import annotations

from datetime import date

from .envelope import CONTINUOUS, NOT_REQUIRED, Band, Envelope, VoltageProfile

SOURCE = (
    "Draft Central Electricity Authority (Technical Standards for "
    "Connectivity to the Grid) Regulations, 2026, Gazette of India, "
    "Extraordinary, Part III, Section 4, No. 485, 31 July 2026, "
    "CG-DL-E-04082026-275152, Chapter IV. A draft, not in force"
)

GAZETTE_ID = "CG-DL-E-04082026-275152"
GAZETTE_NUMBER = 485
NOTIFICATION = "12/X/STD(CONN)/GM/CEA"
DATED = date(2026, 7, 31)

# Definition (x), page 62: a consumer who avails supply at this voltage or
# above.
BULK_CONSUMER_MIN_KV = 33.0

# Regulation 133, page 82: the ride-through requirements apply to
# inverter-interfaced bulk consumers of this capacity or above at the PoI.
APPLIES_FROM_MW = 50.0

# Regulation 139, page 84: operate continuously in this voltage range at the
# PoI and be able to draw rated power.
CONTINUOUS_LOW_PU = 0.90
CONTINUOUS_HIGH_PU = 1.10

# Regulation 143 and Figure 13, page 84: remain connected for the under
# voltage depicted by the thick line. The figure is a drawing with its time
# axis not to scale. Its labels, read by eye, put the thick line at 0.15 pu
# from 0 ms to 300 ms, then straight to 0.85 pu at 3000 ms and on to 0.90 pu
# at 10000 ms, where it turns dashed. The line is stored as straight lines
# between those labelled corners, the same four corners `cea.py` stores for
# clause B2(3) of 2019.
LVRT_POINTS = ((0.0, 0.15), (0.3, 0.15), (3.0, 0.85), (10.0, 0.90))
LVRT_RAMPED_FROM = 0.3

# Regulation 150 and Figure 14, pages 85 and 86: remain connected for the
# over voltage depicted by the thick line. Read by eye: 1.3 pu from 0 ms to
# 200 ms, 1.2 pu from 200 ms to 2000 ms, then 1.1 pu, dashed, with a
# vertical step at each corner.
HVRT_POINTS = ((0.0, 1.30), (0.2, 1.20), (2.0, 1.10))

PROFILE = VoltageProfile(
    name="CEA 2026 draft, Figures 13 and 14",
    source=SOURCE + ", regulations 139, 143 and 150, Figures 13 and 14",
    unit="pu",
    points=LVRT_POINTS,
    continuous_low=CONTINUOUS_LOW_PU,
    continuous_high=CONTINUOUS_HIGH_PU,
    ramped_from=LVRT_RAMPED_FROM,
    ceiling=HVRT_POINTS,
)

# Provisos to regulations 144 and 151, pages 85 and 86: active power
# restored to at least this fraction of the pre-fault level within this
# many seconds of restoration of voltage, with the recovery time adjustable
# within this range.
RECOVERY_FRACTION = 0.90
RECOVERY_SECONDS = 1.0
RECOVERY_ADJUSTABLE = (1.0, 10.0)

# "Restoration of voltage" is not given a number. It is read as the voltage
# coming back into the continuous range of regulation 139, which is how
# regulations 146 and 153 speak of "the return of the voltage within the
# continuous operating range": at or above 0.90 pu after a dip, and at or
# below 1.10 pu after an over voltage.
RECOVERY_VOLTAGE_PU = CONTINUOUS_LOW_PU

# Regulation 159, page 87: operate from 47.5 Hz to 52 Hz, and draw rated
# power from 49.5 Hz to 50.5 Hz on a continuous basis. No time limit is
# given anywhere in the operating range, so the whole range is carried as
# unlimited, with both ends inside it.
FREQUENCY_OPERATING_HZ = (47.5, 52.0)
FREQUENCY_RATED_POWER_HZ = (49.5, 50.5)

FREQUENCY = Envelope(
    name="CEA 2026 draft, regulation 159 frequency",
    source=SOURCE + ", regulation 159",
    quantity="system frequency",
    unit="Hz",
    continuous_low=49.5,
    continuous_high=50.5,
    bands=(
        Band(52.0, float("inf"), NOT_REQUIRED, inclusive_low=False,
             note="Outside 47.5 to 52 Hz"),
        Band(50.5, 52.0, CONTINUOUS, inclusive_low=False, inclusive_high=True,
             note="Operate, no time limit given"),
        Band(49.5, 50.5, CONTINUOUS, inclusive_high=True,
             note="Draw rated power on a continuous basis"),
        Band(47.5, 49.5, CONTINUOUS, note="Operate, no time limit given"),
        Band(0.0, 47.5, NOT_REQUIRED, note="Outside 47.5 to 52 Hz"),
    ),
)

# Regulation 159, proviso: performance kept with a voltage variation of up
# to this fraction. Not graded.
FREQUENCY_VOLTAGE_VARIATION = 0.05

# Regulation 160: ride through a rate of change of frequency up to and
# including this, averaged over a window at least this long. Not graded.
ROCOF_HZ_PER_SECOND = 5.0
ROCOF_MIN_WINDOW_SECONDS = 0.1

# Regulation 162: ride through positive sequence phase angle changes up to
# and including this many electrical degrees. Not graded.
PHASE_ANGLE_DEGREES = 25.0

# Regulations 157 and 158, page 87: remain connected for a series of up to
# this many voltage disturbances below this voltage within this window, of
# which at least this many go below this voltage. A fault re-established
# after an auto-reclose counts as a separate disturbance.
MFRT_COUNT = 15
MFRT_BELOW_PU = 0.90
MFRT_WINDOW_SECONDS = 5 * 60.0
MFRT_DEEP_COUNT = 6
MFRT_DEEP_BELOW_PU = 0.50

# The test series `check` and `sweep` run against regulation 157. The draft
# prints no series, so this one is ours. Each dip is a corner of Figure 13,
# the most the curve allows at that depth: six at its deepest, 0.15 pu for
# 0.3 s, which go below 0.50 pu, and nine at its longest, 0.85 pu for 3 s,
# which do not. The first twelve alternate deep and shallow, starting deep,
# and the last three are shallow. Each dip is followed by nominal voltage
# for the recovery time in use, 1 s or the time it is set to, and this many
# seconds more, so that the recovery after every dip is graded. The model
# records every 1 ms, so a gap of exactly the recovery time can measure up
# to 1 ms short, and the recovery after that dip would then go ungraded.
SERIES_DEEP_DIP = (LVRT_POINTS[1][1], LVRT_POINTS[1][0])
SERIES_SHALLOW_DIP = (LVRT_POINTS[2][1], LVRT_POINTS[2][0])
SERIES_TEST = tuple(
    SERIES_DEEP_DIP if i < 2 * MFRT_DEEP_COUNT and i % 2 == 0
    else SERIES_SHALLOW_DIP
    for i in range(MFRT_COUNT)
)
SERIES_GAP_BEYOND_RECOVERY_SECONDS = 0.01

# Table 6 and regulations 142, 145, 146, 147, 148, 152, 153, 154 and 155,
# pages 84 to 86: the reactive current response. Not graded.
STEP_RESPONSE_MS = 30.0
SETTLING_MS = 100.0
SETTLING_BAND_PERCENT = (-2.5, 10.0)
OVERLOAD_PU = 1.1
K_FACTOR_TYPICAL = (0.0, 10.0)
