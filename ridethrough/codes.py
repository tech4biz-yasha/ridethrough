"""Grid codes, as objects.

A code is an envelope plus the obligations that go with it.

Every ERCOT value here is transcribed from the published rule, not from a
presentation about it: ERCOT Nodal Operating Guide Section 2, file
02-080126.docx, effective 1 August 2026, Sections 2.6.4 and 2.15, plus the
definitions added to Nodal Protocols Section 2.1 by NPRR1308. Both were
approved by the PUCT on 9 July 2026 in Project No. 54445.

That provenance matters. Earlier versions of this file were built from an
ERCOT presentation given to SPWG in February 2026, which described a draft.
Nineteen further sets of stakeholder comments followed it and the rule
changed substantially before approval. A presentation about a rule is not
the rule.

The EirGrid codes for Ireland are transcribed from the EirGrid Grid Code,
Version 18, issue date 27 October 2026, clauses CC.7.4.2 and CC.7.4.3, as
modified by MPID 345. Their values are in `eirgrid.py`, each with its
clause.

The `cea-2026-draft` code is transcribed from the CEA's Draft Technical
Standards for Connectivity to the Grid Regulations, 2026, for
inverter-interfaced bulk consumers. It is a draft and not in force. Its
values are in `cea2026.py`, each with its regulation.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from . import cea2026, eirgrid
from .envelope import (
    ENERGINET_UV_FRT,
    ERCOT_COOLING_EXEMPT_BELOW_PU,
    ERCOT_CURRENT_LIMIT,
    ERCOT_FREQUENCY,
    ERCOT_FREQUENCY_POWER_BAND,
    ERCOT_FREQUENCY_TRANSFER_SECONDS,
    ERCOT_HIGH_VOLTAGE_TRIP_PU,
    ERCOT_HIGH_VOLTAGE_TRIP_SECONDS,
    ERCOT_MIN_SAGS,
    ERCOT_MIN_SAGS_WINDOW_SECONDS,
    ERCOT_OVERCURRENT_MAX_SECONDS,
    ERCOT_OVERVOLTAGE_SECONDS,
    ERCOT_TRANSFER_RECOVERY_SECONDS,
    ERCOT_TRANSFER_START_SECONDS,
    ERCOT_VOLTAGE,
    Envelope,
    VoltageProfile,
)

AnyEnvelope = Envelope | VoltageProfile

ERCOT_SOURCE = (
    "ERCOT Nodal Operating Guide Section 2, file 02-080126.docx, effective "
    "1 August 2026, Sections 2.6.4 and 2.15"
)
ENERGINET_SOURCE = (
    "Energinet, Technical Regulation 3.4.3, Requirements for "
    "Transmission-Connected Demand Facilities, Revision 1, effective "
    "1 November 2024, Sections 11 and 12"
)


@dataclass(frozen=True)
class RecoveryPoint:
    """By `seconds` after recovery, consume at least `fraction` of before."""

    seconds: float
    fraction: float


@dataclass(frozen=True)
class TransferPath:
    """An alternative recovery route for a facility that transfers load.

    ERCOT Section 2.15(3)(e). A facility that implements a load-transfer or
    control stabilization scheme begins returning within `start_seconds` of
    voltage recovering above the recovery voltage, and reaches the recovery
    fraction within `recovery_seconds`. Both are tighter than the general
    route, so this is a constraint before it is a permission.

    `applies_below_pu` is the voltage below which the clause bites. 2.15(3)(e)
    opens "For undervoltage deviations below 0.8 p.u.", so it has no bearing
    on the 0.80 to 0.90 band, which 2.15(3)(b) governs.

    `relieves_keep_consuming` records whether this code's text invokes the
    transfer path as relief from the obligation to keep drawing power. Only
    2.15(3)(c)(ii), the rule for facilities qualifying after 1 January 2028,
    does so. The pre-2028 rule at 2.15(3)(c)(i) never mentions it and carries
    its own "if capable" escape instead.

    `actions_per_device_per_event` is 2.15(3)(e)(i): one load-transfer or
    control action per disturbance event per individual device.
    """

    start_seconds: float
    recovery_seconds: float
    applies_below_pu: float
    relieves_keep_consuming: bool
    actions_per_device_per_event: int = 1


@dataclass(frozen=True)
class DipSeries:
    """How many dips in a row a code asks a facility to ride through.

    A dip is one stretch of voltage below `below_pu`. A code with a series
    asks the facility to ride through up to `count` dips inside any window
    of `window_seconds`, up to `deep_count` of them going below
    `deep_below_pu`. A dip that takes a window past either number is beyond
    what the code asks, so a run is graded up to the start of that dip.

    `test` is the series `check` and `sweep` run, as (depth in pu, duration
    in seconds) pairs in order. Each dip is followed by nominal voltage for
    the code's longest recovery time and `gap_beyond_recovery_seconds`
    more. The series must fit inside the limits, so that every dip in it is
    graded.

    The scalars a caller passes to `grade` alongside the traces, such as
    `cooling_tripped`, cover the whole run and are not cut with it. No code
    with a series uses them.
    """

    count: int
    window_seconds: float
    below_pu: float
    deep_count: int
    deep_below_pu: float
    test: tuple[tuple[float, float], ...]
    gap_beyond_recovery_seconds: float

    def __post_init__(self) -> None:
        if self.count < 1:
            raise ValueError("a series must allow at least one dip")
        if not 0 <= self.deep_count <= self.count:
            raise ValueError("the deep count must be from 0 to the count")
        if self.window_seconds <= 0 or self.gap_beyond_recovery_seconds <= 0:
            raise ValueError("the window and the gap must be positive")
        if not 0 < self.deep_below_pu <= self.below_pu:
            raise ValueError("a deep dip must go below the dip level")
        if not self.test:
            raise ValueError("the test series needs at least one dip")
        if any(
            not 0 <= depth < self.below_pu or duration <= 0
            for depth, duration in self.test
        ):
            raise ValueError(
                "each test dip must go below the dip level for a positive time"
            )
        deep = sum(1 for depth, _ in self.test if depth < self.deep_below_pu)
        if len(self.test) > self.count or deep > self.deep_count:
            raise ValueError("the test series must fit inside the limits")


@dataclass(frozen=True)
class GridCode:
    name: str
    source: str
    voltage: AnyEnvelope
    recovery: tuple[RecoveryPoint, ...]
    recovery_voltage_pu: float
    frequency: Envelope | None = None

    # Current ceiling as a multiple of maximum normal current, and how long
    # the overcurrent may persist. ERCOT 2.15(3)(d).
    current_limit_pu: float | None = None
    overcurrent_max_seconds: float | None = None
    current_blocking_allowed: bool = False

    # Voltage at or above which the facility must keep drawing some power.
    keep_consuming_above_pu: float | None = None

    # The load-transfer route, where the code offers one.
    transfer: TransferPath | None = None

    # Cooling or mechanical load may trip below this voltage for any
    # duration, and tripped cooling is subtracted from pre-disturbance
    # consumption when judging recovery. ERCOT 2.15(3) and 2.15(3)(c).
    cooling_exempt_below_pu: float | None = None

    # Overvoltage above the continuous range for less than this many seconds
    # requires consumption at the pre-disturbance level. ERCOT 2.15(3)(a).
    overvoltage_hold_seconds: float | None = None

    # A facility may trip above this voltage if it persists this long.
    # ERCOT 2.15(3)(f), which expires on 1 January 2028.
    high_voltage_trip_pu: float | None = None
    high_voltage_trip_seconds: float | None = None

    # A facility forced to use a counting scheme must survive at least this
    # many sags within this window. ERCOT 2.15(7).
    min_sags: int | None = None
    min_sags_window_seconds: float | None = None
    forbids_sag_counting: bool = False

    # Tolerance on recovery, as a fraction of rated power.
    recovery_tolerance_of_rated: float = 0.0
    # Overshoot ceiling after recovery, as (seconds, fraction of rated).
    overshoot_limits: tuple[tuple[float, float], ...] = ()

    # 2.6.4(5): "should" consume within this fraction of pre-disturbance
    # power during a frequency deviation. Reported, not scored.
    frequency_power_band: float | None = None
    # 2.6.4(6): a frequency transfer scheme returns to the recovery fraction
    # within this many seconds.
    frequency_transfer_seconds: float | None = None

    # ERCOT 2.6.4(5): the facility shall keep consuming current during a
    # frequency deviation. A code with no such obligation sets this False,
    # and `grade_frequency` then does not check it.
    frequency_keep_consuming: bool = True

    notes: str = ""
    open_questions: tuple[str, ...] = field(default_factory=tuple)
    # Clauses deliberately not graded, each with the reason.
    out_of_scope: tuple[tuple[str, str], ...] = field(default_factory=tuple)

    # The clause each check rests on, as (check, clause) pairs, for a code
    # whose numbering differs from ERCOT's. A check not listed here keeps
    # the ERCOT clause the grader names by default.
    clauses: tuple[tuple[str, str], ...] = field(default_factory=tuple)

    # The size in MW below which the code's ride-through part does not
    # apply, for a code that states one in a way the commands can use. None
    # means the commands grade a facility of any size, as before.
    applies_from_mw: float | None = None

    # Whether the recovery obligation also follows an over voltage, timed
    # from the voltage coming back to the top of the continuous range.
    recovery_after_swell: bool = False

    # The range a recovery time may be set within, where the code lets the
    # setting be adjusted. None means the time is fixed.
    recovery_adjustable: tuple[float, float] | None = None

    # How many dips in a row the code asks a facility to ride through, for
    # a code that states a number. None means a run is graded whole, with
    # no limit on how many dips it holds, as before.
    dip_series: DipSeries | None = None

    # Whether the recovery obligation follows every dip of a run rather
    # than only the first, for a code that asks for its low voltage
    # performance in each dip of a series.
    recovery_after_each_dip: bool = False

    def clause(self, check: str, default: str) -> str:
        """The clause `check` rests on under this code."""
        return dict(self.clauses).get(check, default)


ERCOT_OPEN_QUESTIONS = (
    "Table A gives a minimum ride-through time per voltage band. For a flat "
    "sag that is unambiguous. For an event that moves through several bands "
    "it needs a reading, and the one used here is ours.",
    "2.15(3)(e)(i) permits one load-transfer action per disturbance event "
    "per device, and 2.15(7) requires surviving six sags in 90 seconds. "
    "Whether a reclosing train is one disturbance event or several decides "
    "whether a transfer-based design can satisfy both. The rule does not say.",
    "2.15(3)(d) caps the allowable overcurrent at a duration not to exceed "
    "0.5 seconds, while 2.15(3)(b) requires a facility to keep consuming for "
    "up to 2 seconds between 0.80 and 0.90 pu. A constant power load in that "
    "band draws above normal current for as long as the sag lasts, so the "
    "two clauses appear to pull against each other.",
    "Whether 2.15(3)(e) binds a facility that has a transfer scheme before "
    "1 January 2028, or whether such a facility may rely on the two-second "
    "route in 2.15(3)(c), is not settled by the text. Both are reported.",
)

# Clauses this package does not grade, and why. Listing them is the point:
# a conformance tool that is silent about what it skips is worse than one
# that grades less and says so.
ERCOT_OUT_OF_SCOPE = (
    (
        "2.15(3)(c)(i)",
        "Reduction below 0.80 pu shall be proportional to the voltage drop "
        '"if capable". The escape clause makes the shape of the reduction '
        "unenforceable from a trace alone, because a trace cannot show what "
        "the equipment was capable of.",
    ),
    (
        "2.15(3)(e)(i)",
        "One load-transfer or control action per disturbance event per "
        "individual device. This package models a facility, not its "
        "individual devices, so it cannot count per-device actions.",
    ),
    (
        "2.15(1), 2.15(2), 2.6.4(1), 2.6.4(2)",
        "Exemption criteria, which turn on interconnection agreements, "
        "dates and written attestations rather than on how a facility "
        "behaves.",
    ),
    (
        "2.15(5), 2.15(6), 2.6.4(7), 2.6.4(8)",
        "Protection system settings, including the one-cycle minimum "
        "measurement window. These are design requirements on equipment "
        "settings, and this package grades outcomes rather than settings.",
    ),
    (
        "2.15(8), 2.6.4(9)",
        "The investigation and remediation process that follows a failure.",
    ),
    (
        "2.15(3)(f)",
        "Before 1 January 2028 a facility may trip for voltage above "
        "1.08 pu persisting 5 seconds or more. That band, 1.08 to 1.10 pu, "
        "lies inside the continuous operating range, so a run that "
        "exercises it never leaves the envelope and this package treats "
        "such a run as testing nothing. Grading the clause would mean "
        "reworking that, for a permission which expires in 2028.",
    ),
    (
        "2.6.4(3)",
        "The UFLS and Ancillary Service carve-out, which depends on "
        "obligations held outside the facility.",
    ),
)

ERCOT_TRANSFER_PRE_2028 = TransferPath(
    start_seconds=ERCOT_TRANSFER_START_SECONDS,
    recovery_seconds=ERCOT_TRANSFER_RECOVERY_SECONDS,
    applies_below_pu=0.80,
    relieves_keep_consuming=False,
)

ERCOT_TRANSFER_POST_2028 = TransferPath(
    start_seconds=ERCOT_TRANSFER_START_SECONDS,
    recovery_seconds=ERCOT_TRANSFER_RECOVERY_SECONDS,
    applies_below_pu=0.80,
    relieves_keep_consuming=True,
)

_ERCOT_COMMON = {
    "voltage": ERCOT_VOLTAGE,
    "frequency": ERCOT_FREQUENCY,
    "recovery": (RecoveryPoint(seconds=2.0, fraction=0.90),),
    "recovery_voltage_pu": 0.90,
    "current_limit_pu": ERCOT_CURRENT_LIMIT,
    "overcurrent_max_seconds": ERCOT_OVERCURRENT_MAX_SECONDS,
    "cooling_exempt_below_pu": ERCOT_COOLING_EXEMPT_BELOW_PU,
    "overvoltage_hold_seconds": ERCOT_OVERVOLTAGE_SECONDS,
    "min_sags": ERCOT_MIN_SAGS,
    "min_sags_window_seconds": ERCOT_MIN_SAGS_WINDOW_SECONDS,
    "forbids_sag_counting": True,
    "frequency_power_band": ERCOT_FREQUENCY_POWER_BAND,
    "frequency_transfer_seconds": ERCOT_FREQUENCY_TRANSFER_SECONDS,
    "open_questions": ERCOT_OPEN_QUESTIONS,
    "out_of_scope": ERCOT_OUT_OF_SCOPE,
}

# ERCOT for facilities qualifying after 14 November 2025 and on or before
# 1 January 2028. Section 2.15(3)(c)(i) asks for proportional reduction
# between 0.80 and 0.50 pu "if capable", so the hard floor for continuing to
# consume is 0.80 pu. Section 2.15(3)(f) is live in this period.
ERCOT = GridCode(
    name="ERCOT NOGRR282",
    source=ERCOT_SOURCE + ", with 2.15(3)(c)(i)",
    keep_consuming_above_pu=0.80,
    transfer=ERCOT_TRANSFER_PRE_2028,
    high_voltage_trip_pu=ERCOT_HIGH_VOLTAGE_TRIP_PU,
    high_voltage_trip_seconds=ERCOT_HIGH_VOLTAGE_TRIP_SECONDS,
    notes=(
        "2.15(3)(c)(i) applies. Reduction between 0.80 and 0.50 pu shall be "
        "proportional to the voltage drop if capable, and a facility whose "
        "equipment is not capable may reduce as much as necessary to remain "
        "connected. 2.15(3)(e) is not invoked as relief here."
    ),
    **_ERCOT_COMMON,
)

# ERCOT for facilities qualifying after 1 January 2028. Section
# 2.15(3)(c)(ii) requires continued consumption between 0.80 and 0.50 pu and
# is the only place that invokes the transfer route as relief. Section
# 2.15(3)(f) has expired.
ERCOT_2028 = GridCode(
    name="ERCOT NOGRR282, after 1 January 2028",
    source=ERCOT_SOURCE + ", with 2.15(3)(c)(ii)",
    keep_consuming_above_pu=0.50,
    transfer=ERCOT_TRANSFER_POST_2028,
    high_voltage_trip_pu=None,
    high_voltage_trip_seconds=None,
    notes=(
        "2.15(3)(c)(ii) applies. The facility shall continue consuming "
        "between 0.80 and 0.50 pu. A facility that cannot may implement a "
        "load-transfer scheme in accordance with 2.15(3)(e). The 2.15(3)(f) "
        "allowance to trip above 1.08 pu has expired."
    ),
    **_ERCOT_COMMON,
)

# Energinet TR 3.4.3. Transcribed from the regulation itself, so it was not
# affected by the ERCOT provenance problem described above.
ENERGINET = GridCode(
    name="Energinet TR 3.4.3",
    source=ENERGINET_SOURCE,
    voltage=ENERGINET_UV_FRT,
    frequency=None,
    recovery=(
        RecoveryPoint(seconds=5.0, fraction=0.80),
        RecoveryPoint(seconds=20.0, fraction=0.90),
        RecoveryPoint(seconds=30.0, fraction=0.95),
    ),
    recovery_voltage_pu=0.90,
    current_limit_pu=None,
    current_blocking_allowed=True,
    keep_consuming_above_pu=None,
    transfer=None,
    cooling_exempt_below_pu=None,
    recovery_tolerance_of_rated=0.02,
    overshoot_limits=((5.0, 0.10), (float("inf"), 0.05)),
    notes=(
        "Section 11(2) permits current blocking under UV-FRT, so no current "
        "ceiling applies. Recovery is staged over 30 seconds rather than 2."
    ),
)

# EirGrid Grid Code, Version 18, CC.7.4.2 and CC.7.4.3, as modified by
# MPID 345. Every value is in `eirgrid.py`, with its clause.

EIRGRID_OPEN_QUESTIONS = (
    "EirGrid's Study Assessment Guide lists among its test faults a dip to "
    "0.89 pu held for 2 seconds: A5, A10, A15 and A20 in Table 11, and B5, "
    "B10, B15 and B20 in Table 12. Figure CC.7.4.3.2 asks for 0.90 pu from "
    "0.45 seconds on, so the Grid Code itself does not require that dip to "
    "be ridden through, and this package grades it as not required.",
    "CC.7.4.3.2 says the facility \"should\" return to at least 90% of its "
    "prefault Active Power Demand, not \"shall\". This package scores it, "
    "because the sample compliance summary in Table 16 of EirGrid's Study "
    "Assessment Guide treats a 700 ms recovery as a non-compliance. The "
    "guide says its sample values are for demonstration only.",
    "Table CC.7.4.2.1 prints each range from one value to the next, so "
    "neighbouring rows share an end. This package gives a shared end to "
    "the row nearer 50 Hz, which is the longer time, and treats frequency "
    "below 47 Hz or above 52 Hz as outside the table.",
    "Figure CC.7.4.3.2 is drawn as steps. A dip that ends exactly where the "
    "curve steps up is read as on the curve, so 0 pu for exactly 150 ms and "
    "0.50 pu for exactly 450 ms must be ridden through. EirGrid's own test "
    "faults A1 and A3 sit on those two corners.",
)

EIRGRID_OUT_OF_SCOPE = (
    (
        "CC.7.4.3.1",
        "Remain connected during a rate of change of frequency up to and "
        "including 1 Hz per second, measured over a rolling 500 "
        "milliseconds. The facility model has nothing that responds to a "
        "rate of change of frequency, and a protection relay's own setting "
        "and window cannot be compared cleanly with a rolling 500 "
        "millisecond measure, so this is not graded.",
    ),
    (
        "CC.7.4.3.2",
        "The post Fault Disturbance ramp up rate, which the TSO and the "
        "Demand Facility owner coordinate and agree. The Grid Code gives no "
        "value to grade against.",
    ),
    (
        "CC.7.4.2.3",
        "Coordinating and agreeing controls, protection, triggers and "
        "settings with the TSO in advance. A process, which a trace cannot "
        "show.",
    ),
    (
        "CRU2026145",
        "Reporting a non-compliance and requesting a derogation under the "
        "Compliance and Derogation Framework the CRU endorsed. A process, "
        "which a trace cannot show.",
    ),
)

# The clause each check rests on under these codes. CC.7.4.2.1 binds DCC
# Units, which is why its label says so.
EIRGRID_CLAUSES = (
    ("envelope", "CC.7.4.3.2, Figure CC.7.4.3.2"),
    ("stays connected", "CC.7.4.3.2"),
    ("power recovery", "CC.7.4.3.2"),
    ("frequency envelope", "CC.7.4.2.1, Table CC.7.4.2.1, DCC Units"),
    ("frequency stays connected", "CC.7.4.2.1, DCC Units"),
)

_EIRGRID_COMMON = {
    "frequency": eirgrid.FREQUENCY,
    "recovery": (
        RecoveryPoint(
            seconds=eirgrid.RECOVERY_SECONDS, fraction=eirgrid.RECOVERY_FRACTION
        ),
    ),
    "recovery_voltage_pu": eirgrid.RECOVERY_VOLTAGE_PU,
    "current_limit_pu": None,
    "current_blocking_allowed": False,
    "keep_consuming_above_pu": None,
    "transfer": None,
    "cooling_exempt_below_pu": None,
    "frequency_keep_consuming": False,
    "notes": (
        "CC.7.4.3.2 asks the facility to remain connected, which EirGrid's "
        "MPID 345 Recommendation Paper explains as remaining electrically "
        "connected to the transmission system: during the dip, demand may "
        "switch to backup systems. So no current ceiling applies and "
        "nothing requires the facility to keep drawing power during the "
        "dip. It must then return to at least 90% of its prefault Active "
        "Power Demand within 500 ms of voltage recovering to 0.90 pu. "
        "CC.7.4.3.1 and CC.7.4.3.2 bind every transmission-connected "
        "Demand Facility. CC.7.4.2, the frequency table and the continuous "
        "voltage ranges, is marked in the Grid Code as a DCC Unit "
        "requirement."
    ),
    "open_questions": EIRGRID_OPEN_QUESTIONS,
    "out_of_scope": EIRGRID_OUT_OF_SCOPE,
    "clauses": EIRGRID_CLAUSES,
}

EIRGRID_110 = GridCode(
    name="EirGrid Grid Code MPID 345, 110 kV",
    source=eirgrid.SOURCE + ", 110 kV system",
    voltage=eirgrid.FRT_110,
    **_EIRGRID_COMMON,
)
EIRGRID_220 = GridCode(
    name="EirGrid Grid Code MPID 345, 220 kV",
    source=eirgrid.SOURCE + ", 220 kV system",
    voltage=eirgrid.FRT_220,
    **_EIRGRID_COMMON,
)
EIRGRID_400 = GridCode(
    name="EirGrid Grid Code MPID 345, 400 kV",
    source=eirgrid.SOURCE + ", 400 kV system",
    voltage=eirgrid.FRT_400,
    **_EIRGRID_COMMON,
)

# The CEA's Draft Technical Standards for Connectivity to the Grid
# Regulations, 2026, Chapter IV, for inverter-interfaced bulk consumers.
# A draft, not in force. Every value is in `cea2026.py`, with its
# regulation.

CEA_2026_DRAFT_OPEN_QUESTIONS = (
    "These are draft regulations, published for comment on 31 July 2026. "
    "They are not in force, and the values may change before the Authority "
    "makes them. Every report against this code says draft.",
    "Regulation 133 applies the ride-through part to inverter-interfaced "
    "bulk consumers, defined as bulk consumers who receive power through "
    "electronic based converters for feeding the loads. The draft names no "
    "kind of site. A data centre whose IT load is fed through UPS "
    "rectifiers and server power supplies reads as one, but that is a "
    "reading, and this package grades a site only as an inverter-interfaced "
    "bulk consumer of 50 MW or more at the point of interconnection.",
    "Regulation 133 speaks of capacity of 50 MW or above at the point of "
    "interconnection. This package reads it as the facility's rated power, "
    "and below 50 MW reports that the ride-through part does not apply.",
    "The provisos to regulations 144 and 151 time the recovery from "
    "\"restoration of voltage\", which the draft gives no number for. It is "
    "read as the voltage coming back into the continuous range of "
    "regulation 139, at or above 0.90 pu after a dip and at or below "
    "1.10 pu after an over voltage, as regulations 146 and 153 speak of "
    "\"the return of the voltage within the continuous operating range\".",
    "Figures 13 and 14 are drawings, with the time axis not to scale. Their "
    "labels were read by eye. Figure 13 is stored as straight lines between "
    "the labelled corners and Figure 14 as steps. A voltage exactly on the "
    "thick line is read as one the facility must ride through.",
    "Regulation 159 gives no time limit for operating between 47.5 and "
    "49.5 Hz or between 50.5 and 52 Hz. This package reads the whole range "
    "from 47.5 to 52 Hz, both ends included, as one the facility stays "
    "connected through for any time.",
    "Regulation 157 asks the facility to remain connected for up to 15 "
    "dips below 0.9 pu in any 5 minutes, and for at least 6 below 0.5 pu. "
    "This package reads the 6 as the most below 0.50 pu it grades inside "
    "one 5 minute window, so a seventh there is past what the draft asks. "
    "Its second proviso asks for the LVRT performance requirements during "
    "the series, so the recovery is graded after every dip, against the "
    "power drawn before the run's first disturbance. A dip followed by the "
    "next one before its recovery time is up is not graded on recovery, nor "
    "is a rise followed by a dip that soon, and in a run cut at the limit "
    "the dip it was cut at counts as the next. "
    "Regulation 158 counts a fault re-established after an automatic "
    "reclose as a separate disturbance. The voltage alone does not show a "
    "reclose. This package counts a dip as one stretch of voltage below "
    "0.90 pu, so a reclose after which the voltage gets back to 0.90 pu "
    "before the fault returns counts as a second dip, and one after which "
    "it does not is counted with the fault before it as one dip, judged "
    "against Figure 13 from the first fault's start.",
)

CEA_2026_DRAFT_OUT_OF_SCOPE = (
    (
        "132",
        "The short circuit ratio at the point of interconnection, and "
        "operating stably at a ratio of 5, or at the actual ratio if that is "
        "lower. The facility model takes the voltage as given and has no "
        "network, so it cannot show stability against one.",
    ),
    (
        "134 to 136, Figures 11 and 12",
        "The reactive power capability. The facility model carries active "
        "power only, so it cannot show reactive power.",
    ),
    (
        "140 and 141",
        "Ride-through activation settings, decided by system studies, and "
        "the filtering and one-cycle measurement window of under and over "
        "voltage protection. These are design requirements on settings, and "
        "this package grades outcomes rather than settings.",
    ),
    (
        "142, Table 6, 144 to 149 and 151 to 156",
        "The reactive current response: the step response, settling time "
        "and band of Table 6, the current priority modes, the 1.1 pu "
        "overload capability, and the K+ and K- gains, which the draft "
        "leaves to simulation studies by the transmission utility and load "
        "despatch centre for each site. The facility model carries no "
        "reactive current, and the gains have no value to grade against "
        "until those studies set them.",
    ),
    (
        "159, rated power and proviso",
        "Drawing rated power from 49.5 to 50.5 Hz, and keeping the "
        "performance with a voltage variation of up to 5%. A frequency run "
        "is checked for staying connected, and nothing else.",
    ),
    (
        "160 and 161",
        "Riding through a rate of change of frequency up to and including "
        "5.0 Hz per second, averaged over at least 0.1 second, and the "
        "protection that must not impede it. The facility model has nothing "
        "that responds to a rate of change of frequency.",
    ),
    (
        "162",
        "Riding through a positive sequence phase angle change up to and "
        "including 25 electrical degrees. The facility model carries "
        "voltage magnitude only, not its angle.",
    ),
    (
        "163 to 168",
        "Ramp rates, minimum power level, despatch signals and reactive "
        "power control modes. These are control requirements, not "
        "ride-through.",
    ),
)

CEA_2026_DRAFT_CLAUSES = (
    ("applies", "Regulation 133"),
    ("envelope", "Regulations 143 and 150, Figures 13 and 14"),
    ("stays connected", "Regulations 143 and 150"),
    ("power recovery", "Provisos to regulations 144 and 151"),
    ("power recovery after over voltage", "Proviso to regulation 151"),
    ("repeated dips", "Regulations 157 and 158"),
    ("frequency envelope", "Regulation 159"),
    ("frequency stays connected", "Regulation 159"),
)

CEA_2026_DRAFT = GridCode(
    name="CEA 2026 draft, inverter-interfaced bulk consumers",
    source=cea2026.SOURCE,
    voltage=cea2026.PROFILE,
    frequency=cea2026.FREQUENCY,
    recovery=(
        RecoveryPoint(
            seconds=cea2026.RECOVERY_SECONDS,
            fraction=cea2026.RECOVERY_FRACTION,
        ),
    ),
    recovery_voltage_pu=cea2026.RECOVERY_VOLTAGE_PU,
    current_limit_pu=None,
    current_blocking_allowed=False,
    keep_consuming_above_pu=None,
    transfer=None,
    cooling_exempt_below_pu=None,
    frequency_keep_consuming=False,
    notes=(
        "A draft, not in force. Regulations 143 and 150 ask the facility to "
        "remain connected while the voltage is on or above the thick line "
        "of Figure 13 and on or below that of Figure 14. Nothing requires "
        "it to keep drawing active power during the disturbance: in the "
        "default reactive current priority mode the active current may be "
        "constrained. It must then restore at least 90% of its pre-fault "
        "active power within 1 second of the voltage coming back into the "
        "continuous range, or within the time it is set to, from 1.0 to "
        "10 seconds. It must ride through up to 15 "
        "dips below 0.90 pu in any 5 minutes, up to 6 of them below "
        "0.50 pu, with the same recovery after each. The ride-through part "
        "applies from 50 MW at the point of interconnection."
    ),
    open_questions=CEA_2026_DRAFT_OPEN_QUESTIONS,
    out_of_scope=CEA_2026_DRAFT_OUT_OF_SCOPE,
    clauses=CEA_2026_DRAFT_CLAUSES,
    applies_from_mw=cea2026.APPLIES_FROM_MW,
    recovery_after_swell=True,
    recovery_adjustable=cea2026.RECOVERY_ADJUSTABLE,
    recovery_after_each_dip=True,
    dip_series=DipSeries(
        count=cea2026.MFRT_COUNT,
        window_seconds=cea2026.MFRT_WINDOW_SECONDS,
        below_pu=cea2026.MFRT_BELOW_PU,
        deep_count=cea2026.MFRT_DEEP_COUNT,
        deep_below_pu=cea2026.MFRT_DEEP_BELOW_PU,
        test=cea2026.SERIES_TEST,
        gap_beyond_recovery_seconds=(
            cea2026.SERIES_GAP_BEYOND_RECOVERY_SECONDS
        ),
    ),
)


def with_directed_recovery(code: GridCode, seconds: float) -> GridCode:
    """`code` with its recovery time set to `seconds`, where the code lets
    the setting be adjusted and `seconds` is in its range.

    The name says the setting, so every report shows what it was graded
    against.
    """
    if code.recovery_adjustable is None:
        raise ValueError(
            f"{code.name} has a fixed recovery time, so a recovery time "
            f"setting does not apply"
        )
    low, high = code.recovery_adjustable
    if not low <= seconds <= high:
        raise ValueError(
            f"a recovery time of {seconds:g} s is outside the "
            f"{low:g} to {high:g} s range {code.name} allows"
        )
    return replace(
        code,
        name=f"{code.name}, recovery time set to {seconds:g} s",
        recovery=tuple(
            RecoveryPoint(seconds=seconds, fraction=point.fraction)
            for point in code.recovery
        ),
    )


CODES = {
    "ercot": ERCOT,
    "ercot-2028": ERCOT_2028,
    "energinet": ENERGINET,
    "eirgrid-110": EIRGRID_110,
    "eirgrid-220": EIRGRID_220,
    "eirgrid-400": EIRGRID_400,
    "cea-2026-draft": CEA_2026_DRAFT,
}
