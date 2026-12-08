"""Command line entry point.

    ridethrough grade run.json
    ridethrough simulate ups-battery --depth 0.65 --duration 0.4
    ridethrough sweep
    ridethrough event event.json --html report.html

`grade` is the default, so `ridethrough run.json` still works.

Exit codes, so this can sit in a pipeline:

    0  rides through
    1  trips
    2  not required (the disturbance fell outside the envelope)
    3  error (the run tested nothing, or the input is malformed)

`event` grades a generator's recorded event against NERC PRC-029-2 and
uses three of them: 0 when no clause came out not met, 1 when at least one
did, and 3 for an error.

An event file that says `"standard": "cea-2019"` is graded against the
Indian CEA connectivity regulations instead. That adds 2, for a plant the
2019 amendment does not cover or this version does not grade.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
from pathlib import Path

from . import __version__, cea_report
from .archetypes import ARCHETYPES
from .cea_event import grade_cea_event, is_cea_event, load_cea_event
from .codes import CODES, ERCOT, with_directed_recovery
from .event import NOT_MET, grade_event, load_event
from .event_report import as_html, as_markdown, as_text
from .facility import (
    dominion_july_2024,
    rectangular_sag,
    repeated_sags,
    sag_series,
    sag_series_end,
    simulate,
)
from .grade import (
    ERROR,
    NOT_REQUIRED,
    RIDES_THROUGH,
    TRIPS,
    Check,
    Result,
    Trace,
    grade,
)
from .spec import facility_from_file

EXIT_CODES = {RIDES_THROUGH: 0, TRIPS: 1, NOT_REQUIRED: 2, ERROR: 3}
MARKS = {True: "pass", False: "FAIL", None: "n/a "}
SUBCOMMANDS = {
    "grade",
    "simulate",
    "sweep",
    "repeated",
    "codes",
    "run",
    "check",
    "reclosing",
    "event",
}

# The sweep points are derived from whichever envelope is in play, not
# chosen by hand. Each one is a flat sag held for exactly as long as that
# code allows at that depth, which is the worst case it actually requires.


def _size_rules_out(code, rated_power_w: float) -> Result | None:
    """A not required result where `code` states a size below which its
    ride-through part does not apply and the facility is below it, or None.

    Only the commands that build a facility know its size, so only they
    make this check. `grade` on a run file does not.
    """
    if code.applies_from_mw is None:
        return None
    megawatts = rated_power_w / 1e6
    if megawatts >= code.applies_from_mw:
        return None
    result = Result(verdict=NOT_REQUIRED, required=None, code=code.name)
    result.checks.append(
        Check(
            "applies",
            None,
            f"{code.name} applies its ride-through requirements from "
            f"{code.applies_from_mw:g} MW at the point of interconnection, "
            f"and this facility is {megawatts:g} MW, so nothing is graded",
            clause=code.clause("applies", ""),
        )
    )
    return result


# The test series starts where a single sag does.
SERIES_START_S = 0.5


def _series_gap(code) -> float:
    """The nominal voltage after each dip of a code's test series: its
    longest recovery time and the series' margin beyond it."""
    return (
        max(point.seconds for point in code.recovery)
        + code.dip_series.gap_beyond_recovery_seconds
    )


def _series_described(code) -> dict:
    """The test series of a code's `dip_series`, for a JSON report."""
    return {
        "dips": [
            {"depth_pu": d, "duration_s": t} for d, t in code.dip_series.test
        ],
        "gap_s": _series_gap(code),
        "start_s": SERIES_START_S,
    }


def _series_text(code) -> str:
    """The test series of a code's `dip_series`, in one line."""
    counts: dict[tuple[float, float], int] = {}
    for dip in code.dip_series.test:
        counts[dip] = counts.get(dip, 0) + 1
    parts = [f"{n} to {d:.2f} pu for {t:g} s" for (d, t), n in counts.items()]
    shapes = parts[0] if len(parts) == 1 else (
        ", ".join(parts[:-1]) + " and " + parts[-1]
    )
    return (
        f"{len(code.dip_series.test)} dips with {_series_gap(code):g} s at "
        f"nominal voltage after each: {shapes}"
    )


def _series_cell(facility, code) -> dict:
    """Run a code's test series of dips on a facility and grade it."""
    test, gap = code.dip_series.test, _series_gap(code)
    traces = simulate(
        facility,
        sag_series(test, gap, SERIES_START_S),
        duration_s=sag_series_end(test, gap, SERIES_START_S) + 5.0,
    )
    result = grade(
        traces.voltage,
        traces.connected,
        traces.active_power,
        traces.current,
        traces.pre_disturbance_power,
        traces.max_normal_current,
        code=code,
        pre_disturbance_cooling_power=traces.pre_disturbance_cooling_power,
        cooling_tripped=traces.cooling_tripped,
        transfer_scheme=traces.transfer_scheme,
    )
    return {
        "verdict": result.verdict,
        "trip_driver": result.trip_driver,
        "model_trip_driver": traces.trip_driver,
        "model_trip_time_s": traces.trip_time,
    }


def _trace(raw: dict, name: str) -> Trace:
    try:
        return Trace(times=raw[name]["times"], values=raw[name]["values"])
    except KeyError as exc:
        raise ValueError(f"run file is missing {name}: {exc}") from exc


def _grade_dict(raw: dict, code=ERCOT):
    return grade(
        code=code,
        voltage=_trace(raw, "voltage"),
        connected=_trace(raw, "connected"),
        active_power=_trace(raw, "active_power"),
        current=_trace(raw, "current"),
        pre_disturbance_power=raw["pre_disturbance_power"],
        max_normal_current=raw["max_normal_current"],
        pre_disturbance_cooling_power=raw.get("pre_disturbance_cooling_power", 0.0),
        cooling_tripped=bool(raw.get("cooling_tripped", False)),
        transfer_scheme=bool(raw.get("transfer_scheme", False)),
    )


def _payload(name, result, model_driver=None, model_time=None) -> dict:
    return {
        "run": name,
        "verdict": result.verdict,
        "trip_driver": result.trip_driver,
        "model_trip_driver": model_driver,
        "model_trip_time": model_time,
        "checks": [
            {
                "name": c.name,
                "passed": c.passed,
                "detail": c.detail,
                "margin": c.margin,
            }
            for c in result.checks
        ],
    }


def _print(payload) -> None:
    print(f"run:     {payload['run']}")
    print(f"verdict: {payload['verdict']}")
    if payload.get("trip_driver"):
        print(f"driver:  {payload['trip_driver']}")
    if payload.get("model_trip_driver"):
        when = payload.get("model_trip_time")
        when_text = f" at {when * 1000:.0f} ms" if when is not None else ""
        print(f"physics: {payload['model_trip_driver']}{when_text}")
    for c in payload["checks"]:
        print(f"  [{MARKS[c['passed']]}] {c['name']}: {c['detail']}")


def cmd_grade(args) -> int:
    try:
        with args.run.open() as handle:
            raw = json.load(handle)
        result = _grade_dict(raw, CODES[args.code])
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CODES[ERROR]

    payload = _payload(raw.get("name", args.run.stem), result)
    print(json.dumps(payload, indent=2)) if args.json else _print(payload)
    return EXIT_CODES[result.verdict]


def cmd_simulate(args) -> int:
    if args.archetype not in ARCHETYPES:
        print(
            f"error: unknown archetype {args.archetype!r}. "
            f"choose from {', '.join(sorted(ARCHETYPES))}",
            file=sys.stderr,
        )
        return EXIT_CODES[ERROR]

    facility = ARCHETYPES[args.archetype](args.rated_power)
    traces = simulate(
        facility,
        rectangular_sag(args.depth, args.duration, args.start),
        duration_s=args.total,
    )
    code = CODES[args.code]
    skipped = _size_rules_out(code, facility.rated_power_w)
    result = skipped or grade(
        traces.voltage,
        traces.connected,
        traces.active_power,
        traces.current,
        traces.pre_disturbance_power,
        traces.max_normal_current,
        code=code,
        pre_disturbance_cooling_power=traces.pre_disturbance_cooling_power,
        cooling_tripped=traces.cooling_tripped,
        transfer_scheme=traces.transfer_scheme,
    )
    name = (
        f"{facility.name}, sag to {args.depth:.2f} pu "
        f"for {args.duration * 1000:.0f} ms, against {code.name}"
    )
    payload = (
        _payload(name, result)
        if skipped
        else _payload(name, result, traces.trip_driver, traces.trip_time)
    )

    if args.out:
        run_dict = traces.as_run(name)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(run_dict, indent=2))

    print(json.dumps(payload, indent=2)) if args.json else _print(payload)
    return EXIT_CODES[result.verdict]


def cmd_sweep(args) -> int:
    code = CODES[args.code]
    corners = code.voltage.corner_points()
    names = sorted(ARCHETYPES)
    rows = {}
    skipped = None
    for key in names:
        facility = ARCHETYPES[key](args.rated_power)
        skipped = _size_rules_out(code, facility.rated_power_w)
        cells = []
        for depth, duration in corners:
            if skipped:
                cells.append(
                    {
                        "depth_pu": depth,
                        "duration_s": duration,
                        "verdict": skipped.verdict,
                        "trip_driver": None,
                        "model_trip_driver": None,
                        "model_trip_time_s": None,
                    }
                )
                continue
            traces = simulate(
                facility,
                rectangular_sag(depth, duration, 0.5),
                duration_s=max(5.0, duration + 3.0),
            )
            result = grade(
                traces.voltage,
                traces.connected,
                traces.active_power,
                traces.current,
                traces.pre_disturbance_power,
                traces.max_normal_current,
                code=code,
                pre_disturbance_cooling_power=traces.pre_disturbance_cooling_power,
                cooling_tripped=traces.cooling_tripped,
                transfer_scheme=traces.transfer_scheme,
            )
            cells.append(
                {
                    "depth_pu": depth,
                    "duration_s": duration,
                    "verdict": result.verdict,
                    "trip_driver": result.trip_driver,
                    "model_trip_driver": traces.trip_driver,
                    "model_trip_time_s": traces.trip_time,
                }
            )
        rows[key] = {"facility": facility.name, "cells": cells}
        if code.dip_series is not None:
            rows[key]["series"] = (
                {
                    "verdict": skipped.verdict,
                    "trip_driver": None,
                    "model_trip_driver": None,
                    "model_trip_time_s": None,
                }
                if skipped
                else _series_cell(facility, code)
            )

    table = {
        "code": code.name,
        "envelope": code.voltage.name,
        "source": code.source,
        "points": [{"depth_pu": d, "duration_s": t} for d, t in corners],
        "rows": rows,
        "note": (
            "Modelled, not measured. Archetypes are configurations, not sites."
        ),
    }
    if code.dip_series is not None:
        table["series"] = _series_described(code)
    if skipped:
        table["not_applicable"] = skipped.checks[0].detail

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(table, indent=2))

    if args.json:
        print(json.dumps(table, indent=2))
        return 0

    short = {RIDES_THROUGH: "pass", TRIPS: "TRIP", NOT_REQUIRED: "n/r", ERROR: "err"}
    labels = [f"{d:.2f}/{t:g}s" for d, t in corners]
    if code.dip_series is not None:
        labels.append("series")
    widths = [max(len(label), 6) for label in labels]
    header = "  ".join(
        f"{label:>{width}s}" for label, width in zip(labels, widths, strict=True)
    )
    print(f"code: {code.name}")
    print(f"{'archetype':24s}  {header}")
    print("-" * (24 + 2 + len(header)))
    for key in names:
        cells = rows[key]["cells"] + (
            [rows[key]["series"]] if "series" in rows[key] else []
        )
        line = "  ".join(
            f"{short[c['verdict']]:>{width}s}"
            for c, width in zip(cells, widths, strict=True)
        )
        print(f"{key:24s}  {line}")
    print()
    if code.dip_series is not None:
        print(f"series: {_series_text(code)}")
        print()
    if skipped:
        print(skipped.checks[0].detail)
        print()
    print(
        f"Modelled, not measured. Each point is the longest sag {code.name} "
        f"allows at that depth."
    )
    return 0


def cmd_repeated(args) -> int:
    """A train of sags, which is the northern Virginia failure mode."""
    code = CODES[args.code]
    facility = ARCHETYPES[args.archetype](args.rated_power)
    span = args.start + args.count * args.interval + 5.0
    traces = simulate(
        facility,
        repeated_sags(args.depth, args.duration, args.count, args.interval, args.start),
        duration_s=span,
    )
    skipped = _size_rules_out(code, facility.rated_power_w)
    result = skipped or grade(
        traces.voltage,
        traces.connected,
        traces.active_power,
        traces.current,
        traces.pre_disturbance_power,
        traces.max_normal_current,
        code=code,
        pre_disturbance_cooling_power=traces.pre_disturbance_cooling_power,
        cooling_tripped=traces.cooling_tripped,
        transfer_scheme=traces.transfer_scheme,
    )
    name = (
        f"{facility.name}, {args.count} sags to {args.depth:.2f} pu of "
        f"{args.duration * 1000:.0f} ms every {args.interval:g} s, "
        f"against {code.name}"
    )
    payload = (
        _payload(name, result)
        if skipped
        else _payload(name, result, traces.trip_driver, traces.trip_time)
    )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(traces.as_run(name), indent=2))
    print(json.dumps(payload, indent=2)) if args.json else _print(payload)
    return EXIT_CODES[result.verdict]


def cmd_reclosing(args) -> int:
    """Every archetype against a published reclosing pattern."""
    code = CODES[args.code]
    profile = dominion_july_2024(args.depth, args.duration)
    print("pattern: 10 July 2024 Dominion event as reported to ERCOT LLWG")
    print(f"         {args.depth:.3f} pu for {args.duration * 1000:.0f} ms, "
          f"six sags, reclosing at 20 s and 80 s")
    print(f"code:    {code.name}")
    print()
    worst = 0
    for key in sorted(ARCHETYPES):
        facility = ARCHETYPES[key](args.rated_power)
        skipped = _size_rules_out(code, facility.rated_power_w)
        if skipped:
            print(f"  {key:24s} {skipped.verdict:14s} {skipped.checks[0].detail}")
            worst = max(worst, EXIT_CODES[skipped.verdict])
            continue
        traces = simulate(facility, profile, duration_s=120.0)
        result = grade(
            traces.voltage,
            traces.connected,
            traces.active_power,
            traces.current,
            traces.pre_disturbance_power,
            traces.max_normal_current,
            code=code,
        )
        when = f"at {traces.trip_time:.1f} s" if traces.trip_time else ""
        physics = f"   {traces.trip_driver} {when}" if traces.trip_driver else ""
        print(f"  {key:24s} {result.verdict:14s} "
              f"{result.trip_driver or '':18s}{physics}")
        worst = max(worst, EXIT_CODES[result.verdict])
    print()
    print("Modelled, not measured. The sag magnitude, duration, count and")
    print("reclosing delays are published. The individual sag timestamps are")
    print("not, so their placement is ours. Nothing here reproduces the")
    print("behaviour of any named facility.")
    return worst


def cmd_codes(args) -> int:
    for key, code in CODES.items():
        print(f"{key}")
        print(f"  {code.name}")
        print(f"  envelope: {code.voltage.name}")
        limit = (
            f"{code.current_limit_pu:.2f} x normal"
            if code.current_limit_pu is not None
            else "none set"
            + (", blocking permitted" if code.current_blocking_allowed else "")
        )
        print(f"  current ceiling: {limit}")
        points = ", ".join(
            f"{p.fraction:.0%} in {p.seconds:g} s" for p in code.recovery
        )
        print(f"  recovery: {points}")
        print(f"  source: {code.source}")
        print()
    return 0


def cmd_check(args) -> int:
    """Grade one facility description against every corner of a code, and
    against its test series of dips where it has one."""
    try:
        facility = facility_from_file(args.facility)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CODES[ERROR]

    code = CODES[args.code]
    if facility.directed_recovery_s is not None:
        try:
            code = with_directed_recovery(code, facility.directed_recovery_s)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_CODES[ERROR]
    skipped = _size_rules_out(code, facility.rated_power_w)
    corners = () if skipped else code.voltage.corner_points()
    cells = []
    worst = NOT_REQUIRED if skipped else RIDES_THROUGH
    for depth, duration in corners:
        traces = simulate(
            facility,
            rectangular_sag(depth, duration, 0.5),
            duration_s=max(5.0, duration + 3.0),
        )
        result = grade(
            traces.voltage,
            traces.connected,
            traces.active_power,
            traces.current,
            traces.pre_disturbance_power,
            traces.max_normal_current,
            code=code,
        )
        cells.append(
            {
                "depth_pu": depth,
                "duration_s": duration,
                "verdict": result.verdict,
                "trip_driver": result.trip_driver,
                "model_trip_driver": traces.trip_driver,
                "model_trip_time_s": traces.trip_time,
            }
        )
        if result.verdict == TRIPS:
            worst = TRIPS
    series_cell = None
    if code.dip_series is not None and not skipped:
        series_cell = _series_cell(facility, code)
        if series_cell["verdict"] == TRIPS:
            worst = TRIPS

    report = {
        "facility": facility.name,
        "code": code.name,
        "source": code.source,
        "verdict": worst,
        "cells": cells,
        "note": "Modelled from the description supplied. Not a measurement.",
    }
    if series_cell is not None:
        report["series"] = {
            **_series_described(code),
            **series_cell,
        }
    if skipped:
        report["not_applicable"] = skipped.checks[0].detail
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2))
    if args.json:
        print(json.dumps(report, indent=2))
        return EXIT_CODES[worst]

    print(f"facility: {facility.name}")
    print(f"code:     {code.name}")
    print()
    if skipped:
        print(f"  {skipped.checks[0].detail}")
        print()
    for cell in cells:
        mark = "pass" if cell["verdict"] == RIDES_THROUGH else cell["verdict"]
        held = f"{cell['duration_s']:g} s"
        line = f"  {cell['depth_pu']:.2f} pu held {held:>7s}   {mark:<13s}"
        if cell["model_trip_driver"]:
            line += f"   {cell['model_trip_driver']}"
        print(line)
    if series_cell is not None:
        mark = (
            "pass" if series_cell["verdict"] == RIDES_THROUGH
            else series_cell["verdict"]
        )
        label = f"series of {len(code.dip_series.test)} dips"
        line = f"  {label:20s}   {mark:<13s}"
        if series_cell["model_trip_driver"]:
            line += f"   {series_cell['model_trip_driver']}"
        print(line)
        print(f"    {_series_text(code)}")
    print()
    print(f"overall: {worst}")
    return EXIT_CODES[worst]


def cmd_run(args) -> int:
    """Everything, in one command. Writes a scorecard per code."""
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    summary = {}
    for key in sorted(CODES):
        sweep_args = argparse.Namespace(
            code=key,
            rated_power=args.rated_power,
            out=out / f"scorecard-{key}.json",
            json=False,
        )
        cmd_sweep(sweep_args)
        print()
        summary[key] = str(sweep_args.out)
    (out / "index.json").write_text(
        json.dumps(
            {
                "generated_by": f"ridethrough {__version__}",
                "scorecards": summary,
                "note": (
                    "Modelled, not measured. Archetypes are configurations, "
                    "not sites."
                ),
            },
            indent=2,
        )
    )
    print(f"wrote {len(summary)} scorecards and an index to {out}/")
    return 0


def _asks_for_cea(path: Path) -> bool:
    """Whether an event file asks to be graded against the CEA regulations.
    A file that cannot be read is left for the caller to report."""
    try:
        return is_cea_event(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return False


def _cmd_cea_event(args) -> int:
    """Grade one recorded generator event against the CEA regulations."""
    try:
        quantities, facts = load_cea_event(args.event)
        report = grade_cea_event(quantities, facts)
    except (OSError, ValueError, KeyError, TypeError,
            json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CODES[ERROR]
    for target, write in ((args.markdown, cea_report.as_markdown),
                          (args.html, cea_report.as_html)):
        if target is not None:
            target.write_text(write(report), encoding="utf-8")
    if args.json:
        print(json.dumps({
            "event": report.name,
            "standard": report.standard,
            "plant": report.plant,
            "graded": report.graded,
            "why_not": report.why_not,
            "findings": [vars(found) for found in report.findings],
            "stated": dict(report.stated),
            "measured": dict((*report.described, *report.measured)),
        }, indent=2))
    else:
        print(cea_report.as_text(report), end="")
    if not report.graded:
        return EXIT_CODES[NOT_REQUIRED]
    return 1 if report.count(NOT_MET) else 0


def cmd_event(args) -> int:
    """Grade one recorded generator event against NERC PRC-029-2, or
    against the CEA regulations when the event file asks for them."""
    if _asks_for_cea(args.event):
        return _cmd_cea_event(args)
    try:
        quantities, facts = load_event(args.event)
        report = grade_event(quantities, facts)
    except (OSError, ValueError, KeyError, TypeError,
            json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CODES[ERROR]
    for target, write in ((args.markdown, as_markdown), (args.html, as_html)):
        if target is not None:
            target.write_text(write(report), encoding="utf-8")
    if args.json:
        print(json.dumps({
            "event": report.name,
            "standard": report.standard,
            "table": report.table,
            "findings": [vars(found) for found in report.findings],
            "conditions": [vars(one) for one in report.conditions],
            "stated": dict(report.stated),
            "measured": dict((*report.described, *report.measured)),
        }, indent=2))
    else:
        print(as_text(report), end="")
    return 1 if report.count(NOT_MET) else 0


def main(argv: list[str] | None = None) -> int:
    # Piping into head or less closes the pipe early. Restore the default
    # handler so that ends the process quietly instead of raising a
    # traceback at the reader.
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)

    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in SUBCOMMANDS and not argv[0].startswith("-"):
        argv.insert(0, "grade")

    parser = argparse.ArgumentParser(
        prog="ridethrough",
        description="Grade data centre ride-through claims against a grid code.",
    )
    subs = parser.add_subparsers(dest="command", required=True)

    p_grade = subs.add_parser("grade", help="grade a run described in JSON")
    p_grade.add_argument("run", type=Path)
    p_grade.add_argument("--json", action="store_true")
    p_grade.add_argument("--code", choices=sorted(CODES), default="ercot")
    p_grade.set_defaults(func=cmd_grade)

    p_sim = subs.add_parser("simulate", help="model a facility and grade it")
    p_sim.add_argument("archetype", choices=sorted(ARCHETYPES))
    p_sim.add_argument("--depth", type=float, default=0.65, help="sag depth in pu")
    p_sim.add_argument("--duration", type=float, default=0.4, help="seconds")
    p_sim.add_argument("--start", type=float, default=0.5)
    p_sim.add_argument("--total", type=float, default=5.0)
    p_sim.add_argument("--rated-power", type=float, default=50e6, help="watts")
    p_sim.add_argument("--out", type=Path, help="write the run file here")
    p_sim.add_argument("--json", action="store_true")
    p_sim.add_argument("--code", choices=sorted(CODES), default="ercot")
    p_sim.set_defaults(func=cmd_simulate)

    p_sweep = subs.add_parser(
        "sweep", help="every archetype against the ERCOT band corners"
    )
    p_sweep.add_argument("--rated-power", type=float, default=50e6)
    p_sweep.add_argument("--out", type=Path, help="write the table here")
    p_sweep.add_argument("--json", action="store_true")
    p_sweep.add_argument("--code", choices=sorted(CODES), default="ercot")
    p_sweep.set_defaults(func=cmd_sweep)

    p_rep = subs.add_parser(
        "repeated", help="a train of sags, the northern Virginia failure mode"
    )
    p_rep.add_argument("archetype", choices=sorted(ARCHETYPES))
    p_rep.add_argument("--depth", type=float, default=0.30)
    p_rep.add_argument("--duration", type=float, default=0.06)
    p_rep.add_argument("--count", type=int, default=6)
    p_rep.add_argument("--interval", type=float, default=13.0)
    p_rep.add_argument("--start", type=float, default=0.5)
    p_rep.add_argument("--rated-power", type=float, default=50e6)
    p_rep.add_argument("--out", type=Path)
    p_rep.add_argument("--json", action="store_true")
    p_rep.add_argument("--code", choices=sorted(CODES), default="ercot")
    p_rep.set_defaults(func=cmd_repeated)

    p_codes = subs.add_parser("codes", help="show the codes and their values")
    p_codes.set_defaults(func=cmd_codes)

    p_rec = subs.add_parser(
        "reclosing", help="every archetype against a published reclosing pattern"
    )
    p_rec.add_argument("--depth", type=float, default=0.683)
    p_rec.add_argument("--duration", type=float, default=0.075)
    p_rec.add_argument("--rated-power", type=float, default=50e6)
    p_rec.add_argument("--code", choices=sorted(CODES), default="ercot")
    p_rec.set_defaults(func=cmd_reclosing)

    p_check = subs.add_parser(
        "check", help="grade your own facility, described in JSON"
    )
    p_check.add_argument("facility", type=Path)
    p_check.add_argument("--code", choices=sorted(CODES), default="ercot")
    p_check.add_argument("--out", type=Path)
    p_check.add_argument("--json", action="store_true")
    p_check.set_defaults(func=cmd_check)

    p_event = subs.add_parser(
        "event",
        help="grade a generator's recorded event against NERC PRC-029-2, "
             "or against the CEA regulations when the file asks for them",
    )
    p_event.add_argument("event", type=Path,
                         help="the event description, in JSON")
    p_event.add_argument("--markdown", type=Path, metavar="FILE",
                         help="also write the report as Markdown")
    p_event.add_argument("--html", type=Path, metavar="FILE",
                         help="also write the report as one printable page")
    p_event.add_argument("--json", action="store_true")
    p_event.set_defaults(func=cmd_event)

    p_run = subs.add_parser(
        "run", help="every archetype against every code, in one command"
    )
    p_run.add_argument("--rated-power", type=float, default=50e6)
    p_run.add_argument("--out", type=Path, default=Path("results"))
    p_run.set_defaults(func=cmd_run)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
