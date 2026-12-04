"""The CEA report in its three forms, the event command and the example."""

import importlib.util
import json
import re
from datetime import date
from html import escape
from pathlib import Path

import pytest

from ridethrough import cea, event_report
from ridethrough import cea_event as ce
from ridethrough import cea_report as out
from ridethrough import event as ev
from ridethrough import recording as rec
from ridethrough.cli import main
from ridethrough.event import MET, NOT_MET, NOT_TESTED

ROOT = Path(__file__).resolve().parent.parent
VOLTS = ("VA", "VB", "VC")
AMPS = ("IA", "IB", "IC")
LATE = ((0.0, 100.0), (0.3, 40.0), (0.55, 60.0), (2.15, 100.0))
IN_TIME = ((0.0, 100.0), (0.3, 40.0), (0.55, 100.0))


def report(megawatts=LATE, **facts):
    record = rec.synthetic_recording(
        sample_rate=4000.0, duration=11.0, nominal_frequency=50.0,
        nominal_kv=220.0, megawatts=list(megawatts),
        voltage_pu=[(0.0, 1.0), (0.3, 0.4), (0.55, 1.0)], name="MADE-UP")
    quantities = ev.measure(record, voltages=VOLTS, currents=AMPS,
                            nominal_kv=220.0, basis=rec.PHASE_TO_NEUTRAL,
                            frequency_cycles=6)
    settings = dict(name="Made-up plant <220 kV> & co", plant="inverter",
                    commissioned=date(2022, 3, 1), nominal_kv=220.0,
                    no_current_below=0.05, voltage_restored=0.90,
                    frequency_dead_band=0.03)
    settings.update(facts)
    return ce.grade_cea_event(quantities, ce.CeaFacts(**settings))


@pytest.fixture(scope="module")
def graded():
    return report()


@pytest.fixture(scope="module")
def older():
    return report(commissioned=date(2019, 1, 1))


def flat(words):
    return " ".join(words.split())


# ------------------------------------------------------------ the three forms

def test_the_outcome_line(graded, older):
    assert [f.outcome for f in graded.findings] == [
        NOT_TESTED, MET, NOT_MET, NOT_TESTED]
    assert out.outcome_line(graded) == "1 not met, 1 met, 2 not tested"
    assert out.outcome_line(older) == "not graded"


def test_text_says_what_was_graded_and_how_it_came_out(graded):
    text = out.as_text(graded)
    lines = text.split("\n")
    assert lines[0] == "Made-up plant <220 kV> & co"
    assert lines[1] == "=" * len(lines[0])
    assert "Outcome: 1 not met, 1 met, 2 not tested." in lines
    assert "Sub-clause by sub-clause" in lines
    assert "  B2(2): Operate from 47.5 to 52 Hz. NOT TESTED." in lines
    assert "  B2(3): Remain connected through a voltage dip. MET." in lines
    assert ("  B2(3) proviso: Active power restored after a voltage dip. "
            "NOT MET.") in lines
    assert "  B2(7): Remain connected through an over voltage. NOT TESTED." in (
        lines)
    for title in ("Stated by whoever ran this", "Measured from the record",
                  "Read this with care"):
        assert title in lines
    assert "Generating station using inverters, 220 kV, commissioned 1 March" in (
        flat(text))
    assert f"Graded against {cea.SOURCE}." in flat(text)
    assert text.rstrip().endswith(out.FOOT)
    assert max(len(line) for line in lines if line != out.FOOT) <= 78


def test_the_legend_speaks_of_sub_clauses(graded):
    for page in (out.as_text(graded), out.as_markdown(graded),
                 out.as_html(graded)):
        assert "does not settle the sub-clause" in " ".join(page.split())
    assert "settle the clause" not in out.as_text(graded)


def test_text_carries_every_finding_in_full(graded):
    said = flat(out.as_text(graded))
    for found in graded.findings:
        for words in (found.measured, found.note, found.rule):
            assert flat(words) in said
    for caution in graded.cautions:
        assert flat(caution) in said


def test_text_for_a_plant_that_is_not_graded(older):
    text = out.as_text(older)
    assert "Outcome: not graded." in text.split("\n")
    assert flat(older.why_not) in flat(text)
    assert "Sub-clause by sub-clause" not in text
    assert "Measured from the record" in text
    assert "Nothing was graded" in flat(text)


def test_markdown_has_one_row_for_each_sub_clause(graded):
    page = out.as_markdown(graded)
    assert page.startswith("# Made-up plant <220 kV> & co\n")
    assert "**Outcome: 1 not met, 1 met, 2 not tested.**" in page
    assert "| Sub-clause | Outcome | What the record shows | Note | Rule |" in page
    rows = [line for line in page.split("\n") if line.startswith("| B2(")]
    assert len(rows) == 4
    assert rows[2].startswith(
        "| B2(3) proviso: Active power restored after a voltage dip | not met |")
    for heading in ("## Sub-clause by sub-clause",
                    "## Stated by whoever ran this",
                    "## Measured from the record", "## Read this with care"):
        assert heading in page
    assert page.count("\n- ") == len(graded.cautions)
    for found in graded.findings:
        for words in (found.measured, found.note, found.rule):
            assert words in page


def test_markdown_for_a_plant_that_is_not_graded(older):
    page = out.as_markdown(older)
    assert "**Outcome: not graded.**" in page
    assert older.why_not in page
    assert "## Sub-clause by sub-clause" not in page
    assert not [line for line in page.split("\n") if line.startswith("| B2(")]


def test_html_is_one_page_laid_out_for_a4(graded):
    page = out.as_html(graded)
    assert page.startswith("<!DOCTYPE html>")
    assert "@page { size: A4;" in page
    assert "size: letter" not in page
    assert "<title>Made-up plant &lt;220 kV&gt; &amp; co</title>" in page
    assert "<h1>Made-up plant &lt;220 kV&gt; &amp; co</h1>" in page
    assert "<b>Outcome: 1 not met, 1 met, 2 not tested.</b>" in page
    for clause in ("B2(2)", "B2(3)", "B2(3) proviso", "B2(7)"):
        assert f"<b>{clause}</b>" in page
    assert page.count('<td class="outcome">') == 4
    assert '<td class="outcome">not met</td>' in page
    for found in graded.findings:
        for words in (found.measured, found.note, found.rule):
            assert escape(words) in page
    assert "http" not in page.replace("github.com", "")
    assert "<script" not in page
    for tag in ("table", "section", "div", "h2", "p"):
        assert page.count(f"<{tag}") == page.count(f"</{tag}>")


def test_html_for_a_plant_that_is_not_graded(older):
    page = out.as_html(older)
    assert "<b>Outcome: not graded.</b>" in page
    assert "Clause B3 (page 8)" in page
    assert "Sub-clause by sub-clause" not in page
    assert page.count('<td class="outcome">') == 0


def test_the_prc_029_2_report_still_prints_on_letter():
    assert "size: letter" in event_report._STYLE
    assert "size: A4" not in event_report._STYLE


# ------------------------------------------------------------- the command

def example():
    spec = importlib.util.spec_from_file_location(
        "cea_recorded_event", ROOT / "examples" / "cea_recorded_event.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def event(tmp_path):
    return example().build(tmp_path)


def rewrite(path, **changes):
    said = json.loads(path.read_text(encoding="utf-8"))
    said.update(changes)
    said = {key: value for key, value in said.items() if value is not None}
    path.write_text(json.dumps(said), encoding="utf-8")
    return path


def test_the_command_exits_with_1_when_a_sub_clause_is_not_met(event, capsys):
    assert main(["event", str(event)]) == 1
    printed = capsys.readouterr().out
    assert "Outcome: 1 not met, 1 met, 2 not tested." in printed
    assert "Graded against Central Electricity Authority" in printed
    assert "PRC-029-2" not in printed


def test_the_command_exits_with_0_when_nothing_is_not_met(event, tmp_path,
                                                          capsys):
    made = rec.synthetic_recording(
        sample_rate=4000.0, duration=11.0, nominal_frequency=50.0,
        nominal_kv=220.0, voltage_pu=[(0.0, 1.0), (0.3, 0.4), (0.55, 1.0)],
        megawatts=list(IN_TIME), name="MADE-UP")
    rec.write_comtrade(made, tmp_path / "restores_late.cfg")
    assert main(["event", str(event)]) == 0
    assert "Outcome: 2 met, 2 not tested." in capsys.readouterr().out


def test_the_command_exits_with_2_for_a_plant_that_is_not_graded(event, capsys):
    rewrite(event, commissioned="2019-01-01")
    assert main(["event", str(event)]) == 2
    printed = capsys.readouterr().out
    assert "Outcome: not graded." in printed
    assert "Clause B3 (page 8)" in " ".join(printed.split())


@pytest.mark.parametrize("change, words", [
    (dict(plant=None), "is missing"),
    (dict(record={"comtrade": "not_there.cfg"}), "not_there.cfg"),
    (dict(commissioned="last year"), "YYYY-MM-DD"),
    (dict(table="other"), "keys this tool does not know"),
])
def test_the_command_exits_with_3_on_an_error(event, capsys, change, words):
    rewrite(event, **change)
    assert main(["event", str(event)]) == 3
    assert words in capsys.readouterr().err


def test_the_command_writes_the_other_two_forms(event, tmp_path, capsys):
    page, tables = tmp_path / "report.html", tmp_path / "report.md"
    assert main(["event", str(event), "--html", str(page),
                 "--markdown", str(tables)]) == 1
    capsys.readouterr()
    assert "@page { size: A4;" in page.read_text(encoding="utf-8")
    assert tables.read_text(encoding="utf-8").startswith("# Made-up solar plant")


def test_the_command_prints_json(event, capsys):
    assert main(["event", str(event), "--json"]) == 1
    said = json.loads(capsys.readouterr().out)
    assert set(said) == {"event", "standard", "plant", "graded", "why_not",
                         "findings", "stated", "measured"}
    assert said["graded"] is True and said["why_not"] == ""
    assert [f["clause"] for f in said["findings"]] == [
        "B2(2)", "B2(3)", "B2(3) proviso", "B2(7)"]
    assert [f["outcome"] for f in said["findings"]] == [
        "not tested", "met", "not met", "not tested"]
    assert said["stated"]["Commissioned"] == "1 March 2022"


def test_the_command_prints_json_for_a_plant_that_is_not_graded(event, capsys):
    rewrite(event, plant="storage")
    assert main(["event", str(event), "--json"]) == 2
    said = json.loads(capsys.readouterr().out)
    assert said["graded"] is False
    assert said["findings"] == []
    assert "clause B1" in said["why_not"]


def test_an_event_file_without_the_standard_is_still_graded_against_prc_029_2(
        tmp_path, capsys):
    spec = importlib.util.spec_from_file_location(
        "recorded_events", ROOT / "examples" / "recorded_events.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    paths = module.build(tmp_path)
    assert main(["event", str(paths[0])]) == 0
    printed = capsys.readouterr().out
    assert "Graded against NERC Reliability Standard PRC-029-2" in " ".join(
        printed.split())
    assert "Sub-clause by sub-clause" not in printed


def test_another_standard_in_the_file_is_refused(event, capsys):
    rewrite(event, standard="prc-029-2")
    assert main(["event", str(event)]) == 3
    assert "keys this tool does not know" in capsys.readouterr().err


def test_a_file_that_cannot_be_read_is_an_error(tmp_path, capsys):
    assert main(["event", str(tmp_path / "nothing.json")]) == 3
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert main(["event", str(broken)]) == 3
    assert capsys.readouterr().err.count("error:") == 2


# -------------------------------------------------------------- the example

def test_the_example_writes_one_event_and_grades_it(tmp_path, capsys):
    module = example()
    assert module.main([str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    assert "Made-up solar plant, 220 kV: stays connected, restores late" in (
        printed)
    assert printed.rstrip().endswith("Outcome: 1 not met, 1 met, 2 not tested.")
    assert f"The files are in {tmp_path}/" in printed
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "restores_late.cfg", "restores_late.dat", "restores_late.json"]
    again = ce.grade_cea_event(*ce.load_cea_event(tmp_path / "restores_late.json"))
    assert again.finding("B2(3)").outcome == MET
    assert again.finding("B2(3) proviso").outcome == NOT_MET
    assert "It read 60.0 MW" in again.finding("B2(3) proviso").measured


def test_the_example_leaves_nothing_behind_without_a_folder(capsys):
    assert example().main([]) == 0
    assert "The files are in" not in capsys.readouterr().out


def test_the_example_event_is_what_its_docstring_says():
    module = example()
    said = module.describe()
    assert said["standard"] == "cea-2019"
    assert said["nominal_kv"] == 220.0
    assert said["plant"] == "inverter"
    assert said["commissioned"].startswith("2022-")
    assert module.DIP == [(0.0, 1.0), (0.30, 0.40), (0.55, 1.0)]
    assert module.DIP[2][0] - module.DIP[1][0] == pytest.approx(0.25)
    assert module.MEGAWATTS[0] == (0.0, 100.0)
    back_at = module.MEGAWATTS[-1][0]
    assert module.MEGAWATTS[-1][1] >= 90.0 > module.MEGAWATTS[-2][1]
    assert back_at - module.DIP[2][0] == pytest.approx(1.6)
    assert set(said) <= ce._KEYS


# ----------------------------------------------------------------- the docs

PAGE = (ROOT / "docs" / "CEA.md").read_text(encoding="utf-8")


def test_the_report_shown_in_the_docs_is_what_the_example_prints(capsys):
    assert example().main([]) == 0
    printed = capsys.readouterr().out
    shown = next(block for block in re.findall(r"```\n(.*?)```", PAGE, flags=re.S)
                 if block.startswith("Outcome:"))
    assert shown in printed
    assert shown.count("\n  B2(") == 4


def test_the_docs_list_every_key_of_an_event_file_and_no_other():
    rows = re.findall(r"^\| `([a-z_]+)` \| (yes|no) \|", PAGE, flags=re.M)
    assert {key for key, _ in rows} == ce._KEYS
    assert {key for key, needed in rows if needed == "yes"} == set(ce._NEEDED)
    assert len(rows) == 16


def test_the_docs_number_the_readings_without_a_gap():
    section = PAGE.split("## The readings")[1].split("## What this does not do")[0]
    numbers = [int(n) for n in re.findall(r"^(\d+)\. ", section, flags=re.M)]
    assert numbers == list(range(1, 42))


def test_the_docs_number_what_the_tool_does_not_do_without_a_gap():
    section = PAGE.split("## What this does not do")[1].split("## Checking")[0]
    numbers = [int(n) for n in re.findall(r"^(\d+)\. ", section, flags=re.M)]
    assert numbers == list(range(1, 14))


def test_the_docs_name_the_four_outcomes_the_code_uses():
    for outcome in ev.OUTCOMES:
        assert f"| {outcome} |" in PAGE


def test_the_docs_print_the_table_and_the_labels_the_package_holds():
    for row in cea.CEA_HVRT_TABLE.rows:
        assert f"| {row.printed} |" in PAGE
    assert "| 0.90, 0.85, 0.15 |" in PAGE
    assert ", ".join(cea.CEA_LVRT_CURVE.printed_pu) == "0.90, 0.85, 0.15"
    assert "| 0, 300, 3000, 10000 |" in PAGE
    assert ", ".join(str(ms) for ms in cea.CEA_LVRT_CURVE.printed_ms) == (
        "0, 300, 3000, 10000")


def test_the_docs_give_the_date_the_code_grades_from():
    until = cea.CEA_2019_OLDER_RULES_UNTIL
    assert (until.day, until.month, until.year) == (8, 8, 2019)
    assert "commissioned after 8 August 2019" in PAGE
    assert "up to and including 8 August 2019" in " ".join(PAGE.split())


def test_the_docs_give_the_exit_codes_the_command_uses():
    assert ("0 when no sub-clause came out not met, 1 when at least one did, "
            "2 when the plant is not graded, and 3 on an error") in " ".join(
                PAGE.split())
