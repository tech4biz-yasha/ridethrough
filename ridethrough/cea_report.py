"""Write an event graded against the CEA regulations as text, as Markdown
or as one printable HTML page.

The three say the same thing. Text is for a terminal, Markdown for a
repository or an issue, and HTML for printing or saving as a PDF from a
browser, laid out for a sheet of A4. None of them needs anything beyond
the standard library. The look is the one `event_report.py` gives a
PRC-029-2 report.
"""

from __future__ import annotations

import textwrap
from html import escape

from .cea_event import CeaReport
from .event_report import (
    _STYLE,
    FOOT,
    _html_table,
    _table,
    tally,
)

NOT_GRADED = "Not graded"
LEGEND = ("Cannot be judged means this record does not settle the sub-clause. "
          "Not tested means this event did not call on it.")
REACTIVE = "Reactive power, shown and not graded"
_COLUMNS = ("What", "When", "Measured", "Change from before")
_A4 = _STYLE.replace("size: letter", "size: A4")


def outcome_line(report: CeaReport) -> str:
    """How many sub-clauses came out each way, or that nothing was graded."""
    return tally(report) if report.graded else NOT_GRADED.lower()


# ----------------------------------------------------------------------- text

def as_text(report: CeaReport, width: int = 78) -> str:
    out = [report.name, "=" * min(len(report.name), width), ""]
    out += textwrap.wrap(f"Graded against {report.standard}.", width)
    out += textwrap.wrap(f"{report.plant}.", width)
    out += ["", f"Outcome: {outcome_line(report)}."]

    def wrapped(label: str, words: str) -> None:
        if words:
            out.extend(textwrap.wrap(words, width, initial_indent=f"    {label} ",
                                     subsequent_indent=" " * (5 + len(label))))

    def pairs(title: str, items) -> None:
        if items:
            out.extend(["", title])
            for label, value in items:
                out.extend(textwrap.wrap(f"{label}: {value}", width,
                                         initial_indent="  ",
                                         subsequent_indent="    "))

    if report.graded:
        out += textwrap.wrap(LEGEND, width) + ["", "Sub-clause by sub-clause"]
        for found in report.findings:
            out.append(f"  {found.clause}: {found.title}. "
                       f"{found.outcome.upper()}.")
            wrapped("Record:", found.measured)
            wrapped("Note:", found.note)
            wrapped("Rule:", found.rule)
        out += ["", REACTIVE]
        for what, when, value, change in report.reactive:
            line = f"{what}, {when}: {value}" if when else f"{what}: {value}"
            if change:
                line += f". Change from before: {change}"
            out.extend(textwrap.wrap(line + ".", width, initial_indent="  ",
                                     subsequent_indent="    "))
        out.extend(textwrap.wrap(report.reactive_note, width,
                                 initial_indent="  ", subsequent_indent="  "))
    else:
        out += [""] + textwrap.wrap(report.why_not, width)
    pairs("Stated by whoever ran this", report.stated)
    pairs("Measured from the record", (*report.described, *report.measured))
    out += ["", "Read this with care"]
    for caution in report.cautions:
        out.extend(textwrap.wrap(caution, width, initial_indent="  - ",
                                 subsequent_indent="    "))
    out += ["", FOOT]
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------- Markdown

def as_markdown(report: CeaReport) -> str:
    out = [f"# {report.name}", "",
           f"Graded against {report.standard}. {report.plant}.", ""]
    if report.graded:
        out += [f"**Outcome: {tally(report)}.** {LEGEND}", "",
                "## Sub-clause by sub-clause", ""]
        out += _table(
            ("Sub-clause", "Outcome", "What the record shows", "Note", "Rule"),
            [(f"{f.clause}: {f.title}", f.outcome, f.measured, f.note, f.rule)
             for f in report.findings])
        out += ["", f"## {REACTIVE}", ""]
        if report.reactive:
            out += _table(_COLUMNS, report.reactive) + [""]
        out += [report.reactive_note]
    else:
        out += [f"**Outcome: {NOT_GRADED.lower()}.** {report.why_not}"]
    out += ["", "## Stated by whoever ran this", ""]
    out += _table(("What", "Value"), report.stated)
    out += ["", "## Measured from the record", ""]
    out += _table(("What", "Value"), (*report.described, *report.measured))
    out += ["", "## Read this with care", ""]
    out += [f"- {caution}" for caution in report.cautions]
    out += ["", FOOT]
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------- HTML

def as_html(report: CeaReport) -> str:
    """One self-contained page, laid out to print on one sheet of A4."""
    pairs = lambda items: [(escape(a), escape(b)) for a, b in items]  # noqa: E731
    parts = [
        "<!DOCTYPE html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        f"<title>{escape(report.name)}</title>", f"<style>{_A4}</style>",
        "</head>", "<body>", f"<h1>{escape(report.name)}</h1>",
        f'<p class="sub">Graded against {escape(report.standard)}. '
        f"{escape(report.plant)}.</p>",
    ]
    if report.graded:
        clauses = []
        for f in report.findings:
            shows = escape(f.measured)
            if f.note:
                shows += f" {escape(f.note)}"
            shows += f'<div class="rule">{escape(f.rule)}</div>'
            clauses.append((f"<b>{escape(f.clause)}</b> {escape(f.title)}",
                            escape(f.outcome), shows))
        parts += [
            f'<p class="tally"><b>Outcome: {escape(tally(report))}.</b> '
            f"{escape(LEGEND)}</p>",
            "<h2>Sub-clause by sub-clause</h2>",
            _html_table(("Sub-clause", "Outcome", "What the record shows"),
                        clauses, 1),
            f"<h2>{escape(REACTIVE)}</h2>",
        ]
        if report.reactive:
            parts.append('<div class="small">' + _html_table(
                _COLUMNS, [tuple(escape(x) for x in row)
                           for row in report.reactive]) + "</div>")
        parts.append(f'<p class="small">{escape(report.reactive_note)}</p>')
    else:
        parts += [
            f'<p class="tally"><b>Outcome: {NOT_GRADED.lower()}.</b> '
            f"{escape(report.why_not)}</p>",
        ]
    parts += [
        '<div class="cols small">', "<section>",
        "<h2>Stated by whoever ran this</h2>",
        _html_table(("What", "Value"), pairs(report.stated)),
        "</section>", "<section>", "<h2>Measured from the record</h2>",
        _html_table(("What", "Value"),
                    pairs((*report.described, *report.measured))),
        "</section>", "</div>", "<h2>Read this with care</h2>",
        '<p class="small">' + escape(" ".join(report.cautions)) + "</p>",
        f'<p class="foot">{escape(FOOT)}</p>', "</body>", "</html>",
    ]
    return "\n".join(parts) + "\n"
