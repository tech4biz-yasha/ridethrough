# Grading a recorded event against PRC-029-2

`ridethrough/event.py` takes one recorded event at an inverter-based
resource and says, clause by clause, what the record shows against NERC
Reliability Standard PRC-029-2.

Three files do the work. `recording.py` reads the recorder file and
measures ([RECORDINGS.md](RECORDINGS.md)). `prc029.py` holds the limits,
checked against the standard ([PRC-029-2.md](PRC-029-2.md)). `event.py`
compares the two.

The result is evidence from one record. It is not a compliance
determination, a root cause analysis or a simulation study.

## Running it

```
ridethrough event event.json
ridethrough event event.json --html report.html --markdown report.md
ridethrough event event.json --json
```

The report is printed as text. `--html` also writes one self-contained
page laid out for a sheet of Letter paper, which a browser can print or
save as a PDF. A typical event fits on one sheet. An event with a lot to
say runs onto a second. `--markdown` writes the same report as tables.

The command exits with 0 when no clause came out not met, 1 when at least
one did, and 3 on an error.

To try it without a recorder file:

```
python examples/recorded_events.py some/dir
ridethrough event some/dir/stops_in_the_sag.json
```

That example is a made-up 230 kV solar plant at 100 MW. All three phases
fall to 0.45 per unit for 0.20 seconds, and the plant stops exchanging
current 80 milliseconds into the sag. The report begins:

```
Outcome: 3 not met, 1 cannot be judged, 1 met, 3 not tested.
Cannot be judged means this record does not settle the clause. Not tested
means this event did not call on it.

Clause by clause
  R1: Voltage ride-through. NOT MET.
    Record: 1 deviation. Row that used most of its time: < 0.50 pu, 0.191 s
            against 1.200 s. Real Power at the end of the record: 0.0% of
            100.0 MW.
    Note: Ride-through was required for the whole record, and the plant, or
          part of it, did not keep operating.
    Rule: R1 (page 2): ride through inside the must Ride-through zone of
          Attachment 1, except under four conditions.
```

## The event file

A recorder file does not know which table applies to the plant, what its
nominal voltage is or what the plant's owner has been told to do. The
event file states those.

| Key | Needed | What it states |
| --- | --- | --- |
| `name` | yes | The heading of the report |
| `table` | yes | `"wind"` for Table 1, `"other"` for Table 2 |
| `nominal_kv` | yes | Nominal phase-to-phase voltage at the high side of the main power transformer |
| `basis` | yes | `"phase-to-neutral"` or `"phase-to-phase"`. The standard allows either |
| `record` | yes | `{"comtrade": "file.cfg"}`, or `{"csv": "file.csv", "time": "column", "nominal_frequency": 60, "units": {...}}` with optional `columns` and `time_scale`. Paths are taken from the folder the event file is in |
| `voltages` | yes | The three phase-to-neutral voltage channels, in the order A, B, C |
| `frequency_cycles` | yes | How many cycles a frequency measurement spans. The standard says typically 3 to 6 |
| `currents` | no | The three line current channels, A, B, C. Without them nothing about Real Power or current can be judged |
| `current_sign` | no | -1 where the current transformers point away from the plant. Real Power has to come out positive when the plant delivers |
| `at_frequency` | no | The frequency to fit at, for a record that sat away from nominal throughout |
| `rocof_period_seconds` | no | The period the rate of change of frequency is averaged over. At least 0.1 |
| `angle_period_seconds` | no | The period a phase angle change is taken over. At least one cycle |
| `power_tolerance_percent` | no | How close to its level before the event Real Power has to come to count as restored |
| `no_current_below_percent` | no | The phase current, as a share of the current before the event, under which the plant counts as exchanging no current |
| `frequency_dead_band_hz` | no | The dead band of the plant's primary frequency controller, in hertz either side of nominal, above 0 and below 1.2. Where frequency reads further from nominal than that, Real Power short of its level cannot be judged |
| `available_power_fell` | no | `true` if wind or irradiance fell during the event |
| `restoration_seconds` | no | The restoration time required of this plant, where a transmission entity has required one other than 1.0 second |
| `post_event_level_mw` | no | The Real Power level required after the event, where a transmission entity has required a lower one |
| `exceptions` | no | Any of `"fault clearing"`, `"hardware limitation"`, `"non-fault switching"` that the owner claims |

A key the tool does not know is refused, so that a misspelt key cannot be
silently ignored.

The standard gives no number for how close counts as restored, for how
little current counts as none, or for where a frequency excursion starts.
So none of the three has a default. Leave one out and the clauses that
need it come out as cannot be judged, with the measured values still
printed.

## The four outcomes

| Outcome | Meaning |
| --- | --- |
| met | The record shows the clause was met |
| not met | The record shows it was not |
| cannot be judged | This record does not settle the clause |
| not tested | This event did not call on the clause |

A time within one cycle of its limit comes out as cannot be judged. That
is how far a duration read from one-cycle RMS values can be out, as
RECORDINGS.md shows.

## What "rode through" means here

NERC's Glossary of Terms defines Ride-through as: "The plant/facility
remains connected and continues to operate through voltage or frequency
system disturbances." The Glossary page showed that wording on 28 November
2026, with Board adoption on 8 October 2024, FERC approval on 24 July 2025
in Docket No. RM25-3-000, and an effective date of 1 October 2026.

A recorder at the high side of the main power transformer does not see
breakers or inverters. It sees voltage and current. So this tool reads
"continues to operate" from Real Power:

1. The level before the event is the average Real Power from the start of
   the record to one cycle before the event starts. The record has to hold
   at least one cycle of it, and over that stretch Real Power has to stay
   within half the tolerance you state. A level that wanders more than that
   is no level to compare with, and the clauses about Real Power cannot be
   judged. This is what happens with a plant that was close to idle, where
   the noise on the current channels is as large as the current.
2. If Real Power at the end of the record is back to that level, within
   the tolerance you state, the plant kept operating. The end of the
   record means its last value, which in a measured record is the average
   over the final cycle.
3. If it is not back, and the record runs past the time R2.5 allows for
   restoring it, the plant, or part of it, did not keep operating. That
   holds unless something the standard allows for may explain the
   shortfall: available Real Power fell, frequency was outside the dead
   band of the plant's frequency controller, voltage was below 0.95 per
   unit, or a condition in R1 is claimed. Then the clause cannot be
   judged. The readings below set each of these out.
4. If it is not back and the record ends sooner, the clause cannot be
   judged.

## Clause by clause

| Clause | What is measured | How the outcome is reached |
| --- | --- | --- |
| R1 | Time in each row of Table 1 or 2, the number of deviations, Real Power before and at the end, and the moment current stopped | Met if the plant kept operating. Not met if it stopped while ride-through was required. Met if it stopped while ride-through was not required, as reading 19 sets out. Cannot be judged if the two moments are too close to order, if the record ends too soon, if something the standard allows for may explain the shortfall, or if a condition below is claimed |
| R2.1.1 | The lowest Real Power while voltage is normal, after the time allowed to restore it | Met if it stays at its level. Not met if it falls short. Cannot be judged if something the standard allows for may explain the shortfall |
| R2.1.2, R2.1.3, R2.2 | Phase current while voltage is in the mandatory operation region | Always cannot be judged. These need the plant's Reactive Power limit, controller settings and current capability |
| R2.3.1 | The time from voltage coming back to current restarting, after current blocking in the permissive operation region | Met within 5 cycles, not met beyond. Cannot be judged if current had already stopped before the voltage deviation started |
| R2.4 | The highest voltage after recovery, and time in each high voltage row | Met if no high voltage row runs past its time. Otherwise cannot be judged, because the record cannot say who caused it |
| R2.5 | The time from voltage returning to Real Power reaching its level | Met within 1.0 second, not met beyond, provided Real Power is still at its level when the second is up. Cannot be judged if something the standard allows for may explain the shortfall |
| R3 | Frequency and its rate of change outside fault periods, whether current kept flowing, and Real Power at the end | Met if the plant kept exchanging current through a frequency excursion with Real Power at its level. Cannot be judged if Real Power is away from its level, which can be the frequency controller acting, or if the plant had stopped before the excursion began. Not met if the plant stopped while the excursion was inside the zone at 5 Hz/second or less. Met if it stopped while frequency was outside the zone, or after the rate of change passed 5 Hz/second, as reading 19 sets out |
| R4 | Nothing | Not graded. It is a document process |

The four conditions in R1 that lift the requirement are reported in a
table of their own, with "applies" as yes, no or cannot be judged.

| Condition | What the record can show |
| --- | --- |
| The plant had to disconnect to clear a fault | Nothing |
| An accepted hardware limitation under R4 | Nothing |
| A phase angle change of more than 25 degrees from a non-fault switching event | The size of the largest change. Not its cause |
| Volts per hertz above 1.1 per unit for longer than 45 seconds, or above 1.18 for longer than 2 seconds | Whether either allowance ran out, and when |

You can claim any of the first three in the event file. A claim does not
change a clause that came out met. Where a clause would have come out not
met, a claim that the record cannot rule out makes it cannot be judged.
The first three do that for R1, R2.1.1, R2.3.1 and R2.5, and a hardware
limitation does it for R3 as well. For R2.1.1, R2.3.1, R2.5 and R3 the
note says that on the record alone the clause would be not met. A claimed
phase angle change is ruled out when the largest change in the record is
25 degrees or less.

## The readings

The standard leaves each of these open. Each one is stated here so that a
reader who disagrees can see exactly where.

**How time is counted**

1. Time is counted band by band. Attachment 1, item 7 (page 15) says: "If
   the voltage is continuously varying over time, it is necessary to add
   the duration within each band of Tables 1 and 2 over any 10 second time
   period." The report also prints all the time voltage spent past each
   row's threshold, so the other way of counting can be read off it.
2. The 1.10 per unit boundary follows each table as printed, "≥ 1.10" in
   Table 1 and "> 1.10" in Table 2.
3. A row that allows more than 10 seconds, which is the 1,800 second row,
   is counted over the whole record.
4. Rows below the continuous row are counted on the lowest phase voltage
   and rows above it on the highest. Item 5 says "max/min".
5. A deviation starts when the lowest or highest phase voltage leaves the
   continuous operation region and ends when both are back in it. Two
   that are less than one cycle apart are counted as one. A one-cycle
   reading cannot separate them, and a phase angle change can split one
   deviation that way. A deviation belongs to a 10 second period if it
   starts in it. Item 9 allows a trip for "more than four deviations", so
   the requirement ends when a fifth starts within 10 seconds of the
   first, and stays ended only while five still start within the 10
   seconds up to that moment.
6. Item 6 says Tables 1 and 2 "are only applicable when the frequency is
   within the 'must Ride-through zone'" of Attachment 2. So frequency
   outside that zone ends the voltage requirement too, for as long as it
   stays outside, as reading 19 sets out.

**What is left out around a fault**

7. Footnote 9 (page 5) says the rate of change of frequency "is not
   calculated during the fault occurrence and clearance". This tool leaves
   out every deviation, with one cycle before it and the measuring window
   after it.
8. Frequency itself is left out over the same stretches. A sudden phase
   angle change reads as a frequency excursion that never happened, as
   RECORDINGS.md shows. An excursion that falls wholly inside a fault is
   therefore not seen.

**Real Power**

9. The clock for R2.5 starts at the first sample where voltage is back in
   the continuous operation region.
10. R2.5 is read as reaching the level and still being there when the time
    allowed is up. Real Power that touches its level and falls away again
    has not been restored. This is the reading the package already makes
    for loads.
11. R2.1.1 is judged only after the time R2.5 allows, and only on a record
    where voltage left the continuous operation region. Without that there
    is no before and after.
12. Footnotes 5 and 8 except Real Power "during a frequency excursion",
    and the standard does not say where one starts. You state the dead
    band of the plant's primary frequency controller. Where frequency
    reads further from nominal than that, on either side, Real Power
    short of its level cannot be judged. With no dead band stated, or
    with frequency not measured, it cannot be judged at all. This applies
    to a plant that is still exchanging current. A plant that has stopped
    is not following its frequency controller.
13. Where a transmission entity has required a different restoration time
    or a lower level, which R2.5 allows for, you state it and the report
    says so.
14. Real Power before the event has to be steady to within half the
    tolerance you state, as set out above. The half is this tool's own
    margin. With the full tolerance, a dip that just reaches the tolerance
    later on could be the same wander.
15. R2.1.3 has a plant that cannot deliver both Real and Reactive Power
    put one of them first "when the voltage is less than 0.95 per unit".
    So Real Power that is short while the lowest phase voltage is below
    0.95 per unit cannot be judged in R1, R2.1.1 or R2.5. Each clause
    looks at the voltage at the moment it finds Real Power short. This
    applies to a plant that is still exchanging current. The record does
    not show the plant's limits.
16. A plant that was taking Real Power in before the event, as storage
    does while charging, is held to the same test on that side: back to
    the level it was taking in. R2.1.1 says "deliver" and R2.5 says "Real
    Power output", and neither says what applies while charging.

**When the plant stopped, and when it was allowed to**

17. A plant has stopped when its highest phase current stays under the
    floor you state from some moment to the end of the record.
18. When a row's time runs out, the moment it does is uncertain by one
    cycle for a row of Table 1 or 2, and by the frequency measuring window
    and one cycle for a row of Table 3. The moment the plant stopped is
    uncertain by one cycle, and for R3 by the frequency measuring window
    and one cycle. A stop closer to that moment than the two together
    cannot be judged.
19. A row of Table 1 or 2 frees the plant only at its own voltage. Item 7
    says "At any given voltage value", and item 11 puts the continuous
    operation region inside the must Ride-through zone. So a row frees the
    plant only while voltage is in that row and the row's time over the 10
    seconds being counted is past its allowance. Time in a row adds up
    over more than one sag, as item 8 says, so a second sag in the same
    row inside those 10 seconds can be free from its start. The row above
    1.20 per unit carries no time, and frees the plant while voltage is in
    it. The moments voltage enters and leaves a row are taken as measured
    and the stop give or take one cycle, so a stop within one cycle of
    either cannot be judged. A stop after the requirement has come back is
    judged as if it had never ended. Item 9 counts deviations, not a
    voltage value, so more than four deviations free the plant while five
    still start within the 10 seconds up to that moment, whatever the
    voltage then. Frequency frees the plant the way a row of Table 1 or 2
    does, at its own value. Note 4 of Attachment 2 says "At any given
    frequency value", and note 5 adds Table 3 times up over 10 minutes. So
    frequency frees the plant only while it is in a row of Table 3 whose
    time over the 10 minutes being counted is past its allowance, or in a
    row printed "May trip", and the voltage requirement comes back with
    it, as item 6 says. The moments frequency enters and leaves a row are
    taken as measured. This applies to R3 as well. Volts per hertz past
    the R1 allowance, and for R3 a rate of change past 5 Hz/second, still
    free the plant from that moment to the end of the record.
20. Once a plant has stopped after it was allowed to, R2.1.1 and R2.5 are
    not tested. Nothing is asked of Real Power from a plant that was free
    to trip.
21. If Real Power comes back short while current keeps flowing, and the
    requirement had ended at some point, R1 cannot be judged. The record
    does not show one moment at which part of the plant stopped.
22. A stop that began before the event is not judged. R2.3.1 leaves out
    current that was already under the floor more than one cycle before
    the voltage deviation started. R3 leaves out a stop that came before
    frequency left its continuous range by more than the frequency
    measuring window and one cycle. Both come out as cannot be judged.
    What stopped the plant is not in the record.
23. A condition claimed under R1 reaches R2.1.1, R2.3.1 and R2.5, as set
    out under the table of conditions. A plant that was free to
    disconnect is not asked to hold or restore Real Power, or to restart.
    R2 and R3 each carry the words "unless a documented hardware
    limitation exists in accordance with Requirement R4", so a claimed
    hardware limitation reaches R3 too.

**The other clauses**

24. R2.3.1 times the restart from the first sample where the lowest phase
    has left the permissive operation region and the positive sequence
    voltage is in a mandatory or continuous operation region.
25. R2.4 is checked from the first recovery to the end of the record. It
    can come out met or cannot be judged, never not met, since "shall not
    itself, cause" is about cause.
26. Volts per hertz is the highest phase voltage in per unit over
    frequency in per unit. The words "for longer than" are read as one
    unbroken stretch.
27. The phase angle condition changes an outcome only when you claim it.
    R1 gives it to a change "initiated by a non-fault switching event",
    and a record shows the size of a change, not what started it. M1 asks
    the owner for "documentation from their Transmission Planner,
    Reliability Coordinator, Planning Coordinator, or Transmission Operator
    that a non-fault initiated switching event occurred".
28. For R3, a frequency excursion is a stretch where frequency is outside
    the range Table 3 allows continuously, 58.8 to 61.2 Hz. R3 is not
    tested on a record without one.
29. R3 is not pinned on a plant that stopped in a record that also holds a
    voltage deviation. Which of the two it stopped for is not in the
    record.

## What this does not do

1. It does not judge Reactive Power, or whether current reached the
   plant's capability. A recorder file does not hold the settings.
2. It does not tell a partial trip from a slow ramp, a change of set
   point or a power swing that is still going when the record ends. All
   of them read as Real Power short of its level.
3. It does not see a stop, or current blocking, when current still flows
   at the high side with the inverters off and the floor you state is
   below that current.
4. It does not take RMS or PMU exports. The command needs sampled
   waveforms.
5. It does not correct the voltage and current transformers.
6. It has been tested on made-up events with known answers. It has not
   yet graded a record from a real plant.
7. It does not grade the exemption process in R4.
8. It does not apply item 12 of Attachment 1, which lifts one or more of
   items 7, 8 and 9 for a plant connected through VSC-HVDC whose chopper
   reaches its thermal limit.
9. It does not report a plant that stops while voltage and frequency both
   stay in their continuous ranges. Without a voltage deviation or a
   frequency excursion it sees no event.
10. It does not tell a phase angle change from a change in voltage in the
    cycle around it. In a made-up record at 3,840 samples a second, a 30
    degree change with voltage otherwise steady read as low as 0.895 per
    unit on one phase, and that counts as a deviation.

## Checking

`tests/test_event.py` builds events by hand on a 5 millisecond grid, so
every time in them is exact, and checks each branch of each clause. It
then sends made-up events through a COMTRADE file and back.
`tests/test_event_report.py` covers the three forms of the report, the
command and the example.

Every limit used here is a named value in `prc029.py`, and
`validate/check_prc029.py` checks those against the standard in CI.
