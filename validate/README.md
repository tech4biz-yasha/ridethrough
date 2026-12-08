# Validation against the source

These scripts check the package against the published rule rather than
against itself. Run them from the repository root.

```
python validate/check_tables.py    # every table row, parsed from the source
python validate/check_scalars.py   # each 2.15 and 2.6.4 constant, against a quoted sentence
python validate/check_prc029.py    # the PRC-029-2 tables and constants
python validate/check_cea.py       # the CEA table, curve and constants
python validate/check_eirgrid.py   # the EirGrid table, ranges, curve and constants
python validate/check_cea2026.py   # the CEA 2026 draft curves, range and constants
```

`src_2_15.txt` and `src_2_6_4.txt` are the two sections of ERCOT Nodal
Operating Guide Section 2, file `02-080126.docx`, effective 1 August 2026,
extracted as plain text. `check_tables.py` parses Table A out of them and
asserts that the package returns the stated minimum ride-through time for
probe values at both edges of every band. `check_scalars.py` asserts that
each ERCOT constant from Sections 2.15 and 2.6.4 in `ridethrough/envelope.py`
matches a sentence quoted from the source, and that the six superseded draft
values are absent. The two definition thresholds from Nodal Protocols Section
2.1 and the Energinet values are not covered by these scripts.

`coverage.md` lists every clause of both sections and marks it graded,
declared out of scope, or a gap.

`compare_gesl.py` is not a check against a rule, and CI does not run it.
It runs the recorder file reader on point-on-wave records from the Grid
Event Signature Library and compares the result with the PMU values the
same device recorded. GESL data is not kept here, so it needs your own
download. Which records, how to get them and what the script printed are
in `docs/GESL.md`.

`src_prc_029_2.txt` is an extract of NERC Reliability Standard PRC-029-2:
its three tables and a selection of its sentences, each with its page
number. `check_prc029.py` parses the tables out of it, works out from the
printed signs which values each row covers, and asserts that
`ridethrough/prc029.py` returns that row's region and time at both ends of
it. It then asserts each constant against a sentence in the extract. Run
with `--pdf` and a copy of the standard, it also checks that every line of
the extract is found on its stated page of the PDF. That form needs
`pdftotext` from poppler.

`src_cea_2019.txt` is an extract of the Central Electricity Authority
(Technical Standards for Connectivity to the Grid) (Amendment) Regulations,
2019, as published in the Gazette of India: the over voltage table and a
selection of sentences, each with its page number, and the labels on the
two axes of the voltage dip curve. `check_cea.py` parses the table and the
labels out of it and asserts that `ridethrough/cea.py` holds the same rows
and the same corners. It then asserts each constant against a sentence in
the extract. Run with `--pdf` and a copy of that Gazette issue, it also
checks that every quoted line is found on its stated page. The curve is a
drawing with no text behind it, so its labels were read by eye and `--pdf`
cannot check them.

`src_eirgrid.txt` is an extract of four documents: the EirGrid Grid Code,
Version 18, the CRU's decision paper on MPID 345, EirGrid's MPID 345
Recommendation Paper and EirGrid's FRT/APR Study Assessment Guide. Each
line names its document and page, and the header gives where each PDF was
downloaded and its sha256. `check_eirgrid.py` parses Table CC.7.4.2.1, the
three continuous voltage ranges of CC.7.4.2.2 and the labels of Figure
CC.7.4.3.2 out of it, and asserts that `ridethrough/eirgrid.py` holds the
same rows, ranges and corners. It then asserts each constant against a
sentence in the extract, and that the three EirGrid codes in
`ridethrough/codes.py` are built from those values. Run with
`--pdf gc18 GridCodeVersion18.pdf`, and the same for `cru`, `rec` or
`guide`, it also checks that every quoted line of that document is found on
its stated page. The figure is a drawing with no text behind it, the symbol
that marks CC.7.4.2 as a DCC Unit requirement differs from its neighbour
only by a stroke, and one value in the guide is marked by its colour, so
those were read by eye and `--pdf` cannot check them.

`src_cea_2026_draft.txt` is an extract of the Draft Central Electricity
Authority (Technical Standards for Connectivity to the Grid) Regulations,
2026, as published for comment in the Gazette of India on 31 July 2026. The
draft is not in force. Each line gives its page, and the header gives where
the PDF was downloaded and its sha256. `check_cea2026.py` reads the corners
of Figures 13 and 14 out of it and asserts that `ridethrough/cea2026.py`
holds the same curves, then asserts each constant against a sentence in the
extract, the frequency range at both ends, and that the `cea-2026-draft`
code is built from those values. Run with `--pdf g26` and a copy of that
Gazette issue, it also checks that every quoted line is found on its stated
page. The two figures are drawings with no text behind them, so their
labels were read by eye and `--pdf` cannot check them.

The point of keeping these in the repository is that anyone can rerun them.
A claim that the numbers come from the rule is worth less than a script
that checks it.
