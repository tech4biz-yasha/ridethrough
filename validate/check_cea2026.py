"""Check ridethrough/cea2026.py and the cea-2026-draft code against the
source text.

    python validate/check_cea2026.py
    python validate/check_cea2026.py --pdf g26 275152.pdf

The first form reads the corners of Figures 13 and 14 out of
validate/src_cea_2026_draft.txt and asserts the package holds the same
curves, then asserts each constant against a sentence quoted from the same
file, the frequency range at its ends, and that the code is built from those
values and says what it leaves out.

The second form also checks the extract itself: every "P" line must be found
on its page of the PDF you pass. It needs `pdftotext` from poppler. The "F"
lines are read by eye and are not checked by it.

The regulations are a draft, published for comment on 31 July 2026, and not
in force.
"""
import hashlib
import re
import subprocess
import sys

sys.path.insert(0, ".")
from ridethrough import cea2026 as C  # noqa: E402
from ridethrough.codes import CEA_2026_DRAFT, CODES  # noqa: E402
from ridethrough.envelope import CONTINUOUS, NOT_REQUIRED  # noqa: E402

SRC = "validate/src_cea_2026_draft.txt"
EPS = 1e-6
DOCS = ("g26",)
CORNER = re.compile(r"^(\d+) ms, ([\d.]+) pu$")


def source_lines(path=SRC):
    """(document, kind, page, text) for every line of the extract that is
    not a comment. Kind is "P" for text and "F" for something read by eye."""
    out = []
    for line in open(path, encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        doc, rest = line.rstrip("\n").split(" ", 1)
        tag, text = rest.split(": ", 1)
        out.append((doc, tag[0], int(tag[1:]), text))
    return out


def text_of(lines, doc="g26"):
    return "\n".join(t for d, kind, _, t in lines if d == doc and kind == "P")


def corners(lines, figure):
    """The corners an "F" line records for one figure, as (seconds, pu)."""
    for doc, kind, _, text in lines:
        if doc == "g26" and kind == "F" and text.startswith(
                f"Figure {figure} corners: "):
            out = []
            for item in text.split(": ", 1)[1].split(" | "):
                match = CORNER.match(item)
                if not match:
                    return None
                out.append((int(match.group(1)) / 1000.0, float(match.group(2))))
            return tuple(out)
    return None


def check_curves(lines):
    ok = True
    low = corners(lines, 13)
    print(f"=== FIGURE 13, LOW VOLTAGE: corners {low} ===")
    match = low == C.LVRT_POINTS == C.PROFILE.points
    ok = ok and match
    print(f"  {'OK ' if match else 'MISMATCH'}  package floor {C.PROFILE.points}")
    match = C.PROFILE.ramped_from == C.LVRT_RAMPED_FROM == 0.3
    ok = ok and match
    print(f"  {'OK ' if match else 'MISMATCH'}  flat to 300 ms, straight lines "
          "after that")
    for t, want in ((0.0, 0.15), (0.299, 0.15), (0.3, 0.15), (1.65, 0.50),
                    (3.0, 0.85), (6.5, 0.875), (10.0, 0.90), (20.0, 0.90)):
        got = C.PROFILE.floor_at(t)
        match = abs(got - want) < 1e-9
        ok = ok and match
        print(f"  {'OK ' if match else 'MISMATCH'}  floor at {t:6.3f} s: "
              f"want {want:.3f} pu, got {got:.3f} pu")

    high = corners(lines, 14)
    print(f"\n=== FIGURE 14, HIGH VOLTAGE: corners {high} ===")
    match = high == C.HVRT_POINTS == C.PROFILE.ceiling
    ok = ok and match
    print(f"  {'OK ' if match else 'MISMATCH'}  package ceiling "
          f"{C.PROFILE.ceiling}, as steps")
    for t, want in ((0.0, 1.3), (0.199, 1.3), (0.2, 1.2), (1.999, 1.2),
                    (2.0, 1.1), (10.0, 1.1)):
        got = C.PROFILE.ceiling_at(t)
        match = abs(got - want) < 1e-9
        ok = ok and match
        print(f"  {'OK ' if match else 'MISMATCH'}  ceiling at {t:6.3f} s: "
              f"want {want:.2f} pu, got {got:.2f} pu")

    match = (C.PROFILE.continuous_low, C.PROFILE.continuous_high) == (0.90, 1.10)
    ok = ok and match
    print(f"  {'OK ' if match else 'MISMATCH'}  continuous range 0.90 to 1.10 pu")
    return ok


CLAIMS = [
    (C.GAZETTE_ID, "CG-DL-E-04082026-275152", "CG-DL-E-04082026-275152",
     "Gazette ID"),
    (C.GAZETTE_NUMBER, 485, "No. 485]", "Gazette No."),
    (C.DATED.strftime("%B %d, %Y").upper(), "JULY 31, 2026", "JULY 31, 2026",
     "dated"),
    (C.NOTIFICATION, "12/X/STD(CONN)/GM/CEA",
     "No. 12/X/STD(CONN)/GM/CEA.—The following draft regulations",
     "notification"),
    (C.BULK_CONSUMER_MIN_KV, 33.0,
     "avails supply at voltage of 33 kV or above", "definition (x)"),
    (C.APPLIES_FROM_MW, 50.0, "having capacity of 50 MW or above at PoI",
     "133"),
    ((C.CONTINUOUS_LOW_PU, C.CONTINUOUS_HIGH_PU), (0.90, 1.10),
     "in the voltage range 0.9 p.u to 1.1 p.u at the PoI", "139"),
    (C.RECOVERY_FRACTION, 0.90,
     "restored to at least 90% of the pre-fault level", "144, 151"),
    (C.RECOVERY_SECONDS, 1.0, "within 1 second of restoration of voltage",
     "144, 151"),
    (C.RECOVERY_ADJUSTABLE, (1.0, 10.0),
     "within a configurable range of 1.0 to 10 seconds", "144, 151"),
    (C.RECOVERY_VOLTAGE_PU, 0.90,
     "the return of the voltage within the continuous operating range",
     "146, 153 *"),
    (C.FREQUENCY_OPERATING_HZ, (47.5, 52.0),
     "in the frequency range 47.5 to 52 Hz", "159"),
    (C.FREQUENCY_RATED_POWER_HZ, (49.5, 50.5),
     "in the frequency range of 49.5 Hz to 50.5 Hz on a continuous manner "
     "basis", "159"),
    (C.FREQUENCY_VOLTAGE_VARIATION, 0.05,
     "voltage variation of up to (+/-) 5%", "159"),
    (C.ROCOF_HZ_PER_SECOND, 5.0, "less than or equal to 5.0 Hz/second", "160"),
    (C.ROCOF_MIN_WINDOW_SECONDS, 0.1, "averaging window of at least 0.1 second",
     "160"),
    (C.PHASE_ANGLE_DEGREES, 25.0,
     "less than or equal to (+/-) 25 electrical degrees", "162"),
    ((C.MFRT_COUNT, C.MFRT_BELOW_PU), (15, 0.90),
     "a series of up to 15 voltage disturbance below 0.9 p.u", "157"),
    (C.MFRT_WINDOW_SECONDS, 300.0, "within any 5-minute period", "157"),
    ((C.MFRT_DEEP_COUNT, C.MFRT_DEEP_BELOW_PU), (6, 0.50),
     "at least 06 voltage disturbance below 0.5 p.u", "157"),
    (C.STEP_RESPONSE_MS, 30.0, "Step response time ≤ 30 ms", "Table 6"),
    (C.SETTLING_MS, 100.0, "Settling time ≤ 100 ms", "Table 6"),
    (C.SETTLING_BAND_PERCENT, (-2.5, 10.0), "(-)2.5%/(+)10%", "Table 6"),
    (C.OVERLOAD_PU, 1.1, "capability of minimum 1.1pu", "145, 152"),
    (C.K_FACTOR_TYPICAL, (0.0, 10.0), "typically be in the range of 0 to 10",
     "147"),
]


def check_constants(lines):
    ok = True
    print("\n=== CONSTANTS ===")
    text = text_of(lines)
    for actual, expected, quote, clause in CLAIMS:
        in_code = actual == expected
        in_src = quote in text
        ok = ok and in_code and in_src
        print(f"  {'OK ' if in_code and in_src else 'FAIL'}  {clause:<15}"
              f"value={actual!s:<26} quote_found={in_src}")
        if not in_src:
            print(f"        MISSING QUOTE: {quote!r}")
    print("  NOTE * the draft gives \"restoration of voltage\" no number. It is "
          "read as the voltage back in the continuous range of regulation 139, "
          "as 146 and 153 speak of it, and carried as an open question.")
    return ok


def check_frequency():
    print("\n=== REGULATION 159, FREQUENCY ===")
    ok = True
    for probe, want in ((47.5, CONTINUOUS), (47.5 - EPS, NOT_REQUIRED),
                        (49.0, CONTINUOUS), (49.5, CONTINUOUS),
                        (50.5, CONTINUOUS), (51.0, CONTINUOUS),
                        (52.0, CONTINUOUS), (52.0 + EPS, NOT_REQUIRED)):
        got = C.FREQUENCY.minimum_time(probe)
        match = got == want
        ok = ok and match
        print(f"  {'OK ' if match else 'MISMATCH'}  {probe:<10.6f} Hz "
              f"want={want} got={got}")
    match = (C.FREQUENCY.continuous_low, C.FREQUENCY.continuous_high) == \
        C.FREQUENCY_RATED_POWER_HZ
    ok = ok and match
    print(f"  {'OK ' if match else 'MISMATCH'}  continuous range is the rated "
          "power range, 49.5 to 50.5 Hz")
    print("  NOTE the draft gives no time limit anywhere from 47.5 to 52 Hz, so "
          "the whole range is carried as unlimited, both ends included. A "
          "reading, carried as an open question.")
    return ok


def check_code():
    print("\n=== THE CEA-2026-DRAFT CODE ===")
    code = CEA_2026_DRAFT
    recovery = [(p.seconds, p.fraction) for p in code.recovery]
    out_of_scope = dict(code.out_of_scope)
    series = code.dip_series
    checks = {
        "listed": CODES.get("cea-2026-draft") is code,
        "says draft": "draft" in code.name and "draft" in code.source,
        "curves": code.voltage is C.PROFILE,
        "frequency": code.frequency is C.FREQUENCY,
        "recovery": recovery == [(C.RECOVERY_SECONDS, C.RECOVERY_FRACTION)],
        "recovery voltage": code.recovery_voltage_pu == C.RECOVERY_VOLTAGE_PU,
        "recovery after over voltage": code.recovery_after_swell is True,
        "recovery time range": code.recovery_adjustable
        == C.RECOVERY_ADJUSTABLE,
        "applies from 50 MW": code.applies_from_mw == C.APPLIES_FROM_MW,
        "no current ceiling": code.current_limit_pu is None
        and not code.current_blocking_allowed,
        "no keep consuming": code.keep_consuming_above_pu is None
        and not code.frequency_keep_consuming,
        "no transfer route": code.transfer is None,
        "series of dips": series is not None
        and (series.count, series.window_seconds, series.below_pu)
        == (C.MFRT_COUNT, C.MFRT_WINDOW_SECONDS, C.MFRT_BELOW_PU)
        and (series.deep_count, series.deep_below_pu)
        == (C.MFRT_DEEP_COUNT, C.MFRT_DEEP_BELOW_PU)
        and code.clause("repeated dips", "") == "Regulations 157 and 158",
        "ROCOF out of scope": "160 and 161" in out_of_scope,
        "phase angle out of scope": "162" in out_of_scope,
        "reactive current out of scope":
            "142, Table 6, 144 to 149 and 151 to 156" in out_of_scope,
        "clauses": code.clause("envelope", "")
        == "Regulations 143 and 150, Figures 13 and 14"
        and code.clause("power recovery", "")
        == "Provisos to regulations 144 and 151",
    }
    good = all(checks.values())
    bad = [name for name, passed in checks.items() if not passed]
    print(f"  {'OK ' if good else 'MISMATCH'}  cea-2026-draft"
          + (f"  wrong: {', '.join(bad)}" if bad else ""))
    return good


def missing_from(lines, pages, doc):
    """Text lines of one document not found on their stated page."""
    return [(page, text) for d, kind, page, text in lines
            if d == doc and kind == "P"
            and (page > len(pages) or text not in pages[page - 1])]


def check_pdf(lines, doc, pdf):
    raw = subprocess.run(["pdftotext", "-layout", pdf, "-"],
                         capture_output=True, text=True, check=True).stdout
    pages = [re.sub(r"\s+", " ", page).strip() for page in raw.split("\f")]
    sha = hashlib.sha256(open(pdf, "rb").read()).hexdigest()
    header = open(SRC, encoding="utf-8").read()
    recorded = re.search(rf"^# {doc} .*?sha256 ([0-9a-f]{{64}})", header,
                         re.MULTILINE | re.DOTALL).group(1)
    print(f"\n=== EXTRACT {doc} AGAINST {pdf} ===")
    if sha == recorded:
        print("  OK   this is the file the extract was read from")
    else:
        print("  NOTE this is a different file from the one the extract was "
              "read from; its lines are still checked")
    text = [line for line in lines if line[0] == doc and line[1] == "P"]
    gone = missing_from(lines, pages, doc)
    for page, words in gone:
        print(f"  FAIL page {page}: {words[:70]}")
    print(f"  {len(text) - len(gone)} of {len(text)} text lines found in the PDF")
    seen = sum(1 for line in lines if line[0] == doc and line[1] == "F")
    if seen:
        print(f"  {seen} {'line was' if seen == 1 else 'lines were'} read by "
              "eye and not checked here")
    return not gone


def main(argv):
    lines = source_lines()
    unknown = sorted({doc for doc, _, _, _ in lines} - set(DOCS))
    ok = not unknown
    if unknown:
        print(f"MISMATCH  unknown documents in the extract: {unknown}")
    ok = check_curves(lines) and ok
    ok = check_constants(lines) and ok
    ok = check_frequency() and ok
    ok = check_code() and ok
    i = 0
    while "--pdf" in argv[i:]:
        i = argv.index("--pdf", i)
        if len(argv) < i + 3:
            print("\nusage: --pdf DOCUMENT FILE, where DOCUMENT is "
                  + ", ".join(DOCS))
            return 2
        doc, pdf = argv[i + 1], argv[i + 2]
        if doc not in DOCS:
            print(f"\nunknown document {doc!r}: choose from {', '.join(DOCS)}")
            return 2
        ok = check_pdf(lines, doc, pdf) and ok
        i += 3
    print("\nALL CEA 2026 DRAFT CURVE CORNERS, RANGES AND CONSTANTS MATCH" if ok
          else "\n*** CEA 2026 DRAFT MISMATCH ***")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
