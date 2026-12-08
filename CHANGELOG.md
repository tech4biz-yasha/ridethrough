# Changelog

> **Note on versions before 0.6.0.** Releases 0.1.0 through 0.5.0 were built
> from an ERCOT presentation of NOGRR282 given to the System Protection
> Working Group on 24 February 2026, which described a draft. The rule
> changed before approval. Rule values quoted in those entries below are
> recorded as they were at the time and several of them are wrong. The
> approved values are in 0.6.0 and in `validate/`.

## Unreleased

Two changes to reading recorder files, both found on exports of real
records, and a comparison of the reader with a real device's own values. A
record that could be measured before gives the same numbers.

- The CSV readers leave out rows at the end of a file that have no time,
  and warn how many. Such rows come where an export puts two devices side
  by side and one device's columns run on after the time column stops.
  Before, the read stopped on them. A row with no time before the last
  timed row, or a timed row with no value in a column asked for, still
  stops the read, and now names the line and the column.
- A record whose time steps are uneven can be measured where every step is
  within 5% of the average step, as with a recorder that takes a set number
  of samples in each measured cycle. A cycle is counted at the average
  rate, and each sample is fitted at its own time. Before, `phasors` and
  `real_power` refused any record without one sample rate. Such a record
  still has no `sample_rate`, `write_comtrade` still refuses it,
  `read_csv` and `read_comtrade` warn when they return it, and the event
  report gives the rate as an average. A missing sample, or a change of
  sample rate that puts a step more than 5% from the average, is still
  refused.
  `average_rate` and `UNEVEN_STEP_LIMIT` are new in `ridethrough.recording`.
- `docs/RECORDINGS.md` has two new sections on these, and
  `tests/test_recording_exports.py` checks both on made-up files.
- `docs/GESL.md` runs the reader on ten public point-on-wave records from
  one plant's recorder, records 6101 to 6110 of Provider 12 in the Grid
  Event Signature Library, and compares it with the PMU values the same
  device recorded. On steady frames ridethrough's voltage is within 0.0039
  per unit of the device's. `validate/compare_gesl.py` reruns the
  comparison on your own download, and is not run in CI because the data
  is not in this repository. `tests/test_compare_gesl.py` runs it on
  made-up records. `docs/RECORDINGS.md`, `docs/METHOD.md` and the README
  now say the reader has been run on a real plant's records. The grading
  still has not. The README test count now reads 1107.

A new code for India, from a draft, and what it needed in the shared
grading. No existing scorecard changes.

- `cea-2026-draft`, from the Central Electricity Authority's Draft
  Technical Standards for Connectivity to the Grid Regulations, 2026,
  Chapter IV, for inverter-interfaced bulk consumers, as published for
  comment in the Gazette of India on 31 July 2026. **A draft, not in
  force.** The code's name and source say so, and so does every report
  against it. It grades the dip curve of Figure 13 and the over voltage
  curve of Figure 14, each disturbance from its own start; staying
  connected; a return to at least 90% of the power drawn before the run's
  first disturbance within 1 second of the voltage coming back into the
  continuous range of 0.90 to 1.10 pu, after every dip and after the first
  rise; up to 15 dips below
  0.90 pu in any 5 minutes, up to 6 of them below 0.50 pu; and staying
  connected from 47.5 to 52 Hz. Its eight items out of scope, among them
  the reactive current response, the rate of change of frequency and the
  phase angle, and its seven open questions are carried on the code.
  `validate/check_cea2026.py` checks the curves and every constant against
  an extract of the Gazette, `validate/src_cea_2026_draft.txt`, and runs in
  CI. `docs/CEA-2026-DRAFT.md` has the values as printed and the readings.
- A voltage against time curve can carry a ceiling for over voltage:
  `VoltageProfile.ceiling`, with `ceiling_at` and `ceiling_before`. Each
  rise above the continuous range is judged against it from its own start,
  the mirror of a dip against the floor. A curve without a ceiling is
  graded exactly as before.
- `GridCode` has five new fields, each off for every existing code.
  `applies_from_mw`: below it, `check`, `simulate`, `repeated` and
  `reclosing` grade nothing, say why and exit with code 2, and `sweep`
  marks every cell not required and exits with 0.
  `recovery_after_swell`: the recovery obligation also follows the first
  over voltage, as a check named `power recovery after over voltage`,
  except when a dip starts before the recovery time is up.
  `recovery_adjustable`: the range a recovery time may be set within.
  `with_directed_recovery(code, seconds)` sets it, and a facility
  description may give `directed_recovery_s` for `check` to use. Any code
  without the range refuses it. `dip_series`, a `DipSeries`: how many dips
  in a row the code asks a facility to ride through. A run with more is
  graded up to the start of the first dip past the limit, every trace cut
  there, and a check named `repeated dips` reports the count, and the cut
  where there is one, without failing. `recovery_after_each_dip`: the
  recovery is checked after every dip of a run, each from its own return
  to the recovery voltage, rather than after the first only. A dip
  followed by the next one before its recovery time is up is not checked,
  and the check names it. In a run cut at the `dip_series` limit, the dip
  it was cut at counts as the next one.
- For a code with a `dip_series`, `check` and `sweep` also run its test
  series of dips: one more line in `check`, one more column, `series`, in
  `sweep`, and a `series` entry in both JSON reports, beside `cells`, which
  still holds the corners only. The test series for `cea-2026-draft` is 15
  dips, 6 to 0.15 pu for 0.3 s and 9 to 0.85 pu for 3 s, each followed by
  nominal voltage for the recovery time in use and 10 ms more.
  `sag_series` and `sag_series_end` in `ridethrough.facility` build it,
  with every start and end on a whole microsecond, so each dip lasts
  exactly its length however many dips come before it.
- The GitHub Action ends with a notice and succeeds when the code does not
  apply to the facility, rather than failing on exit code 2. A trip now
  also fails the step when it is in a code's test series of dips, and the
  error reads "facility trips against" the code.
- `tests/test_cea2026.py` checks the code, the ceiling, the counting of
  dips, the recovery after every dip, the commands and the check script.
  The README test count now reads 1400.

## 0.9.0 (2026-12-08)

Ireland: three new codes from EirGrid's Grid Code, as modified by MPID
345, with their values checked against the published text. Three
corrections to the grading those codes share with ERCOT and Energinet,
each set out below. No ERCOT, Energinet, PRC-029-2 or CEA value changed,
and no verdict in the published scorecards changed.

- Ireland: three new codes, `eirgrid-110`, `eirgrid-220` and
  `eirgrid-400`, from the EirGrid Grid Code, Version 18, issue date
  27 October 2026, clauses CC.7.4.2 and CC.7.4.3 as modified by MPID 345,
  which the CRU approved in decision paper CRU2026145 of 22 September
  2026. Each grades the voltage-against-time curve of Figure CC.7.4.3.2,
  staying connected, a return to at least 90% of prefault Active Power
  Demand within 500 ms of voltage recovering to 0.90 pu, and the
  frequency table, Table CC.7.4.2.1. There is one code per system voltage
  because the continuous range in CC.7.4.2.2 differs by voltage and the
  curve does not. The values are in `ridethrough/eirgrid.py`. The rate of
  change of frequency in CC.7.4.3.1 and three other items are declared
  out of scope with their reasons, and four readings are carried as open
  questions. `docs/EIRGRID.md` sets out the values as printed, who each
  clause binds and the readings.
- `validate/check_eirgrid.py` asserts the frequency table, the three
  continuous ranges, the corners of Figure CC.7.4.3.2 and each EirGrid
  constant against an extract of four documents in
  `validate/src_eirgrid.txt`, and with `--pdf` checks the extract against a
  copy of each PDF. It runs in CI. The figure is a drawing, so its labels
  were read by eye.
- `examples/eirgrid_test_faults.py` runs the five three-phase test faults
  of Table 11 of EirGrid's Study Assessment Guide through every archetype
  and grades them against `eirgrid-110`.
- Corrected in the voltage-against-time grading, which Energinet uses as
  well: a dip that ended exactly where the curve steps up was judged by
  how the binary rounding of its sample times fell, so 0 pu for exactly
  150 ms could come out not required. A held stretch of voltage is now
  judged against the floor just before it ends, so such a dip is on the
  curve. The longest hold at each depth is now worked out from the
  curve's points rather than walked in 1 ms steps, which moves Energinet's
  deepest sweep point from 0.149 s to 0.15 s. No Energinet verdict in its
  scorecard changed, and no ERCOT result changed.
- Corrected in the voltage-against-time grading: every later dip was
  measured from the start of the first, so the second dip of a reclosing
  train, such as two 150 ms dips to 0 pu 600 ms apart, came out not
  required. Each dip is now measured from its own inception, as a band
  table's run already was and as `docs/METHOD.md` already said. No
  scorecard changed.
- Corrected in the band table grading: a value above the highest band
  that asks for ride-through was graded as required. ERCOT voltage above
  1.20 pu and ERCOT frequency above 63.0 Hz, where Table A prints "May
  ride-through or trip", now come out not required, as values below the
  lowest band already did. No scorecard changed, because the sweeps only
  use dips.
- The grader now takes the clause each check names from the code it
  grades against, and a code can leave out ERCOT's obligation to keep
  consuming through a frequency deviation. ERCOT and Energinet runs name
  the same clauses and make the same checks as before.
- No ERCOT, Energinet, PRC-029-2 or CEA value changed. The README test
  count now reads 1059.

## 0.8.1 (2026-12-08)

One correction to the PRC-029-2 event grading: frequency now frees a
plant only while it is outside its zone, as voltage has since 0.8.0. No
ERCOT, Energinet, PRC-029-2 or CEA value changed, and nothing in the
grading of loads changed.

- Corrected in the PRC-029-2 event grading: in 0.8.0, once frequency had
  left its zone, ride-through stayed not required to the end of the
  record, for R1 and for R3. A plant that stopped after frequency was
  back in range was graded met. Attachment 2, note 4 frees a plant only
  "At any given frequency value", and note 5 adds Table 3 times up over
  10 minutes. So frequency now frees the plant only while it is in a row
  of Table 3 whose time over those 10 minutes is past its allowance, or in
  a row printed "May trip", and Tables 1 and 2 apply again once it is
  back, as item 6 of Attachment 1 says. Volts per hertz past the R1
  allowance, and for R3 a rate of change past 5 Hz/second, still free the
  plant to the end of the record. Readings 6, 18 and 19 and the R3 row in
  `docs/EVENTS.md` are reworded to match. The examples' output is
  unchanged. 8 tests cover it, two of them pinning what did not change.
  The README test count now reads 899.

## 0.8.0 (2026-12-06)

India's CEA connectivity regulations, clause B2, for wind, solar and
hybrid plants: the values as data, checked against an extract of the
Gazette, and the grading of one recorded event against four sub-clauses,
with the plant's reactive power shown and not graded. One correction to
the PRC-029-2 event grading: a row of Table 1 or 2 now frees a plant only
while voltage is in that row. No ERCOT, Energinet or PRC-029-2 value
changed, and nothing in the grading of loads changed.

- `ridethrough/cea.py` carries the values of clause B2 of the Central
  Electricity Authority (Technical Standards for Connectivity to the Grid)
  Regulations, 2007, as amended in 2019, for wind, solar and hybrid plants
  in India: the frequency range, the voltage dip curve, the active power to
  be restored after a dip and the over voltage table, as data.
- `validate/check_cea.py` asserts the table, the corners of the curve and
  each constant against an extract of the Gazette in
  `validate/src_cea_2019.txt`, and with `--pdf` checks the extract against
  a copy of the PDF. It runs in CI. The curve is a drawing, so the labels
  on its axes were read by eye.
- `ridethrough event` grades an event file that says
  `"standard": "cea-2019"` against four sub-clauses of B2: (2), (3), the
  proviso to (3) and (7). Each comes out met, not met, cannot be judged or
  not tested. A station commissioned on or before 8 August 2019, a storage
  plant and a plant below 33 kV are not graded, and the report says why.
  The command exits with 2 for such a plant.
- The report is written as text, as Markdown, or as one self-contained
  HTML page laid out for a sheet of A4.
- `ridethrough/cea_event.py` holds the grading and
  `ridethrough/cea_report.py` the three forms of the report. Every limit is
  a named value from `cea.py`. The regulations give no number for how
  little current counts as none or for restoration of voltage, and only an
  upper limit for a frequency controller's dead band, so none of the three
  has a default. All three are stated in the event file.
- Each report also shows the plant's reactive power, as positive sequence
  MVAr and kA, before, during and after each dip and during each over
  voltage. It is shown and not graded: the proviso to B2(3) gives reactive
  power first priority during a dip and the clarification of 6 January
  2023 asks for absorption in HVRT mode, but neither gives an amount. It
  changes no outcome and no exit code.
- `docs/CEA.md` sets out the source, the values as printed, the event
  file, how each sub-clause is judged and the 41 readings behind that.
- `examples/cea_recorded_event.py` builds one made-up event at a 220 kV
  solar plant that stays connected through a dip and restores its Real
  Power late, and grades it.
- 347 tests check the values, the grading, the reactive power, the report,
  the command and the example against known answers, and the recorder file
  reader at 50 Hz. No ERCOT, Energinet or PRC-029-2 value changed. Apart
  from the correction below, nothing in the existing grading changed.
- Corrected in the PRC-029-2 event grading: in 0.7.0, once ride-through
  had stopped being required anywhere in a record, it stayed that way to
  the end. A plant that rode through a sag and stopped later, in a
  separate sag or with voltage back to normal, was graded met on R1, and
  R2.1.1 and R2.5 were not tested. Attachment 1, item 7 frees a plant
  only "at that voltage", and item 11 puts the continuous operation region
  inside the must Ride-through zone. So a row of Table 1 or 2 now frees
  the plant only while voltage is in that row and the row's time over the
  10 seconds being counted is past its allowance, and the row above 1.20
  per unit only while voltage is in it. More than four deviations in 10
  seconds free the plant while five still start within the 10 seconds up
  to that moment. Frequency leaving its own zone and volts per hertz past
  the R1 allowance still free the plant to the end of the record. This is
  reading 19 in `docs/EVENTS.md`, which now has 29 readings, and readings
  5 and 18 are reworded to match. The example's output is unchanged. 13
  tests cover it. The README test count now reads 891.
- CI also runs on Python 3.13. It now uses version 7 of `actions/checkout`
  and `actions/setup-python`, which run on Node.js 24, as GitHub has
  deprecated Node.js 20 for actions.

## 0.7.0 (2026-12-03)

NERC PRC-029-2 for inverter-based resources: the standard's tables as data,
a reader for fault recorder files, and the grading of one recorded event
clause by clause. Two counting cases for ERCOT Table A are added as
examples. No ERCOT or Energinet value changed, and nothing in the grading
of loads changed.

- `examples/counting_cases.py` runs two voltage events against ERCOT
  Section 2.15(3), Table A, each counted two ways: one sag through two
  bands, counted band by band and as total time below each band's upper
  edge, and six sags inside 90 seconds, assessed one at a time and added
  together. They are the two cases in Tech4Biz's comments of 26 November
  2026 on PJM's filing in FERC Docket No. ER27-522-000. No rule value and
  no grading behaviour changed.
- Six tests pin the numbers those cases state.
- `ridethrough/prc029.py` carries the three tables of NERC Reliability
  Standard PRC-029-2, voltage and frequency ride-through for inverter-based
  resources, and fifteen values from its requirements, as data.
- `validate/check_prc029.py` asserts every row and every constant against an
  extract of the standard in `validate/src_prc_029_2.txt`, and with `--pdf`
  checks the extract against a copy of the PDF. It runs in CI.
- `docs/PRC-029-2.md` gives the tables as printed and how the rows are
  stored as bands, which is a reading.
- 55 tests cover the new tables and the check. No ERCOT or Energinet value
  and no grading behaviour changed.
- `ridethrough/recording.py` reads fault recorder files: COMTRADE `.cfg`
  with `.dat` in the 1991, 1999 and 2013 layouts, as text or binary, and
  CSV. From the samples it works out fundamental RMS voltage on each phase
  in per unit, with the lowest and the highest phase, the positive sequence
  phase angle and its jumps, frequency, rate of change of frequency and
  Real Power. It finds each stretch where voltage is outside the continuous
  operation region of a PRC-029-2 table, and puts several records on one
  time axis by their start times. It adds no dependency.
- `docs/RECORDINGS.md` sets out how each quantity is computed, the choices
  PRC-029-2 leaves to whoever does the measuring, and how far a one-cycle
  window can move a reading.
- 122 tests check the reader and the arithmetic against known answers. A
  further 12 compare the COMTRADE reader with the independent `comtrade`
  package, and run only where that package is installed. No rule value and
  no grading behaviour changed.
- `ridethrough event` grades one recorded event at an inverter-based
  resource against NERC PRC-029-2, clause by clause: R1 with its four
  conditions, R2.1.1, R2.3.1, R2.4, R2.5 and R3. Each clause comes out met,
  not met, cannot be judged or not tested. R2.1.2, R2.1.3 and R2.2 always
  come out cannot be judged, with the phase current shown, because they
  need settings a recorder file does not hold. R4 is not graded.
- The report is written as text, as Markdown, or as one self-contained
  HTML page laid out for a sheet of Letter paper. Nothing new is needed to
  make it.
- `ridethrough/event.py` holds the grading and
  `ridethrough/event_report.py` the three forms of the report. Every limit
  is a named value from `prc029.py`. The standard gives no number for how
  close counts as Real Power restored, for how little current counts as
  none, or for where a frequency excursion starts, so none of the three
  has a default. All three are stated in the event file.
- `docs/EVENTS.md` sets out the event file, how each clause is judged and
  the 28 readings behind that.
- `examples/recorded_events.py` builds two made-up events at a solar plant,
  one that rides through and one that stops in the sag, and grades both.
- `recording.py` gains `volts` and `amps`, which give the size of one unit
  of a channel.
- 145 tests check the grading, the report, the command and the example
  against known answers. The README test count now reads 531. No ERCOT or
  Energinet value changed, and nothing in the grading of loads changed.

## 0.6.1 (2026-11-27)

Corrections to the documentation and two more source checks. No rule value
and no grading behaviour changed.

- `validate/check_scalars.py` now also checks the two Section 2.6.4 scalar
  constants, so it covers all fifteen constants taken from Sections 2.15 and
  2.6.4. At 0.6.0 it covered the thirteen from Section 2.15.
- The documentation said the script asserts each constant. It now says what
  the two scripts cover: the ERCOT tables and the Section 2.15 and 2.6.4
  constants. The two definition thresholds from Nodal Protocols Section 2.1
  and the Energinet values are not covered by the scripts.
- README: corrected the date of the FERC order to 16 July 2026, six days
  before the 22 July event, and the description of what the ERCOT and NERC
  rules require.
- README: the test count now reads 203. The 0.6.0 notes below say 202.

## 0.6.0 (2026-10-24)

Rebuilt against the approved rule, and two false passes removed.

### The provenance problem

Versions 0.1.0 through 0.5.0 took their ERCOT values from a presentation
about NOGRR282, not from NOGRR282. Nineteen further sets of stakeholder
comments followed that presentation, from AEP, Tesla, Google, Vistra, TIEC,
the Data Center Coalition and others, and the rule changed before the PUCT
approved it on 9 July 2026.

Everything now comes from the published rule: **ERCOT Nodal Operating Guide
Section 2, file `02-080126.docx`, effective 1 August 2026**, Sections 2.6.4
and 2.15, with Nodal Protocols Section 2.1 as amended by NPRR1308 for the
definitions.

What was wrong:

| | before | approved rule |
| --- | --- | --- |
| section | 2.14 | 2.15 |
| defined term | Large Electronic Load | Large Computational Load |
| voltage measure | RMS positive sequence | RMS |
| 1.10 < V <= 1.20 | 2.0 s | 1.0 s |
| lowest two bands | 0.20 boundary | 0.35 boundary |
| current ceiling | 125% | 150%, and capped at 0.5 s |
| overvoltage window | 2 s | 1.0 s |
| frequency edges | 61.8 and 57.0 | 63.0 and 57.5 |

The earlier finding that the ceiling binds at 0.80 pu is void. At 150% it
binds at 0.667 pu.

### Two false passes

A false pass tells an operator they comply when they do not. Both of these
were in shipped code, and neither was caught by 162 tests. Both were found
by noticing a sweep was not monotonic in sag depth and refusing to accept
it.

- A power supply in undervoltage lockout was drawing rated current to refill
  its own store while the load it serves was switched off. That put a
  single-sample spike into the power trace at the moment voltage recovered,
  and the grader read the spike as a return to 90% of pre-disturbance
  consumption.
- A UPS rebuilding its DC bus drew full rated current for about fifty
  milliseconds while the IT load was still off. That is real power from the
  grid, so it was not a modelling error, but it is not the facility
  returning to its consumption level. Recovery now requires the facility to
  reach the level inside the window and still be at or above it when the
  window closes, because the rule says "level" and a level is not a
  transient.

### Obligations added

- Section 2.6.4 is now graded, by `grade_frequency`. The package previously
  shipped a frequency table and graded nothing against it, which is worse
  than not shipping the table.
- 2.15(3)(e), the load-transfer route: begin returning within 0.25 s, reach
  90% within 0.5 s. Declared in the facility description and never inferred
  from a trace, because a facility that dropped out unintentionally should
  not be graded against the clause written for one that did so by design.
- 2.15(3)(c)(ii) relief: the transfer route relieves the keep-consuming
  obligation only after 1 January 2028, because that is the only clause that
  invokes it.
- 2.15(3) cooling: cooling may trip below 0.35 pu for any duration, and
  tripped cooling is subtracted from pre-disturbance consumption when
  recovery is judged.
- 2.15(3)(a), the overvoltage hold, and 2.15(7), the six-sags-in-90-seconds
  floor.
- 2.15(3)(d)'s 0.5 second overcurrent cap is reported and not scored, because
  it appears to pull against 2.15(3)(b).

### Saying what is not graded

Seven clauses are now declared out of scope with a reason, carried on each
code object rather than only in a document. Four places where the rule does
not settle how it applies are carried as open questions and reported rather
than resolved.

### Checking the values against the source

`validate/` ships the two sections as plain text plus two scripts.
`check_tables.py` parses Table A out of the rule and asserts the package
returns the stated time at both edges of every band. `check_scalars.py`
asserts each constant against a quoted sentence and confirms the superseded
draft values are absent. Both run in CI.

### Other

- `recharge_limit_pu` on a stage, so a facility can state how fast it
  refills its store. The default is its current limit, which is the fastest
  a facility could and the worst case for any overshoot obligation. With
  that default a UPS breaches Energinet's 10% overshoot ceiling, which is a
  finding rather than a bug.
- 202 tests.

## 0.5.0 (2026-10-24)

A bug fix that changes results, and the reclosing patterns that found it.

**The fix.** Until this release each stage drew only what the load demanded,
so an energy store that drained during a sag never refilled. A facility
therefore lost a little more of its store at every sag and collapsed after a
few, however much time passed in between. A real rectifier draws above the
load after a sag to rebuild its bus, which is what lets a facility survive a
second sag at all. Both stages now refill, bounded by the current limit.

Single-sag results are unchanged, because during a sag there is no headroom
to refill with. Every multi-sag result before 0.5.0 was wrong, and the
`ups` archetype under a train of sags was wrong in the direction of failing
when it should not have.

104 tests passed over this bug. None of them measured what happened between
two disturbances. `tests/test_recharge.py` now does.

**New.**

- `reclosing_sequence(depth, duration, times)` places sags at given times,
  because a recloser does not fire at a fixed interval.
- `dominion_july_2024()` builds the sag pattern reported for the 10 July 2024
  Dominion event: 0.683 pu, 75 ms, six sags, reclosing at 20 and 80 seconds.
  Transcribed from Dominion Energy, "An Overview of Data Centers Response to
  the Recent Large Load Events in Dominion Energy", Narges Ghiasi and
  Francisco A Zelaya, presented to the ERCOT Large Load Working Group on
  15 October 2026. The deck gives the count, magnitude, duration and
  reclosing delays. It does not give the individual sag timestamps, so their
  placement is ours.
- `ridethrough reclosing` runs every archetype against that pattern.
- 116 tests.

**Two things the pattern showed, both pinned as tests.**

At 0.683 pu for 75 ms, stored energy is not the failure mechanism. The sag is
too shallow and too short to drain a UPS bus that refills between shots. A
facility that fails this pattern fails on something else.

What it fails on instead is either a current limit above the 125% ceiling, or
a scheme that counts sags. The published pattern puts four sags inside one
minute and two more well outside it, so a counter set at four trips on the
fourth sag and a counter set at five never trips at all. Where the window
falls decides the outcome.

Neither of these reproduces the behaviour of any named facility, and nothing
in this repository is a measurement.

## 0.4.0 (2026-10-24)

The release shape. An operator can now grade their own site without editing
Python, and put the check in their CI.

- `ridethrough check <facility.json>` grades a facility description against
  every corner of a code and names what gave up at each one. Only `name`,
  `rated_power_mw` and `psu` are required.
- `ridethrough/spec.py` builds the model from JSON. Everything is stated the
  way a facility can state it: hold-up time in milliseconds, current limit as
  a multiple of normal, battery in minutes.
- `ridethrough run` writes a scorecard per code plus an index, in one command.
- `action.yml`: a GitHub Action, so `uses: tech4biz-yasha/ridethrough@main`
  grades a facility in CI and fails the step on a trip.
- A "Submit a facility" issue template, so an outside operator can have a
  design graded without opening a pull request. The shape, verdicts and trip
  drivers are published; site name, location and operator are not unless
  asked for.
- `docs/METHOD.md`: the method, with every statement marked as either a code
  statement tied to a named section or a model statement tied to a named file.
- `examples/facility-example.json`.
- 104 tests.

## 0.3.0 (2026-10-24)
A second grid code, so the tool is no longer about one market, and the two
obligations the earlier versions left out.

- `ridethrough/codes.py`: a grid code is now an object, an envelope plus the
  obligations that go with it. Three are shipped: ERCOT NOGRR282, ERCOT after
  1 January 2028, and Energinet TR 3.4.3.
- Energinet TR 3.4.3 UV-FRT, transcribed from Section 11(2) Table 2 of the
  regulation itself: 0 pu permitted to 0.15 s, 0.35 pu held to 0.55 s, then a
  ramp to 0.90 pu at 1.5 s. `VoltageProfile` handles an envelope given as a
  floor against time rather than as a table of bands.
- Energinet post-fault active power recovery from Section 12(2): 80% within
  5 s, 90% within 20 s, 95% within 30 s, with the 2% of rated power tolerance,
  plus the overshoot ceilings from Section 12(2)(d).
- ERCOT's keep-consuming obligation from Section 2.14(2)(b) and (c), with the
  floor at 0.80 pu now and 0.50 pu for facilities qualifying after
  1 January 2028 under Section 2.14(2)(c)(ii).
- Sweep points are now derived from whichever envelope is in play rather than
  chosen by hand. Each is a flat sag held for exactly as long as that code
  allows at that depth.
- `ridethrough repeated` runs a train of sags. `ridethrough codes` prints what
  each code requires and where it came from.
- `--code` on grade, simulate and sweep.
- `results/` now holds one scorecard per code.
- 86 tests.

One correction to 0.2.0, found by building the repeated-sag case:

- The envelope check summed time below a level across the whole trace, which
  called six separate 60 ms sags one 360 ms excursion and wrongly concluded
  the facility was not required to ride them through. ERCOT Section
  2.14(2)(6) is explicit that the facility must ride through each such
  condition. The trace is now split into separate excursions and each is
  measured on its own. Both the bug and the fix are pinned as tests.

One finding, pinned as a test:

- The northern Virginia failure mode reproduces. A facility with a scheme
  that transfers after four sags in a minute passes every single-sag test in
  the sweep and fails a reclosing train, tripping on the fourth sag. That is
  the behaviour ERCOT Section 2.14(2)(6) now forbids.

One structural difference between the codes, worth stating because it changes
what a facility has to prove:

- ERCOT caps current at 125% of maximum normal current during a disturbance.
  Energinet Section 11(2) explicitly permits current blocking under UV-FRT and
  sets no ceiling. A facility that satisfies one on current has told you
  nothing about the other.

Known limits in 0.3.0:

- Averaged model. It carries energy and power at the millisecond scale and
  does not resolve point-on-wave switching, harmonics, phase imbalance or
  sub-cycle protection behaviour.
- Archetypes are configurations, not sites. Nothing here is a measurement.
- No converter model validation against hardware.
- The ERCOT envelope reading for non-rectangular traces is ours and has not
  been confirmed by ERCOT.
- Energinet's LFSM-U requirement in Section 13 and the phase jump requirement
  in Section 9 are not graded.

## 0.2.0 (2026-10-24)

The facility model. Runs now come from physics instead of being written by
hand.

- `ridethrough/facility.py`: an averaged energy-reservoir model of the chain
  from grid, through an optional UPS, to the server power supplies and the IT
  load, with cooling on a thermal lag. Each store is specified by its hold-up
  time at rated power, not its capacitance, because hold-up is what a facility
  can actually state. Every stage draws constant power behind a current limit.
- Four physical trip drivers reported separately from the grader's verdict:
  server PSU undervoltage lockout, UPS DC bus collapse, battery depleted, and
  undervoltage protection trip.
- `ridethrough/archetypes.py`: five configurations, with the provenance of
  every default written down in the module docstring.
- `ridethrough simulate <archetype>` models a sag and grades it, optionally
  writing the run file.
- `ridethrough sweep` runs every archetype against seven points that each sit
  exactly on an ERCOT Table A band boundary, and writes the table.
- `ridethrough grade` is now explicit, and a bare path still works.
- `results/scorecard.json` holds the generated table.
- 63 tests. The facility tests check simulated trip times against closed-form
  hold-up arithmetic rather than against recorded output.

Two findings the model produced, both pinned as tests:

- A facility whose converter current limit sits below 1.25 pu can never fail
  the ERCOT current obligation at any sag depth. It runs out of stored energy
  instead. Where a facility fails depends on its current limit, not only on
  its stored energy.
- A constant power load draws 1/V, so the 125% ceiling binds at exactly
  0.80 pu. That matches ERCOT's own note on the same slide, which says 125%
  allows constant power for sags down to 0.8 pu.

Known limits in 0.2.0:

- Averaged model. It carries energy and power at the millisecond scale and
  does not resolve point-on-wave switching, harmonics, phase imbalance or
  sub-cycle protection behaviour.
- Archetypes are configurations, not sites. Nothing here is a measurement.
- No converter model validation against hardware.
- Does not cover the proportional-reduction requirement of Section
  2.14(2)(c)(i) and (ii) as a graded obligation, only as facility behaviour.
- Does not cover the repeated-sag requirement of Section 2.14(2)(6).
- The envelope reading for non-rectangular traces is ours and has not been
  confirmed by ERCOT.

## 0.1.0 (2026-10-24)

First release. The grader.

- ERCOT NOGRR282 voltage and frequency ride-through tables transcribed as
  data from ERCOT's SPWG presentation of 24 February 2026, Sections 2.6.4
  and 2.14, Table A.
- Grader for three obligations: stays connected, current ceiling at 125% of
  maximum normal current, and return to 90% of pre-disturbance consumption
  within 2 seconds of voltage recovery above 0.90 pu.
- Four verdicts: rides through, trips, not required, error. A run that tests
  nothing returns error and never a silent pass.
- Command line entry point reading a run from JSON.
- 34 tests pinning every row of both tables, the band edges, and the grader.
