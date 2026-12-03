"""Check ridethrough/cea.py against the text of the CEA 2019 amendment.

    python validate/check_cea.py
    python validate/check_cea.py --pdf the-amendment.pdf

The first form parses the over voltage table and the axis labels of the
voltage dip curve out of validate/src_cea_2019.txt and asserts the package
holds the same rows and the same corners. It then asserts each constant
against a sentence quoted from the same file.

The second form also checks the extract itself: every "P" line of it must
be found on its page of the PDF you pass. It needs `pdftotext` from
poppler. The curve is a drawing, so its two "F" lines are checked by eye
and not by this script.
"""
import hashlib
import re
import subprocess
import sys
from datetime import date

sys.path.insert(0, ".")
from ridethrough import cea as C  # noqa: E402
from ridethrough.envelope import CONTINUOUS  # noqa: E402

SRC = "validate/src_cea_2019.txt"
EPS = 1e-6
TOP = re.compile(r"^([\d.]+) < V 0 Sec \(Instantaneous trip\)$")
MIDDLE = re.compile(r"^([\d.]+) > V > ?([\d.]+) ([\d.]+) Sec$")
BOTTOM = re.compile(r"^V ≤ ([\d.]+) Continuous$")


def source_lines(path=SRC):
    """(kind, page, text) for every line of the extract that is not a
    comment. Kind is "P" for text and "F" for a label read off a drawing."""
    out = []
    for line in open(path, encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        tag, text = line.rstrip("\n").split(": ", 1)
        out.append((tag[0], int(tag[1:]), text))
    return out


def printed_rows(lines):
    """The four rows of the over voltage table: (printed, probes, seconds).

    The probes sit just inside each row. Exactly 1.30 and 1.20 are left
    out, because the Gazette prints ">" on both sides of the middle rows.
    """
    rows = []
    for kind, _, text in lines:
        if kind != "P":
            continue
        top, middle, bottom = TOP.match(text), MIDDLE.match(text), BOTTOM.match(text)
        if top:
            x = float(top.group(1))
            rows.append((text[:text.index(" 0 Sec")], [x + EPS, 2.0 * x], 0.0))
        elif middle:
            high, low = float(middle.group(1)), float(middle.group(2))
            condition = text[:text.rindex(" ", 0, text.rindex(" Sec"))]
            rows.append((condition, [low + EPS, high - EPS],
                         float(middle.group(3))))
        elif bottom:
            x = float(bottom.group(1))
            rows.append((text[:text.index(" Continuous")], [0.0, x], CONTINUOUS))
    return rows


def check_table(lines):
    ok = True
    rows = printed_rows(lines)
    table = C.CEA_HVRT_TABLE
    print(f"=== OVER VOLTAGE TABLE, B2(7): {len(rows)} rows in the source, "
          f"{len(table.rows)} in the package ===")
    if len(rows) != len(table.rows):
        ok = False
        print("  MISMATCH  row count")
    if [r[0] for r in rows] != [r.printed for r in table.rows]:
        ok = False
        print("  MISMATCH  printed conditions differ")
    for condition, probes, want in rows:
        for probe in probes:
            row = table.row_for(probe)
            match = row.minimum_time == want and row.printed == condition
            ok = ok and match
            print(f"  {'OK ' if match else 'MISMATCH'}  {condition:<16} "
                  f"probe={probe:<9.6f} want={want} got={row.minimum_time}")
    for edge in (1.30, 1.20):
        print(f"  NOTE the Gazette puts exactly {edge:.2f} pu in no row. The "
              f'package keeps it in "{table.row_for(edge).printed}", as the '
              "clarification of 6 January 2023 does.")
    return ok


def labels(lines, axis):
    for kind, _, text in lines:
        if kind == "F" and text.startswith(axis + ":"):
            return text.split(": ", 1)[1].split()
    return []


def check_curve(lines):
    """The corners are the axis labels, met in the order the line is drawn:
    flat at the lowest level to the second time, then up to each level."""
    curve = C.CEA_LVRT_CURVE
    levels = labels(lines, "VT/Vn")
    times = labels(lines, "Time (mS)")
    print(f"\n=== VOLTAGE DIP CURVE, B2(3): labels {levels} and {times} ===")
    ok = len(levels) == 3 and len(times) == 4
    if ok:
        low, middle, high = sorted(float(x) for x in levels)
        t = sorted(int(x) / 1000.0 for x in times)
        want = ((t[0], low), (t[1], low), (t[2], middle), (t[3], high))
        ok = (curve.corners == want
              and list(curve.printed_pu) == levels
              and [str(x) for x in curve.printed_ms] == times)
        for corner, wanted in zip(curve.corners, want, strict=False):
            match = corner == wanted
            print(f"  {'OK ' if match else 'MISMATCH'}  corner at "
                  f"{wanted[0] * 1000:g} ms: want {wanted[1]:.2f} pu, "
                  f"got {corner[1]:.2f} pu at {corner[0] * 1000:g} ms")
    if not ok:
        print("  MISMATCH  the corners are not the printed labels")
    return ok


CLAIMS = [
    (C.CEA_MIN_KV, 33.0, "to the Grid at voltage level 33 kV and above",
     "reg. 2"),
    (C.CEA_OPERATING_HZ, (47.5, 52.0),
     "operating in the frequency range 47.5 to 52 Hz", "B2(2)"),
    (C.CEA_RATED_OUTPUT_HZ, (49.5, 50.5),
     "rated output in the frequency range of 49.5 Hz to 50.5 Hz", "B2(2)"),
    (C.CEA_POWER_RESTORED_SHARE, 0.90,
     "restored to at least 90% of the pre-fault level", "B2(3)"),
    (C.CEA_POWER_RESTORED_SECONDS, 1.0,
     "within 1 sec of restoration of voltage", "B2(3)"),
    (C.CEA_2019_NOTIFIED, date(2019, 2, 6),
     "New Delhi, the 6th February, 2019.", "notification"),
    (C.CEA_2019_PUBLISHED, date(2019, 2, 8),
     "NEW DELHI, FRIDAY, FEBRUARY 8, 2019", "Gazette"),
    (C.CEA_2019_PUBLISHED, date(2019, 2, 8),
     "shall come into force on the date of their publication in the Official "
     "Gazette", "reg. 1(2)"),
    (C.CEA_2019_GRACE_MONTHS, 6,
     "commissioned within six months of such commencement", "B3"),
    (C.CEA_B1_ONLY_PLANTS, (C.STORAGE,),
     "energy storage systems shall comply, only with the requirements "
     "specified under clause B1", "Part II, B"),
    (C.CEA_B2_PLANTS, (C.WIND, C.INVERTER, C.HYBRID),
     "wind generating stations, generating stations using inverters, wind - "
     "solar photo voltaic hybrid systems", "Part II, B"),
]


def check_constants(lines):
    text = "\n".join(t for kind, _, t in lines if kind == "P")
    ok = True
    print("\n=== CONSTANTS ===")
    for actual, expected, quote, clause in CLAIMS:
        in_code = actual == expected
        in_src = quote in text
        ok = ok and in_code and in_src
        print(f"  {'OK ' if in_code and in_src else 'FAIL'}  {clause:<13} "
              f"value={actual!s:<26} quote_found={in_src}")
        if not in_src:
            print(f"        MISSING QUOTE: {quote!r}")
    published = C.CEA_2019_PUBLISHED
    until = published.replace(month=published.month + C.CEA_2019_GRACE_MONTHS)
    match = until == C.CEA_2019_OLDER_RULES_UNTIL
    print(f"  {'OK ' if match else 'FAIL'}  {'B3':<13} "
          f"value={C.CEA_2019_OLDER_RULES_UNTIL!s:<26} six months from "
          f"{published}")
    return ok and match


def missing_from(lines, pages):
    """Text lines of the extract not found on their stated page."""
    return [(page, text) for kind, page, text in lines
            if kind == "P" and (page > len(pages) or text not in pages[page - 1])]


def check_pdf(lines, pdf):
    raw = subprocess.run(["pdftotext", "-layout", pdf, "-"],
                         capture_output=True, text=True, check=True).stdout
    pages = [re.sub(r"\s+", " ", page).strip() for page in raw.split("\f")]
    sha = hashlib.sha256(open(pdf, "rb").read()).hexdigest()
    recorded = re.search(r"sha256 ([0-9a-f]{64})",
                         open(SRC, encoding="utf-8").read()).group(1)
    print(f"\n=== EXTRACT AGAINST {pdf} ===")
    if sha == recorded:
        print("  OK   this is the file the extract was read from")
    else:
        print("  NOTE this is a different file from the one the extract was "
              "read from; its lines are still checked")
    text = [line for line in lines if line[0] == "P"]
    gone = missing_from(lines, pages)
    for page, words in gone:
        print(f"  FAIL page {page}: {words[:70]}")
    print(f"  {len(text) - len(gone)} of {len(text)} text lines found in the PDF")
    print(f"  {len(lines) - len(text)} lines are labels on the drawing, which "
          "has no text layer and is checked by eye")
    return not gone


def main(argv):
    lines = source_lines()
    ok = check_table(lines)
    ok = check_curve(lines) and ok
    ok = check_constants(lines) and ok
    if "--pdf" in argv:
        ok = check_pdf(lines, argv[argv.index("--pdf") + 1]) and ok
    print("\nALL CEA ROWS, CURVE CORNERS AND CONSTANTS MATCH" if ok
          else "\n*** CEA MISMATCH ***")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
