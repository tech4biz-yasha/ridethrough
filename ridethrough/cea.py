"""CEA grid connectivity requirements for wind and inverter plants, as data.

Transcribed from clause B2 in Part II of the Schedule to the Central
Electricity Authority (Technical Standards for Connectivity to the Grid)
Regulations, 2007, as substituted by the Amendment Regulations, 2019. The
amendment is dated 6 February 2019 and was published in the Gazette of
India on 8 February 2019.

This module is data only. `cea_event.py` grades a recorded event against
it. `validate/check_cea.py` asserts every value here against the text of
the Gazette in `validate/src_cea_2019.txt`.

Three things here are readings, set out in docs/CEA.md. The curve in
sub-clause (3) is a drawing with only its corner values printed, and it is
stored as straight lines between those corners. The table in sub-clause
(7) leaves exactly 1.30 and 1.20 per unit in no row, and they are stored in
the lower row, where the Authority's clarification of 6 January 2023 puts
them. And the six months in clause B3 are counted from the Gazette date.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .envelope import CONTINUOUS
from .prc029 import Row, Table

REGULATIONS = (
    "Central Electricity Authority (Technical Standards for Connectivity to "
    "the Grid) Regulations, 2007"
)
SOURCE = (
    f"{REGULATIONS}, Schedule, Part II, clause B2, as amended by the "
    "Amendment Regulations, 2019 (Gazette of India, Extraordinary, Part III, "
    "Section 4, No. 54, 8 February 2019)"
)
CLARIFICATION = (
    "Central Electricity Authority, clarification on clause B2(7), "
    "File No. CEA-GO-12-22/3/2018-GM Division-Part(11), 6 January 2023"
)

# Regulation 2, clauses (25) and (34): the regulations cover plant connected
# at this voltage and above.
CEA_MIN_KV = 33.0

# Part II, paragraph B: the plants clause B2 applies to, and the one kind
# that complies only with clause B1.
WIND = "wind"
INVERTER = "inverter"
HYBRID = "hybrid"
STORAGE = "storage"
CEA_B2_PLANTS = (WIND, INVERTER, HYBRID)
CEA_B1_ONLY_PLANTS = (STORAGE,)
PLANT_NAMES = {
    WIND: "wind generating station",
    INVERTER: "generating station using inverters",
    HYBRID: "wind-solar photo voltaic hybrid system",
    STORAGE: "energy storage system",
}

# Clause B3: stations commissioned before the amendment came into force, or
# within six months of that, follow the regulations as they stood before.
# The amendment came into force on publication in the Official Gazette.
CEA_2019_NOTIFIED = date(2019, 2, 6)
CEA_2019_PUBLISHED = date(2019, 2, 8)
CEA_2019_GRACE_MONTHS = 6
CEA_2019_OLDER_RULES_UNTIL = date(2019, 8, 8)

# B2(2): the frequency range a generating unit operates in, and the range
# it delivers rated output in.
CEA_OPERATING_HZ = (47.5, 52.0)
CEA_RATED_OUTPUT_HZ = (49.5, 50.5)

# B2(3), proviso: active power after a voltage dip.
CEA_POWER_RESTORED_SHARE = 0.90
CEA_POWER_RESTORED_SECONDS = 1.0


@dataclass(frozen=True)
class Curve:
    """A level against time, drawn as straight lines between corners.

    `corners` are (seconds from the start of the dip, voltage per unit).
    `printed_ms` and `printed_pu` are the labels on the two axes of the
    drawing, as printed.
    """

    name: str
    source: str
    corners: tuple[tuple[float, float], ...]
    printed_ms: tuple[int, ...]
    printed_pu: tuple[str, ...]

    @property
    def seconds(self) -> float:
        """How long the drawing runs."""
        return self.corners[-1][0]

    @property
    def ends_at(self) -> float:
        """The level the drawing ends at."""
        return self.corners[-1][1]

    def level(self, since: float) -> float | None:
        """The level `since` seconds into a dip. None past the drawing."""
        if since > self.seconds:
            return None
        if since <= self.corners[0][0]:
            return self.corners[0][1]
        for (t0, v0), (t1, v1) in zip(self.corners, self.corners[1:],
                                      strict=False):
            if since <= t1:
                if t1 == t0:
                    return v1
                return v0 + (v1 - v0) * (since - t0) / (t1 - t0)
        return self.ends_at


# B2(3). The plant stays connected while the voltage is on or above the
# thick line.
CEA_LVRT_CURVE = Curve(
    name="CEA B2(3), voltage dip",
    source=SOURCE + ", sub-clause (3)",
    corners=((0.0, 0.15), (0.3, 0.15), (3.0, 0.85), (10.0, 0.90)),
    printed_ms=(0, 300, 3000, 10000),
    printed_pu=("0.90", "0.85", "0.15"),
)

_INF = float("inf")

# B2(7). The Gazette prints the two middle rows with ">" on both sides.
CEA_HVRT_TABLE = Table(
    name="CEA B2(7), over voltage",
    source=SOURCE + ", sub-clause (7)",
    quantity="voltage",
    unit="pu",
    rows=(
        Row("1.30 < V", 1.30, _INF, None, 0.0, inclusive_low=False),
        Row("1.30 > V > 1.20", 1.20, 1.30, None, 0.2,
            inclusive_low=False, inclusive_high=True),
        Row("1.20 > V >1.10", 1.10, 1.20, None, 2.0,
            inclusive_low=False, inclusive_high=True),
        Row("V ≤ 1.10", 0.0, 1.10, None, CONTINUOUS, inclusive_high=True),
    ),
)
