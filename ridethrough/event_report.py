"""Write a graded event as text, as Markdown or as one printable HTML page.

The three say the same thing. Text is for a terminal, Markdown for a
repository or an issue, and HTML for printing or saving as a PDF from a
browser. None of them needs anything beyond the standard library.
"""

from __future__ import annotations

import math
import textwrap
from html import escape

from .event import CANNOT_JUDGE, MET, NOT_MET, NOT_TESTED, Limit, Report

ORDER = (NOT_MET, CANNOT_JUDGE, MET, NOT_TESTED)
LEGEND = ("Cannot be judged means this record does not settle the clause. "
          "Not tested means this event did not call on it.")
FOOT = ("Made with ridethrough, an open source ride-through grader. "
        "github.com/tech4biz-yasha/ridethrough")


def tally(report: Report) -> str:
    """How many clauses came out each way, worst first."""
    parts = [f"{report.count(outcome)} {outcome}" for outcome in ORDER
             if report.count(outcome)]
    return ", ".join(parts)


def _window(row: Limit) -> str:
    if not row.allowed:
        return "no time allowed"
    if math.isinf(row.window):
        return "whole record"
    return f"any {row.window:g} s"


def _row_cells(row: Limit, unit: str) -> tuple[str, str, str, str, str]:
    allowed = f"{row.allowed:.2f} s" if row.allowed else "none"
    return (f"{row.row} {unit}", row.region or "", f"{row.measured:.3f} s",
            allowed, f"{row.beyond:.3f} s")


ROW_HEADS = ("Row", "Region", "Most time in the row", "Allowed",
             "All time past the threshold")


def _used(rows) -> list[Limit]:
    """Rows the voltage or frequency actually spent time in or beyond."""
    return [row for row in rows if row.measured or row.beyond]


# ----------------------------------------------------------------------- text

def as_text(report: Report, width: int = 78) -> str:
    out = [report.name, "=" * min(len(report.name), width), ""]
    out += textwrap.wrap(f"Graded against {report.standard}.", width)
    out += [f"{report.table}.", "", f"Outcome: {tally(report)}."]
    out += textwrap.wrap(LEGEND, width) + [""]

    def wrapped(label: str, words: str) -> None:
        if words:
            out.extend(textwrap.wrap(words, width, initial_indent=f"    {label} ",
                                     subsequent_indent=" " * (5 + len(label))))

    out.append("Clause by clause")
    for found in report.findings:
        out.append(f"  {found.clause}: {found.title}. {found.outcome.upper()}.")
        wrapped("Record:", found.measured)
        wrapped("Note:", found.note)
        wrapped("Rule:", found.rule)
    out += ["", "Conditions in R1 that lift the requirement"]
    for one in report.conditions:
        out.append(f"  {one.name}. Applies: {one.applies}.")
        wrapped("Record:", one.measured)
        wrapped("Note:", one.note)
    for title, rows, unit in (
            ("Time in each voltage row", report.voltage_rows, "pu"),
            ("Time in each frequency row", report.frequency_rows, "Hz")):
        used = _used(rows)
        if not used:
            continue
        out += ["", title]
        for row in used:
            name, region, most, allowed, beyond = _row_cells(row, unit)
            out.append(f"  {name:<22} {most} of {allowed} in {_window(row)}; "
                       f"{beyond} past the threshold")
    for title, pairs in (("Stated by whoever ran this", report.stated),
                         ("Measured from the record",
                          (*report.described, *report.measured))):
        out += ["", title]
        for label, value in pairs:
            out.extend(textwrap.wrap(f"{label}: {value}", width,
                                     initial_indent="  ",
                                     subsequent_indent="    "))
    out += ["", "Read this with care"]
    for caution in report.cautions:
        out.extend(textwrap.wrap(caution, width, initial_indent="  - ",
                                 subsequent_indent="    "))
    out += ["", FOOT]
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------- Markdown

def _cell(words: str) -> str:
    return words.replace("|", "\\|").replace("\n", " ")


def _table(heads, rows) -> list[str]:
    out = ["| " + " | ".join(heads) + " |",
           "| " + " | ".join("---" for _ in heads) + " |"]
    out += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return out


def as_markdown(report: Report) -> str:
    out = [f"# {report.name}", "",
           f"Graded against {report.standard}. {report.table}.", "",
           f"**Outcome: {tally(report)}.** {LEGEND}", "",
           "## Clause by clause", ""]
    out += _table(
        ("Clause", "Outcome", "What the record shows", "Note", "Rule"),
        [(f"{f.clause}: {f.title}", f.outcome, f.measured, f.note, f.rule)
         for f in report.findings])
    out += ["", "## Conditions in R1 that lift the requirement", ""]
    out += _table(("Condition", "Applies", "What the record shows", "Note"),
                  [(c.name, c.applies, c.measured, c.note)
                   for c in report.conditions])
    for title, rows, unit in (
            ("Time in each voltage row", report.voltage_rows, "pu"),
            ("Time in each frequency row", report.frequency_rows, "Hz")):
        used = _used(rows)
        if used:
            out += ["", f"## {title}", ""]
            out += _table((*ROW_HEADS, "Counted over"),
                          [(*_row_cells(row, unit), _window(row))
                           for row in used])
    out += ["", "## Stated by whoever ran this", ""]
    out += _table(("What", "Value"), report.stated)
    out += ["", "## Measured from the record", ""]
    out += _table(("What", "Value"), (*report.described, *report.measured))
    out += ["", "## Read this with care", ""]
    out += [f"- {caution}" for caution in report.cautions]
    out += ["", FOOT]
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------- HTML

_STYLE = """
@page { size: letter; margin: 10mm 11mm; }
* { box-sizing: border-box; }
body { font: 7.9pt/1.22 Helvetica, Arial, sans-serif; color: #111;
       margin: 0 auto; max-width: 190mm; }
h1 { font-size: 13pt; margin: 0 0 0.8mm; }
h2 { font-size: 7.9pt; margin: 2.2mm 0 0.6mm; text-transform: uppercase;
     letter-spacing: 0.04em; }
p { margin: 0 0 0.8mm; }
.sub { color: #444; }
.tally b { font-weight: bold; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; vertical-align: top; padding: 0.5mm 1.6mm 0.5mm 0;
         border-top: 0.2mm solid #999; }
th { font-weight: bold; border-top: 0.4mm solid #111; }
tr:last-child td { border-bottom: 0.2mm solid #999; }
td.outcome { font-weight: bold; white-space: nowrap; }
td.clause { width: 37mm; }
.rule { color: #555; font-size: 6.9pt; }
.small { font-size: 7.3pt; }
.cols { display: flex; gap: 5mm; }
.cols > section { flex: 1; min-width: 0; }
.foot { color: #555; margin-top: 2mm; font-size: 7pt; }
@media screen { body { padding: 10mm 6mm; } }
""".strip()


def _html_table(heads, rows, outcome_column: int | None = None) -> str:
    out = ["<table>", "<tr>" + "".join(f"<th>{escape(h)}</th>" for h in heads)
           + "</tr>"]
    for row in rows:
        cells = []
        for i, cell in enumerate(row):
            marked = ' class="outcome"' if i == outcome_column else (
                ' class="clause"' if outcome_column == 1 and i == 0 else "")
            cells.append(f"<td{marked}>{cell}</td>")
        out.append("<tr>" + "".join(cells) + "</tr>")
    out.append("</table>")
    return "\n".join(out)


def as_html(report: Report) -> str:
    """One self-contained page, laid out to print on one sheet of Letter."""
    clauses = []
    for f in report.findings:
        shows = escape(f.measured)
        if f.note:
            shows += f" {escape(f.note)}"
        shows += f'<div class="rule">{escape(f.rule)}</div>'
        clauses.append((f"<b>{escape(f.clause)}</b> {escape(f.title)}",
                        escape(f.outcome), shows))
    conditions = [(escape(c.name), escape(c.applies),
                   escape(f"{c.measured} {c.note}".strip()))
                  for c in report.conditions]
    bands = []
    for rows, unit in ((report.voltage_rows, "pu"), (report.frequency_rows, "Hz")):
        for row in _used(rows):
            name, region, most, allowed, beyond = _row_cells(row, unit)
            bands.append((escape(name), f"{most} of {allowed}",
                          escape(_window(row)), beyond))
    pairs = lambda items: [(escape(a), escape(b)) for a, b in items]  # noqa: E731
    parts = [
        "<!DOCTYPE html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        f"<title>{escape(report.name)}</title>", f"<style>{_STYLE}</style>",
        "</head>", "<body>", f"<h1>{escape(report.name)}</h1>",
        f'<p class="sub">Graded against {escape(report.standard)}. '
        f"{escape(report.table)}.</p>",
        f'<p class="tally"><b>Outcome: {escape(tally(report))}.</b> '
        f"{escape(LEGEND)}</p>",
        "<h2>Clause by clause</h2>",
        _html_table(("Clause", "Outcome", "What the record shows"), clauses, 1),
        '<div class="cols small">', "<section>",
        "<h2>Conditions in R1 that lift the requirement</h2>",
        _html_table(("Condition", "Applies", "What the record shows"),
                    conditions, 1),
        "<h2>Stated by whoever ran this</h2>",
        _html_table(("What", "Value"), pairs(report.stated)),
        "</section>", "<section>", "<h2>Time in each row of the tables</h2>",
        _html_table(("Row", "Most time in the row", "Counted over",
                     "All time past the threshold"), bands)
        if bands else "<p>Voltage and frequency stayed in their continuous "
                      "rows.</p>",
        "<h2>Measured from the record</h2>",
        _html_table(("What", "Value"),
                    pairs((*report.described, *report.measured))),
        "</section>", "</div>", "<h2>Read this with care</h2>",
        '<p class="small">' + escape(" ".join(report.cautions)) + "</p>",
        f'<p class="foot">{escape(FOOT)}</p>', "</body>", "</html>",
    ]
    return "\n".join(parts) + "\n"
