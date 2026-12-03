"""The CEA values as data, against what the Gazette prints.

Every number here was read from the Central Electricity Authority (Technical
Standards for Connectivity to the Grid) (Amendment) Regulations, 2019, pages
6 to 8 of Gazette of India, Extraordinary, Part III, Section 4, No. 54.
`validate/check_cea.py` checks the same values against an extract of that
text, and the last tests here make sure the script can fail.
"""

import importlib.util
import subprocess
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from ridethrough import cea
from ridethrough.envelope import CONTINUOUS

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "validate" / "check_cea.py"
CURVE = cea.CEA_LVRT_CURVE
TABLE = cea.CEA_HVRT_TABLE


# ------------------------------------------------------------------ the curve

def test_the_curve_has_the_corners_the_drawing_labels():
    assert CURVE.corners == ((0.0, 0.15), (0.3, 0.15), (3.0, 0.85), (10.0, 0.90))
    assert CURVE.printed_ms == (0, 300, 3000, 10000)
    assert CURVE.printed_pu == ("0.90", "0.85", "0.15")
    assert CURVE.seconds == 10.0
    assert CURVE.ends_at == 0.90


@pytest.mark.parametrize("since, level", [
    (0.0, 0.15), (0.15, 0.15), (0.3, 0.15),
    (1.65, 0.50),           # half way up the first slope
    (3.0, 0.85),
    (6.5, 0.875),           # half way up the second slope
    (10.0, 0.90),
])
def test_the_level_of_the_curve(since, level):
    assert CURVE.level(since) == pytest.approx(level, abs=1e-12)


def test_the_curve_is_flat_before_its_start_and_silent_after_its_end():
    assert CURVE.level(-0.5) == 0.15
    assert CURVE.level(10.0 + 1e-6) is None
    assert CURVE.level(60.0) is None


def test_the_curve_never_falls():
    levels = [CURVE.level(i / 100.0) for i in range(1001)]
    assert all(b >= a for a, b in zip(levels, levels[1:], strict=False))


# ------------------------------------------------------------------ the table

def test_the_table_has_the_rows_the_gazette_prints():
    assert [row.printed for row in TABLE.rows] == [
        "1.30 < V", "1.30 > V > 1.20", "1.20 > V >1.10", "V ≤ 1.10"]
    assert [row.minimum_time for row in TABLE.rows] == [0.0, 0.2, 2.0, CONTINUOUS]


@pytest.mark.parametrize("voltage, seconds", [
    (2.0, 0.0), (1.31, 0.0), (1.3001, 0.0),
    (1.29, 0.2), (1.25, 0.2), (1.2001, 0.2),
    (1.19, 2.0), (1.15, 2.0), (1.1001, 2.0),
    (1.10, CONTINUOUS), (1.0, CONTINUOUS), (0.5, CONTINUOUS), (0.0, CONTINUOUS),
])
def test_the_over_voltage_table(voltage, seconds):
    assert TABLE.minimum_time(voltage) == seconds


def test_exactly_1_30_and_1_20_sit_in_the_lower_row_as_the_clarification_has_them():
    # The Gazette prints ">" on both sides. The Authority's clarification of
    # 6 January 2023 prints "1.30 ≥ V > 1.20" and "1.20 ≥ V > 1.10".
    assert TABLE.minimum_time(1.30) == 0.2
    assert TABLE.minimum_time(1.20) == 2.0


def test_every_voltage_falls_in_exactly_one_row():
    for i in range(0, 2001):
        value = i / 1000.0
        assert sum(row.contains(value) for row in TABLE.rows) == 1


# -------------------------------------------------------------- the constants

def test_the_constants():
    assert cea.CEA_MIN_KV == 33.0
    assert cea.CEA_OPERATING_HZ == (47.5, 52.0)
    assert cea.CEA_RATED_OUTPUT_HZ == (49.5, 50.5)
    assert cea.CEA_POWER_RESTORED_SHARE == 0.90
    assert cea.CEA_POWER_RESTORED_SECONDS == 1.0
    assert cea.CEA_2019_NOTIFIED == date(2019, 2, 6)
    assert cea.CEA_2019_PUBLISHED == date(2019, 2, 8)
    assert cea.CEA_2019_GRACE_MONTHS == 6
    assert cea.CEA_2019_OLDER_RULES_UNTIL == date(2019, 8, 8)


def test_the_plants_clause_b2_covers_and_the_one_it_does_not():
    assert cea.CEA_B2_PLANTS == ("wind", "inverter", "hybrid")
    assert cea.CEA_B1_ONLY_PLANTS == ("storage",)
    assert set(cea.PLANT_NAMES) == {"wind", "inverter", "hybrid", "storage"}


def test_the_source_names_the_gazette_issue():
    assert "No. 54, 8 February 2019" in cea.SOURCE
    assert "clause B2" in cea.SOURCE
    assert "6 January 2023" in cea.CLARIFICATION


# ----------------------------------------------------------- the check script

def test_the_check_script_passes():
    r = subprocess.run([sys.executable, str(SCRIPT)], cwd=ROOT,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ALL CEA ROWS, CURVE CORNERS AND CONSTANTS MATCH" in r.stdout
    assert "MISMATCH" not in r.stdout
    assert "FAIL" not in r.stdout


@pytest.fixture
def check(monkeypatch):
    monkeypatch.chdir(ROOT)
    spec = importlib.util.spec_from_file_location("check_cea", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_check_script_reads_four_rows_and_seven_labels(check):
    lines = check.source_lines()
    assert [row[0] for row in check.printed_rows(lines)] == [
        "1.30 < V", "1.30 > V > 1.20", "1.20 > V >1.10", "V ≤ 1.10"]
    assert check.labels(lines, "VT/Vn") == ["0.90", "0.85", "0.15"]
    assert check.labels(lines, "Time (mS)") == ["0", "300", "3000", "10000"]
    assert sum(1 for kind, _, _ in lines if kind == "F") == 2


def test_the_check_script_catches_a_wrong_row(check, monkeypatch):
    lines = check.source_lines()
    assert check.check_table(lines)
    rows = list(TABLE.rows)
    rows[1] = replace(rows[1], minimum_time=0.3)
    monkeypatch.setattr(check.C, "CEA_HVRT_TABLE",
                        replace(TABLE, rows=tuple(rows)))
    assert not check.check_table(lines)


def test_the_check_script_catches_a_moved_threshold(check, monkeypatch):
    lines = check.source_lines()
    rows = list(TABLE.rows)
    rows[2] = replace(rows[2], low=1.12)
    rows[3] = replace(rows[3], high=1.12)
    monkeypatch.setattr(check.C, "CEA_HVRT_TABLE",
                        replace(TABLE, rows=tuple(rows)))
    assert not check.check_table(lines)


@pytest.mark.parametrize("corners", [
    ((0.0, 0.15), (0.3, 0.15), (3.0, 0.80), (10.0, 0.90)),
    ((0.0, 0.15), (0.25, 0.15), (3.0, 0.85), (10.0, 0.90)),
    ((0.0, 0.15), (0.3, 0.15), (3.0, 0.85)),
])
def test_the_check_script_catches_a_wrong_corner(check, monkeypatch, corners):
    lines = check.source_lines()
    assert check.check_curve(lines)
    monkeypatch.setattr(check.C, "CEA_LVRT_CURVE",
                        replace(CURVE, corners=corners))
    assert not check.check_curve(lines)


def test_the_check_script_catches_a_wrong_constant(check, monkeypatch):
    lines = check.source_lines()
    assert check.check_constants(lines)
    claims = list(check.CLAIMS)
    claims[3] = (0.95, *claims[3][1:])
    monkeypatch.setattr(check, "CLAIMS", claims)
    assert not check.check_constants(lines)


def test_the_check_script_catches_a_quote_that_is_not_in_the_source(
        check, monkeypatch):
    lines = check.source_lines()
    claims = list(check.CLAIMS)
    claims[0] = (*claims[0][:2], "at voltage level 66 kV and above", "reg. 2")
    monkeypatch.setattr(check, "CLAIMS", claims)
    assert not check.check_constants(lines)


def test_the_check_script_catches_a_wrong_last_date(check, monkeypatch):
    lines = check.source_lines()
    monkeypatch.setattr(check.C, "CEA_2019_OLDER_RULES_UNTIL", date(2019, 8, 6))
    assert not check.check_constants(lines)


def test_the_extract_is_shipped_and_names_its_source():
    text = (ROOT / "validate" / "src_cea_2019.txt").read_text(encoding="utf-8")
    assert "Gazette of India, Extraordinary, Part III, Section 4, No. 54" in text
    assert "https://cea.nic.in/" in text
    sha = "9db8a40e64c79ffa736fceebfa5fe8a628e8f68622b6cdc6f738afa97215df45"
    assert f"sha256 {sha}" in text


def test_extract_lines_are_looked_up_on_their_stated_page(check):
    lines = [("P", 2, "second page words"), ("F", 2, "0.90 0.85"),
             ("P", 3, "not there"), ("P", 9, "past the end")]
    pages = ["first page", "the second page words are here", "third"]
    assert check.missing_from(lines, pages) == [(3, "not there"),
                                                (9, "past the end")]
