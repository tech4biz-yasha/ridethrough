"""Check ridethrough/eirgrid.py and the EirGrid codes against the source text.

    python validate/check_eirgrid.py
    python validate/check_eirgrid.py --pdf gc18 GridCodeVersion18.pdf

The first form parses Table CC.7.4.2.1, the continuous voltage ranges of
CC.7.4.2.2 and the labels of Figure CC.7.4.3.2 out of
validate/src_eirgrid.txt, and asserts the package holds the same rows, the
same ranges and the same curve. It then asserts each constant against a
sentence quoted from the same file, and that the three EirGrid codes are
built from those values.

The second form also checks the extract itself: every "P" line of one
document must be found on its page of the PDF you pass. Give `--pdf` once
for each document you have: gc18, cru, rec or guide. It needs `pdftotext`
from poppler. The "F" lines are read by eye and are not checked by it.
"""
import hashlib
import re
import subprocess
import sys
from datetime import timedelta

sys.path.insert(0, ".")
from ridethrough import eirgrid as E  # noqa: E402
from ridethrough.codes import (  # noqa: E402
    CODES,
    EIRGRID_110,
    EIRGRID_220,
    EIRGRID_400,
)
from ridethrough.envelope import CONTINUOUS, NOT_REQUIRED  # noqa: E402

SRC = "validate/src_eirgrid.txt"
EPS = 1e-6
DOCS = ("gc18", "cru", "rec", "guide")
ROW = re.compile(r"^([\d.]+) – ([\d.]+) Hz (?:(\d+) (seconds|minutes)|(Unlimited))$")
RANGE = re.compile(
    r"^\((?:i|ii|iii)\) (\d+) kV system: (\d+) kV to (\d+) kV "
    r"\(([\d.]+) p\.u\. – ([\d.]+) p\.u\.\)$"
)
LABEL = re.compile(r"^([\d.]+), (\d+)%$")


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


def text_of(lines, doc):
    return "\n".join(t for d, kind, _, t in lines if d == doc and kind == "P")


def printed_rows(lines):
    """The rows of Table CC.7.4.2.1 as (printed, low, high, seconds)."""
    rows = []
    for doc, kind, _, text in lines:
        match = ROW.match(text) if doc == "gc18" and kind == "P" else None
        if not match:
            continue
        low, high = float(match.group(1)), float(match.group(2))
        if match.group(5):
            seconds = CONTINUOUS
        else:
            seconds = float(match.group(3)) * (
                60.0 if match.group(4) == "minutes" else 1.0
            )
        rows.append((text[: text.rindex(" Hz") + 3], low, high, seconds))
    return rows


def check_table(lines):
    ok = True
    rows = printed_rows(lines)
    print(f"=== TABLE CC.7.4.2.1: {len(rows)} rows in the source, "
          f"{len(E.FREQUENCY_ROWS)} in the package ===")
    if list(rows) != list(E.FREQUENCY_ROWS):
        ok = False
        print("  MISMATCH  FREQUENCY_ROWS differs from the printed rows")
    for printed, low, high, want in rows:
        for probe in (low + EPS, high - EPS):
            got = E.FREQUENCY.minimum_time(probe)
            match = got == want
            ok = ok and match
            print(f"  {'OK ' if match else 'MISMATCH'}  {printed:<15} "
                  f"probe={probe:<10.6f} want={want} got={got}")
    for probe in (47.0 - EPS, 52.0 + EPS):
        got = E.FREQUENCY.minimum_time(probe)
        match = got is NOT_REQUIRED
        ok = ok and match
        print(f"  {'OK ' if match else 'MISMATCH'}  outside the table      "
              f"probe={probe:<10.6f} want=None got={got}")
    match = (E.FREQUENCY.continuous_low, E.FREQUENCY.continuous_high) == (
        49.0, 51.0)
    ok = ok and match
    print(f"  {'OK ' if match else 'MISMATCH'}  continuous range 49 to 51 Hz, "
          "the row printed Unlimited")
    print("  NOTE neighbouring rows share an end. The package gives a shared "
          "end to the row nearer 50 Hz, which is a reading and is carried as "
          "an open question.")
    return ok


def check_ranges(lines):
    print("\n=== CC.7.4.2.2 CONTINUOUS VOLTAGE RANGES ===")
    found = {}
    for doc, kind, _, text in lines:
        match = RANGE.match(text) if doc == "gc18" and kind == "P" else None
        if match:
            kv = int(match.group(1))
            found[kv] = (
                (float(match.group(2)), float(match.group(3))),
                (float(match.group(4)), float(match.group(5))),
                (match.group(4), match.group(5)),
            )
    ok = set(found) == set(E.CONTINUOUS_RANGE_PU) == {110, 220, 400}
    if not ok:
        print(f"  MISMATCH  systems in the source {sorted(found)}")
    profiles = {110: E.FRT_110, 220: E.FRT_220, 400: E.FRT_400}
    for kv, (kv_range, pu_range, printed) in sorted(found.items()):
        in_package = (E.CONTINUOUS_RANGE_KV.get(kv) == kv_range
                      and E.CONTINUOUS_RANGE_PU.get(kv) == pu_range)
        profile = profiles.get(kv)
        on_profile = profile is not None and (
            profile.continuous_low, profile.continuous_high) == pu_range
        agree = True
        for volts, pu_text in zip(kv_range, printed, strict=True):
            places = len(pu_text.split(".")[1]) if "." in pu_text else 0
            agree = agree and abs(volts / kv - float(pu_text)) <= (
                0.5 * 10 ** -places + 1e-12)
        match = in_package and on_profile and agree
        ok = ok and match
        print(f"  {'OK ' if match else 'MISMATCH'}  {kv} kV: {kv_range[0]:g} to "
              f"{kv_range[1]:g} kV, {pu_range[0]:g} to {pu_range[1]:g} pu; "
              f"package={in_package} curve={on_profile} kV_agrees_with_pu={agree}")
    return ok


def curve_from_labels(labels):
    """The floor the labels draw: flat from the start at the first label's
    level, then up to each higher level at its time."""
    corners = []
    for label in labels:
        match = LABEL.match(label)
        if not match:
            return None
        corners.append((float(match.group(1)), int(match.group(2)) / 100.0))
    points = [(0.0, corners[0][1])]
    for t, level in corners:
        if level > points[-1][1]:
            points.append((t, level))
    return tuple(points)


def figure_labels(lines):
    for doc, kind, _, text in lines:
        if doc == "gc18" and kind == "F" and text.startswith(
                "Figure CC.7.4.3.2 labels: "):
            return tuple(text.split(": ", 1)[1].split(" | "))
    return ()


def check_curve(lines):
    labels = figure_labels(lines)
    points = curve_from_labels(labels)
    print(f"\n=== FIGURE CC.7.4.3.2: labels {list(labels)} ===")
    ok = labels == E.FRT_LABELS and points == E.FRT_POINTS
    print(f"  {'OK ' if ok else 'MISMATCH'}  labels draw {points}, package has "
          f"{E.FRT_POINTS}")
    for profile in (E.FRT_110, E.FRT_220, E.FRT_400):
        same = profile.points == points and profile.ramped_from == float("inf")
        ok = ok and same
        print(f"  {'OK ' if same else 'MISMATCH'}  {profile.name}: steps, no ramp")
    for t, want in ((0.0, 0.0), (0.149, 0.0), (0.15, 0.50), (0.449, 0.50),
                    (0.45, 0.90), (2.0, 0.90)):
        got = E.FRT_110.floor_at(t)
        match = abs(got - want) < 1e-12
        ok = ok and match
        print(f"  {'OK ' if match else 'MISMATCH'}  floor at {t:.3f} s: "
              f"want {want:.2f} pu, got {got:.2f} pu")
    return ok


CLAIMS = [
    (E.GRID_CODE_VERSION, 18, "EirGrid Grid Code Version 18", "gc18", "title"),
    (E.GRID_CODE_ISSUED.strftime("%d/%m/%Y"), "27/10/2026",
     "Issue Date: 27/10/2026", "gc18", "title"),
    (E.RECOVERY_FRACTION, 0.90,
     "should return to at least 90% of its prefault Active Power Demand",
     "gc18", "CC.7.4.3.2"),
    (E.RECOVERY_SECONDS, 0.5,
     "within 500 ms of the Transmission System Voltage", "gc18", "CC.7.4.3.2"),
    (E.RECOVERY_VOLTAGE_PU, 0.90,
     "recovering to 90% of the nominal Voltage", "gc18", "CC.7.4.3.2"),
    (E.ROCOF_HZ_PER_SECOND, 1.0, "up to and including 1Hz per second",
     "gc18", "CC.7.4.3.1"),
    (E.ROCOF_WINDOW_SECONDS, 0.5,
     "as measured over a rolling 500 milliseconds period", "gc18", "CC.7.4.3.1"),
    (E.MPID345_DECISION, "CRU2026145", "Reference: CRU2026145", "cru", "title"),
    (E.MPID345_DECISION_PUBLISHED.strftime("%d/%m/%Y"), "22/09/2026",
     "Date Published: 22/09/2026", "cru", "title"),
    (E.MPID345_WEEKS_TO_EFFECT, 5,
     "will come into effect five weeks from the date of this Decision", "cru",
     "Exec. Summary"),
    (E.GUIDE_PREFAULT_PU[0], 0.9,
     "Testing for Demand Facility at Prefault Voltage 0.9 pu", "guide",
     "Table 11"),
    (E.GUIDE_PREFAULT_PU[1], 1.118,
     "Testing for Demand Facility at Prefault Voltage 1.118 pu", "guide",
     "Table 12"),
]


def check_constants(lines):
    ok = True
    print("\n=== CONSTANTS ===")
    for actual, expected, quote, doc, clause in CLAIMS:
        in_code = actual == expected
        in_src = quote in text_of(lines, doc)
        ok = ok and in_code and in_src
        print(f"  {'OK ' if in_code and in_src else 'FAIL'}  {doc:<6}"
              f"{clause:<14} value={actual!s:<12} quote_found={in_src}")
        if not in_src:
            print(f"        MISSING QUOTE: {quote!r}")
    effective = E.MPID345_DECISION_PUBLISHED + timedelta(
        weeks=E.MPID345_WEEKS_TO_EFFECT)
    match = effective == E.MPID345_EFFECTIVE
    ok = ok and match
    print(f"  {'OK ' if match else 'FAIL'}  cru   effect         "
          f"value={E.MPID345_EFFECTIVE!s:<12} five weeks from "
          f"{E.MPID345_DECISION_PUBLISHED}")
    guide = text_of(lines, "guide")
    for test, depth, seconds in E.GUIDE_THREE_PHASE_FAULTS:
        printed = f"{test} 3Φ {depth:.2f} {round(seconds * 1000)}"
        found = printed in guide
        ok = ok and found
        print(f"  {'OK ' if found else 'FAIL'}  guide Table 11       "
              f"row={printed!r} quote_found={found}")
    return ok


def check_codes():
    """The three codes are built from the values above, and say what they
    leave out."""
    print("\n=== THE THREE EIRGRID CODES ===")
    ok = True
    for key, code, profile in (("eirgrid-110", EIRGRID_110, E.FRT_110),
                               ("eirgrid-220", EIRGRID_220, E.FRT_220),
                               ("eirgrid-400", EIRGRID_400, E.FRT_400)):
        recovery = [(p.seconds, p.fraction) for p in code.recovery]
        checks = {
            "listed": CODES.get(key) is code,
            "curve": code.voltage is profile,
            "frequency": code.frequency is E.FREQUENCY,
            "recovery": recovery == [(E.RECOVERY_SECONDS, E.RECOVERY_FRACTION)],
            "recovery voltage": code.recovery_voltage_pu == E.RECOVERY_VOLTAGE_PU,
            "no current ceiling": code.current_limit_pu is None,
            "no keep consuming": code.keep_consuming_above_pu is None
            and not code.frequency_keep_consuming,
            "RoCoF out of scope": "CC.7.4.3.1" in dict(code.out_of_scope),
            "clauses": code.clause("envelope", "") == "CC.7.4.3.2, Figure "
            "CC.7.4.3.2" and code.clause("power recovery", "") == "CC.7.4.3.2",
        }
        good = all(checks.values())
        ok = ok and good
        bad = [name for name, passed in checks.items() if not passed]
        print(f"  {'OK ' if good else 'MISMATCH'}  {key}"
              + (f"  wrong: {', '.join(bad)}" if bad else ""))
    return ok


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
    ok = check_table(lines) and ok
    ok = check_ranges(lines) and ok
    ok = check_curve(lines) and ok
    ok = check_constants(lines) and ok
    ok = check_codes() and ok
    i = 0
    while "--pdf" in argv[i:]:
        i = argv.index("--pdf", i)
        if len(argv) < i + 3:
            print("\nusage: --pdf DOCUMENT FILE, where DOCUMENT is one of "
                  + ", ".join(DOCS))
            return 2
        doc, pdf = argv[i + 1], argv[i + 2]
        if doc not in DOCS:
            print(f"\nunknown document {doc!r}: choose from {', '.join(DOCS)}")
            return 2
        ok = check_pdf(lines, doc, pdf) and ok
        i += 3
    print("\nALL EIRGRID ROWS, RANGES, CURVE CORNERS AND CONSTANTS MATCH" if ok
          else "\n*** EIRGRID MISMATCH ***")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
