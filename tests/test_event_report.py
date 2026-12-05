"""The report in its three forms, the event command and the example."""

import importlib.util
import json
import re
from pathlib import Path

import pytest

from ridethrough import event as ev
from ridethrough import event_report as out
from ridethrough import recording as rec
from ridethrough.cli import main
from ridethrough.event import CANNOT_JUDGE, MET, NOT_MET, NOT_TESTED

ROOT = Path(__file__).resolve().parent.parent
VOLTS = ("VA", "VB", "VC")
AMPS = ("IA", "IB", "IC")


def report(megawatts=((0.0, 100.0), (0.3, 45.0), (0.38, 0.0)), **facts):
    record = rec.synthetic_recording(
        sample_rate=1920.0, duration=2.5, nominal_frequency=60.0,
        nominal_kv=230.0, megawatts=list(megawatts),
        voltage_pu=[(0.0, 1.0), (0.3, 0.45), (0.5, 1.0)], name="MADE-UP")
    quantities = ev.measure(record, voltages=VOLTS, currents=AMPS,
                            nominal_kv=230.0, basis=rec.PHASE_TO_NEUTRAL,
                            frequency_cycles=6)
    settings = dict(name="Made-up plant <230 kV> & co", rocof_period=0.1,
                    table=ev.TABLES["other"], angle_period=0.05,
                    power_tolerance=0.05, no_current_below=0.05)
    settings.update(facts)
    return ev.grade_event(quantities, ev.Facts(**settings))


def test_the_tally_puts_the_worst_first_and_leaves_out_what_did_not_occur():
    stopped = report()
    assert out.tally(stopped) == (
        "3 not met, 1 cannot be judged, 1 met, 3 not tested")
    rode = report(megawatts=((0.0, 100.0), (0.3, 45.0), (0.5, 100.0)))
    assert out.tally(rode) == "1 cannot be judged, 4 met, 3 not tested"
    assert stopped.count(NOT_MET) + stopped.count(CANNOT_JUDGE) + stopped.count(
        MET) + stopped.count(NOT_TESTED) == len(stopped.findings) == 8


def test_the_text_report_says_everything_once():
    made = report()
    text = out.as_text(made)
    assert text.startswith("Made-up plant <230 kV> & co\n===")
    assert "Outcome: 3 not met, 1 cannot be judged, 1 met, 3 not tested." in text
    for found in made.findings:
        assert f"  {found.clause}: {found.title}. {found.outcome.upper()}." in text
    for one in made.conditions:
        assert f"  {one.name}. Applies: {one.applies}." in text
    assert "Time in each voltage row" in text
    assert "< 0.50 pu" in text
    assert "1.20 s in any 10 s" in text
    assert "Time in each frequency row" not in text
    assert "Stated by whoever ran this" in text
    assert "Measured from the record" in text
    assert "It is not a compliance" in text
    assert text.count("R2.5 (page 4)") == 1
    assert max(len(line) for line in text.splitlines()) <= 100
    assert text.endswith(out.FOOT + "\n")


def test_the_markdown_report_is_tables():
    made = report()
    text = out.as_markdown(made)
    assert text.startswith("# Made-up plant <230 kV> & co\n")
    assert "| Clause | Outcome | What the record shows | Note | Rule |" in text
    assert "| R1: Voltage ride-through | not met |" in text
    assert "| non-fault switching | no |" in text
    assert "| < 0.50 pu | mandatory operation region |" in text
    assert "any 10 s |" in text
    rows = [line for line in text.splitlines()
            if re.match(r"\| R\d[^|]*: ", line)]
    assert len(rows) == len(made.findings)
    for line in text.splitlines():
        if line.startswith("|"):
            assert line.endswith("|")


def test_the_html_report_is_one_file_that_needs_nothing_else():
    made = report()
    page = out.as_html(made)
    assert page.startswith("<!DOCTYPE html>")
    assert "<title>Made-up plant &lt;230 kV&gt; &amp; co</title>" in page
    assert "<h1>Made-up plant &lt;230 kV&gt; &amp; co</h1>" in page
    assert "&lt; 0.50 pu" in page
    assert "< 0.50 pu" not in page
    assert "size: letter" in page
    for tag in ("<script", "<link", "<img", "src=", "href=", "@import", "url("):
        assert tag not in page
    assert page.count("<table>") == page.count("</table>") == 5
    assert page.count('<td class="outcome">') == len(made.findings) + len(
        made.conditions)
    for found in made.findings:
        assert f"<b>{found.clause}</b>" in page
    assert not re.search(r"<td[^>]*>\s*</td>", page)


def test_a_quiet_record_still_prints(tmp_path):
    record = rec.synthetic_recording(
        sample_rate=1920.0, duration=1.0, nominal_frequency=60.0,
        nominal_kv=230.0, voltage_pu=[(0.0, 1.0)], megawatts=[(0.0, 50.0)])
    quantities = ev.measure(record, voltages=VOLTS, currents=AMPS,
                            nominal_kv=230.0, basis=rec.PHASE_TO_NEUTRAL,
                            frequency_cycles=6)
    quiet = ev.grade_event(quantities, ev.Facts("quiet", ev.TABLES["wind"]))
    assert out.tally(quiet) == "8 not tested"
    assert "Time in each voltage row" not in out.as_text(quiet)
    assert "stayed in their continuous rows" in out.as_html(quiet)
    assert out.as_html(quiet).count("<table>") == 4
    assert "## Time in each voltage row" not in out.as_markdown(quiet)


# ------------------------------------------------------------- the command

def files(folder, megawatts):
    record = rec.synthetic_recording(
        sample_rate=1920.0, duration=2.5, nominal_frequency=60.0,
        nominal_kv=230.0, megawatts=megawatts,
        voltage_pu=[(0.0, 1.0), (0.3, 0.45), (0.5, 1.0)])
    rec.write_comtrade(record, folder / "event.cfg")
    path = folder / "event.json"
    path.write_text(json.dumps({
        "name": "made up", "table": "other", "nominal_kv": 230.0,
        "basis": "phase-to-neutral", "record": {"comtrade": "event.cfg"},
        "voltages": list(VOLTS), "currents": list(AMPS), "frequency_cycles": 6,
        "rocof_period_seconds": 0.1, "power_tolerance_percent": 5,
        "no_current_below_percent": 5}), encoding="utf-8")
    return path


def test_the_event_command_exits_0_when_nothing_is_not_met(tmp_path, capsys):
    path = files(tmp_path, [(0.0, 100.0), (0.3, 45.0), (0.5, 100.0)])
    assert main(["event", str(path)]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("made up\n")
    assert "R1: Voltage ride-through. MET." in printed


def test_the_event_command_exits_1_when_a_clause_is_not_met(tmp_path, capsys):
    path = files(tmp_path, [(0.0, 100.0), (0.3, 45.0), (0.38, 0.0)])
    page, notes = tmp_path / "report.html", tmp_path / "report.md"
    code = main(["event", str(path), "--html", str(page), "--markdown",
                 str(notes)])
    assert code == 1
    assert "R1: Voltage ride-through. NOT MET." in capsys.readouterr().out
    assert page.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    assert notes.read_text(encoding="utf-8").startswith("# made up\n")


def test_the_event_command_can_print_json(tmp_path, capsys):
    path = files(tmp_path, [(0.0, 100.0), (0.3, 45.0), (0.38, 0.0)])
    assert main(["event", str(path), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["event"] == "made up"
    assert [f["clause"] for f in data["findings"]][:2] == ["R1", "R2.1.1"]
    assert data["findings"][0]["outcome"] == "not met"
    assert len(data["conditions"]) == 4
    assert data["measured"]["Lowest phase voltage"] == "0.450 pu"
    assert data["stated"]["Conditions claimed"] == "none"


def test_the_event_command_exits_3_on_an_error(tmp_path, capsys):
    assert main(["event", str(tmp_path / "missing.json")]) == 3
    assert capsys.readouterr().err.startswith("error: ")
    path = files(tmp_path, [(0.0, 100.0)])
    path.write_text(path.read_text().replace('"other"', '"solar"'))
    assert main(["event", str(path)]) == 3
    assert "Table 1" in capsys.readouterr().err
    path.write_text("{not json")
    assert main(["event", str(path)]) == 3


# ------------------------------------------------------------- the example

def example():
    spec = importlib.util.spec_from_file_location(
        "recorded_events", ROOT / "examples" / "recorded_events.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_example_writes_two_events_and_grades_them(tmp_path, capsys):
    module = example()
    assert module.main([str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    assert "Made-up solar plant, 230 kV: rides through" in printed
    assert "Outcome: 1 cannot be judged, 4 met, 3 not tested." in printed
    assert "Made-up solar plant, 230 kV: stops in the sag" in printed
    assert "Outcome: 3 not met, 1 cannot be judged, 1 met, 3 not tested." in (
        printed)
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "rides_through.cfg", "rides_through.dat", "rides_through.json",
        "stops_in_the_sag.cfg", "stops_in_the_sag.dat", "stops_in_the_sag.json"]
    rode = ev.grade_event(*ev.load_event(tmp_path / "rides_through.json"))
    assert rode.finding("R1").outcome == MET
    assert rode.finding("R2.5").outcome == MET
    assert "< 0.50 pu, 0.191 s against 1.200 s" in rode.finding("R1").measured
    stopped = ev.grade_event(*ev.load_event(tmp_path / "stops_in_the_sag.json"))
    assert stopped.finding("R1").outcome == NOT_MET
    assert stopped.finding("R2.5").outcome == NOT_MET
    assert stopped.finding("R2.1.1").outcome == NOT_MET
    assert main(["event", str(tmp_path / "stops_in_the_sag.json")]) == 1


def test_the_example_leaves_nothing_behind_without_a_folder(capsys):
    assert example().main([]) == 0
    printed = capsys.readouterr().out
    assert "The files are in" not in printed
    assert printed.rstrip().endswith(
        "Last report: 3 not met, 1 cannot be judged, 1 met, 3 not tested.")


@pytest.mark.parametrize("name", ["rides_through", "stops_in_the_sag"])
def test_the_example_events_are_what_its_docstring_says(name):
    module = example()
    assert module.SAG == [(0.0, 1.0), (0.30, 0.45), (0.50, 1.0)]
    assert module.EVENTS[name]["megawatts"][0] == (0.0, 100.0)
    assert module.describe("x", name)["nominal_kv"] == 230.0
    assert module.describe("x", name)["table"] == "other"


# ---------------------------------------------------------------- the docs

PAGE = (ROOT / "docs" / "EVENTS.md").read_text(encoding="utf-8")


def test_the_report_shown_in_the_docs_is_what_the_example_prints(capsys):
    assert example().main([]) == 0
    printed = capsys.readouterr().out
    shown = next(block for block in re.findall(r"```\n(.*?)```", PAGE, flags=re.S)
                 if block.startswith("Outcome:"))
    assert shown in printed.split("stops in the sag")[1]


def test_the_docs_list_every_key_of_an_event_file_and_no_other():
    rows = re.findall(r"^\| `([a-z_]+)` \| (yes|no) \|", PAGE, flags=re.M)
    assert {key for key, _ in rows} == ev._KEYS
    assert {key for key, needed in rows if needed == "yes"} == set(ev._NEEDED)
    assert len(rows) == 19


def test_the_docs_number_the_readings_without_a_gap():
    section = PAGE.split("## The readings")[1].split("## What this does not do")[0]
    numbers = [int(n) for n in re.findall(r"^(\d+)\. ", section, flags=re.M)]
    assert numbers == list(range(1, 30))


def test_the_docs_number_what_the_tool_does_not_do_without_a_gap():
    section = PAGE.split("## What this does not do")[1].split("## Checking")[0]
    numbers = [int(n) for n in re.findall(r"^(\d+)\. ", section, flags=re.M)]
    assert numbers == list(range(1, 11))


def test_the_docs_name_the_four_outcomes_the_code_uses():
    for outcome in ev.OUTCOMES:
        assert f"| {outcome} |" in PAGE
    for name in ev.EXCEPTIONS:
        assert f'`"{name}"`' in PAGE
