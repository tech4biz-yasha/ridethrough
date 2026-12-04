# Grading a recorded event against the CEA connectivity regulations

`ridethrough/cea_event.py` takes one recorded event at a wind, solar or
hybrid plant in India and says, sub-clause by sub-clause, what the record
shows against clause B2 of the Central Electricity Authority's connectivity
regulations, as amended in 2019.

Three files do the work. `recording.py` reads the recorder file and
measures ([RECORDINGS.md](RECORDINGS.md)). `cea.py` holds the limits,
checked against the Gazette. `cea_event.py` compares the two.

The result is evidence from one record. It is not a compliance
determination, a root cause analysis or a simulation study.

## Source

The regulations are the Central Electricity Authority (Technical Standards
for Connectivity to the Grid) Regulations, 2007. The Authority lists them
under Notified Regulations, Grid Connectivity, Connectivity to the Grid.
This page was written from these four documents, downloaded there on
3 December 2026.

| Document | Dated | Pages |
| --- | --- | --- |
| The Regulations, 2007 | Notification of 21 February 2007 | 16 |
| The Amendment Regulations, 2013 | Notification of 15 October 2013 | 10 |
| The Amendment Regulations, 2019 | Notification of 6 February 2019, in Gazette of India, Extraordinary, Part III, Section 4, No. 54 of 8 February 2019 | 9 |
| Clarification on clause B2(7), File No. CEA-GO-12-22/3/2018-GM Division-Part(11) | 6 January 2023 | 1 |

Clause B2 sits in Part II of the Schedule. The 2019 amendment put new
sub-clauses (2) to (8) in place of its sub-clauses (2) to (5), on pages 7
and 8 of that Gazette issue. Every page number on this page and in a
report is a page of that issue.

`validate/src_cea_2019.txt` quotes the sentences used, each with its page,
and gives the checksum of the file they were read from.

## Which plants are graded

Paragraph B of Part II covers wind generating stations, generating stations
using inverters, wind-solar photo voltaic hybrid systems and energy storage
systems. A report gives outcomes only for a plant that clause B2, as
amended in 2019, applies to. For any other plant it says why nothing was
graded and gives no outcome.

| Plant | Graded | Why |
| --- | --- | --- |
| Wind, inverter or hybrid, at 33 kV or above, commissioned after 8 August 2019 | yes | Clause B2 as amended in 2019 |
| Commissioned on or before 8 August 2019 | no | Clause B3 (page 8) keeps such a station under the regulations as they stood before the amendment. Those earlier requirements are not in this version |
| Energy storage system | no | It complies only with clause B1 (paragraph B, proviso, page 7) |
| Below 33 kV | no | The regulations cover plant connected at 33 kV and above (regulation 2, clauses (25) and (34), page 6) |

## The values as printed

Frequency, B2(2), page 7: "capable of operating in the frequency range
47.5 to 52 Hz and be able to deliver rated output in the frequency range of
49.5 Hz to 50.5 Hz".

Voltage dip, B2(3), page 7. The sub-clause prints a drawing, with V<sub>T</sub>
the actual voltage and V<sub>n</sub> the nominal voltage. Its two axes
carry these labels and no others:

| Axis | Labels |
| --- | --- |
| V<sub>T</sub>/V<sub>n</sub> | 0.90, 0.85, 0.15 |
| Time (mS) | 0, 300, 3000, 10000 |

A thick line runs level at 0.15 from 0 to 300, rises to 0.85 at 3000 and
rises again to about 0.90 at 10000.

Active power, proviso to B2(3), page 7: "active power be restored to at
least 90% of the pre-fault level within 1 sec of restoration of voltage".

Over voltage, B2(7), page 8:

| Over voltage (pu) | Minimum time to remain connected (Seconds) |
| --- | --- |
| 1.30 < V | 0 Sec (Instantaneous trip) |
| 1.30 > V > 1.20 | 0.2 Sec |
| 1.20 > V >1.10 | 2 Sec |
| V ≤ 1.10 | Continuous |

## Running it

An event file that says `"standard": "cea-2019"` goes to this grading.
Any other event file is graded against PRC-029-2, as before
([EVENTS.md](EVENTS.md)).

```
ridethrough event event.json
ridethrough event event.json --html report.html --markdown report.md
ridethrough event event.json --json
```

The report is printed as text. `--html` also writes one self-contained
page laid out for a sheet of A4, which a browser can print or save as a
PDF. `--markdown` writes the same report as tables.

The command exits with 0 when no sub-clause came out not met, 1 when at
least one did, 2 when the plant is not graded, and 3 on an error.

To try it without a recorder file:

```
python examples/cea_recorded_event.py some/dir
ridethrough event some/dir/restores_late.json
```

That example is a made-up 220 kV solar plant, commissioned in 2022 and
delivering 100 MW. All three phases fall to 0.40 per unit for 0.25
seconds. The plant stays connected, and its Real Power comes back to 90% of
the pre-fault level 1.6 seconds after the voltage is restored. The record
runs for 11 seconds, long enough to take in the 10 seconds the curve covers
from the start of the dip. Its report begins:

```
Outcome: 1 not met, 1 met, 2 not tested.
Cannot be judged means this record does not settle the sub-clause. Not tested
means this event did not call on it.

Sub-clause by sub-clause
  B2(2): Operate from 47.5 to 52 Hz. NOT TESTED.
    Record: Frequency read 50.000 to 50.000 Hz outside voltage dips and over
            voltages.
    Note: This sub-clause is tested only when frequency is inside 47.5 to 52
          Hz and outside 49.5 to 50.5 Hz, which it never was in this record.
    Rule: B2(2) (page 7): the generating unit shall be capable of operating in
          the frequency range 47.5 to 52 Hz and deliver rated output from 49.5
          to 50.5 Hz.
  B2(3): Remain connected through a voltage dip. MET.
    Record: Lowest phase voltage below 0.90 pu from 0.302 to 0.568 s. Lowest
            reading: 0.400 pu.
    Note: The plant was still exchanging current at the end of the record.
    Rule: B2(3) (page 7): remain connected when the voltage at the
          interconnection point, on any or all phases, dips up to the level of
          the curve, which is 0.15 pu for 300 ms, rising to 0.85 pu at 3000 ms
          and 0.90 pu at 10000 ms.
  B2(3) proviso: Active power restored after a voltage dip. NOT MET.
    Record: Real Power before the dip at 0.302 s: 100.0 MW, averaged over
            0.262 s. Voltage back at or above 0.90 pu at 0.568 s. Real Power
            did not reach 90% of that level (90.0 MW) in the second after. It
            read 60.0 MW at 1.568 s.
    Note: Real Power was not back within the time the proviso gives.
    Rule: B2(3), proviso (page 7): active power restored to at least 90% of
          the pre-fault level within 1 sec of restoration of voltage.
  B2(7): Remain connected through an over voltage. NOT TESTED.
    Record: The highest phase voltage stayed at or below 1.10 pu. Highest
            reading: 1.000 pu.
    Note: No over voltage in this record.
    Rule: B2(7) (page 8): remain connected when the voltage at the
          interconnection point, on any or all phases, rises above the values
          in the table for the time given: 2 s above 1.10 pu; 0.2 s above 1.20
          pu; a trip at once above 1.30 pu.
```

After the four sub-clauses the report shows the plant's reactive power,
set out below. This made-up plant holds its reactive power at zero
throughout, so each of its rows reads about none.

## The event file

A record cannot know what kind of plant it came from or when the plant was
commissioned. The event file states that, in JSON.

| Key | Needed | What it states |
| --- | --- | --- |
| `standard` | yes | `"cea-2019"`. This sends the file to this grading |
| `name` | yes | The heading of the report |
| `plant` | yes | `"wind"`, `"inverter"`, `"hybrid"` or `"storage"`. A solar plant is `"inverter"` |
| `commissioned` | yes | The date the station was commissioned, written `"YYYY-MM-DD"` |
| `nominal_kv` | yes | Nominal phase-to-phase voltage at the interconnection point |
| `basis` | yes | `"phase-to-neutral"` or `"phase-to-phase"`. The regulations say "on any or all phases" and do not choose |
| `record` | yes | `{"comtrade": "file.cfg"}`, or `{"csv": "file.csv", "time": "column", "nominal_frequency": 50, "units": {...}}` with optional `columns` and `time_scale`. Paths are taken from the folder the event file is in |
| `voltages` | yes | The three phase-to-neutral voltage channels, in the order A, B, C |
| `frequency_cycles` | yes | How many cycles a frequency measurement spans |
| `currents` | no | The three line current channels, A, B, C. Without them nothing about a stop or about Real Power can be judged, and no reactive power is shown |
| `current_sign` | no | -1 where the current transformers point away from the plant. Real Power has to come out positive when the plant delivers. Reactive power takes the same sign |
| `at_frequency` | no | The frequency to fit at, for a record that sat away from 50 Hz throughout |
| `no_current_below_percent` | no | The phase current, as a share of the current before the event, under which the plant counts as exchanging no current |
| `voltage_restored_pu` | no | The lowest phase voltage at which the voltage counts as restored after a dip, above 0.15 and at most 1 |
| `frequency_dead_band_hz` | no | The dead band of the plant's frequency controller, in hertz either side of 50, above 0 and below 0.5 |
| `available_power_fell` | no | `true` if the wind or the sunlight fell during the event |

The regulations give no number for the three values that end in
`_percent`, `_pu` and `_hz`, apart from an upper limit of 0.03 Hz on the
dead band of a station above 10 MW (B2(4), page 8). So none of the three
has a default. Leave one out and whatever needs it comes out cannot be
judged.

## The four outcomes

| Outcome | Meaning |
| --- | --- |
| met | The record shows the sub-clause was met |
| not met | The record shows it was not |
| cannot be judged | This record does not settle it |
| not tested | This event did not call on the sub-clause |

Where the regulations are silent, the outcome is cannot be judged. Two
readings below can lead to not met where the wording leaves room for
another view, and each says so: reading 10, on the 10 seconds the curve
covers, and reading 26, on "capable of operating" in B2(2).

## Sub-clause by sub-clause

| Sub-clause | What is compared | Not met when |
| --- | --- | --- |
| B2(2) | Frequency, outside voltage dips and over voltages, against 47.5 to 52 Hz | The plant stops while frequency is inside 47.5 to 52 Hz and outside 49.5 to 50.5 Hz |
| B2(3) | The lowest phase voltage against the curve, from the start of each dip | The plant stops inside the 10 seconds the curve covers, with the voltage on or above the curve throughout |
| B2(3) proviso | Real Power in the second after the voltage is restored, against 90% of its level before that dip | Real Power does not reach 90% in that second, and nothing stated or measured accounts for it |
| B2(7) | The highest phase voltage against the over voltage table | The plant stops during an over voltage before the time in the table has run |

In all four, a plant that stops while the regulations let it disconnect
has not failed anything. A report lists each moment from which they did
under "Free to disconnect", and the readings below say how long each
lasts.

## Reactive power, shown and not graded

After the four sub-clauses the report shows the plant's reactive power
before, during and after each dip and during each over voltage. It gives
no outcome for it, and it changes neither the outcome line nor the exit
code.

The regulations give reactive power a priority and a direction, but no
amount. The proviso to B2(3) (page 7) says that "during the voltage dip,
the supply of reactive power has first priority". The clarification of
6 January 2023 says that in HVRT mode the plant shall provide reactive
power support by absorption, in proportion to the voltage rise at the
interconnection point, with the amount set by the plant's HVRT "K"
factor. Neither gives a number to measure against.

Each row gives, for one stretch, the average positive sequence reactive
power in MVAr, the average positive sequence reactive current in kA and
the average positive sequence voltage in per unit, and says whether the
plant was delivering or absorbing reactive power. A value that prints as
0.0 MVAr is called about none. The rows for during and after also give
the change from the before row of the same dip or over voltage.

| Stretch | From | To |
| --- | --- | --- |
| Before a dip or an over voltage | One cycle after the end of the dip or over voltage before it, or the start of the record | One cycle before it starts |
| During a dip or an over voltage | One cycle after it starts | One cycle before it ends |
| After a dip | One cycle after it ends | 1 second after it ends, one cycle before the next dip or over voltage, or the end of the record, whichever comes first |

A stretch has to last one cycle at least, so a dip or an over voltage
under three cycles is too short to show. No K factor is shown, because
that needs the plant's rated current, which the event file does not
state. Without current channels the section says so and shows nothing.

## The readings

Each of these is a choice the regulations leave open. They are listed so
that anyone who reads the regulations another way can see where the
outcome would differ.

1. Clause B3 names "the Central Electricity Authority (Technical Standards
   for Connectivity to the Grid) (Amendment) Regulations, 2018". No
   regulations of that title are in the Authority's list, so this is read
   as the 2019 amendment that clause B3 is part of.
2. The amendment came into force on publication. The notification is dated
   6 February 2019 and the Gazette issue 8 February 2019. The six months in
   clause B3 are counted from the Gazette date, so a station commissioned
   up to and including 8 August 2019 is taken to be under the earlier
   requirements.
3. A wind-solar hybrid with storage is a hybrid. A plant that is only
   storage is an energy storage system.
4. Per unit means against the nominal voltage you state, on the basis you
   state.
5. "On any or all phases" is read as the lowest phase for a dip and the
   highest phase for an over voltage.
6. The curve is stored as straight lines between the corners its labels
   mark. The drawing is not to scale and prints no other value.
7. The thick line in the drawing ends just under the dashed line labelled
   0.90. Its last corner is stored as 0.90 at 10000 ms.
8. A voltage on the line is still a voltage the plant has to stay connected
   at. Only a voltage under the line frees it.
9. A dip runs while the lowest phase voltage is below 0.90 per unit, the
   level the curve ends at. The curve's clock starts when the voltage first
   reads below 0.90.
10. The curve covers 10 seconds from the start of the dip, and that
    includes the time after the voltage has come back. A stop inside the 10
    seconds, with the voltage on or above the curve throughout, counts
    against B2(3). Another reading would hold the plant only while the
    voltage is still below 0.90 per unit, and under it such a stop would
    not count.
11. The drawing shows nothing past 10 seconds. A plant that stops after
    that has stayed connected for as long as B2(3) asks.
12. The regulations do not say which clock runs when a second dip falls
    inside the 10 seconds of an earlier one. Both are tried: the first
    dip's clock carried on, and the curve started again. Where they
    disagree about whether the plant was free to disconnect, the outcome is
    cannot be judged.
13. Two dips less than one cycle apart are one dip, and the same for over
    voltages. A one-cycle reading cannot separate them.
14. A time within one cycle of its limit is cannot be judged. For the curve
    that means it is read one cycle early and one cycle late, and a stop
    between the two readings is cannot be judged.
15. A plant has stopped when its highest phase current is below the floor
    you state and stays there to the end of the record. The record cannot
    tell an open breaker from blocked inverters. Current that comes back is
    not a stop.
16. A stop counts against a sub-clause only once the record shows current
    absent for 1 second and one cycle with the lowest phase voltage back at
    or above 0.90 per unit. Until then a plant that has disconnected cannot
    be told from one that blocked its current during the dip and would have
    come back. The regulations give no time for that. The 1 second is the
    time the proviso to B2(3) gives for active power.
17. A dip, an over voltage or a frequency excursion that begins after the
    plant has stopped cannot be judged. Only what began before the stop can
    have called on the plant.
18. The regulations let the plant disconnect on three counts: a voltage
    under the curve, an over voltage that has outrun its row of the table,
    and frequency outside 47.5 to 52 Hz. A stop while one of them lasts is
    not held against any sub-clause. A voltage under the curve lasts to the
    end of the 10 seconds the curve covers from the start of that dip. An
    over voltage that has outrun its row lasts to the end of that over
    voltage. Frequency outside 47.5 to 52 Hz lasts while the reading stays
    outside, give or take the time the reading takes to settle.
19. A dip, an over voltage or a frequency excursion that begins while the
    plant may already be free to disconnect asks nothing of it, and is not
    tested.
20. Once that has ended, a dip, an over voltage or a frequency excursion
    that begins afterwards asks the plant to stay connected again. A stop
    after it has ended, inside one that began before it ended, cannot be
    judged. The regulations do not say how long afterwards a plant may
    still trip.
21. In the over voltage table, time above a row's lower edge counts towards
    that row. So time above 1.20 per unit also counts as time above 1.10.
22. The Gazette prints the two middle rows with ">" on both sides, which
    leaves exactly 1.30 and 1.20 per unit in no row. The Authority's
    clarification of 6 January 2023 prints them as "1.30 ≥ V > 1.20" and
    "1.20 ≥ V > 1.10", and they are stored that way.
23. The regulations do not say whether broken time above a row is added up.
    Both are tried inside one over voltage: all the time added up, and only
    unbroken time. Where they disagree, the outcome is cannot be judged.
24. An over voltage runs while the highest phase voltage is above 1.10 per
    unit. The table gives no time after it ends, so a plant that stops
    after the over voltage has ended has stayed connected for as long as
    B2(7) asks.
25. B2(2) is tested only while frequency is inside 47.5 to 52 Hz and
    outside 49.5 to 50.5 Hz. Both ranges include their edges. Inside 49.5
    to 50.5 Hz every plant is expected to run, so staying on there shows
    nothing.
26. B2(2) asks that the generating unit be capable of operating from 47.5
    to 52 Hz. A plant that stops while frequency is inside that range and
    outside 49.5 to 50.5 Hz is read as not operating there, and B2(2) comes
    out not met. The record cannot show whether the plant stopped on its
    own or was told to. Another reading would take a stop as no proof that
    the unit could not operate, and under it B2(2) would come out cannot be
    judged.
27. Frequency readings are not used from one cycle before a dip or an over
    voltage until the measurement has settled after it, which is one cycle
    more than the cycles you state. A plant that stops where the frequency
    readings are not used cannot be judged on B2(2).
28. With frequency outside 47.5 to 52 Hz the plant is certainly free to
    disconnect from the first such reading, and may have been from one
    settling time before it.
29. The pre-fault level for a dip is the average Real Power from the end of
    the dip or over voltage before it, or from the start of the record, to
    one cycle before that dip. So each dip is measured against the level
    the plant was at just before it. The level has to hold for one cycle at
    least and be steady to within half of 10% either side, or it gives no
    level to compare with.
30. The voltage is restored when the lowest phase is back at or above the
    level you state.
31. Active power is restored at the first reading at or above 90% of the
    pre-fault level. It is not asked to hold there afterwards.
32. A shortfall in that second is not held against the plant when the
    regulations may have let it disconnect at any time from the start of
    that dip to the end of the second, or when you state that the wind or
    the sunlight fell.
33. B2(2) lets the control system regulate output when frequency moves. So
    a shortfall is also not held against the plant when frequency in that
    second reads further from 50 Hz than the dead band you state, on either
    side, when frequency was not measured in that second, or when no dead
    band is stated.
34. A plant that stopped while it was still asked to stay connected has not
    restored active power either. The proviso comes out not met along with
    the sub-clause it stopped under. A plant that had stopped before the
    dip began, or within one cycle of its start, leaves the proviso open
    for that dip, because the record cannot show it delivering power when
    the dip began.
35. When the voltage falls again inside the second, that second is not
    timed.
36. A record that starts or ends inside a dip, an over voltage or a
    frequency excursion cannot be judged on that sub-clause. The same goes
    for B2(3) when the record ends more than one cycle before the end of
    the 10 seconds the curve covers from the start of a dip, with the plant
    still exchanging current, because the record does not show the rest of
    that time. The exception is a plant that was by then certainly free to
    disconnect until those 10 seconds ran out.
37. The regulations are for a 50 Hz system. A record at any other nominal
    frequency is refused.
38. Reactive power and reactive current are the positive sequence values,
    from one-cycle fundamental phasors of the three voltages and the three
    currents. Positive means the plant delivers reactive power to the
    grid. For a balanced record this is the reactive power of the three
    phases added up. For an unbalanced one it leaves out the negative
    sequence.
39. The clarification does not say when HVRT mode begins. It is read as an
    over voltage above 1.10 per unit, where the over voltage table's time
    limits begin (reading 24).
40. The regulations name no time for reactive power after a dip. The
    report shows 1 second, the time the proviso to B2(3) gives active
    power to come back.
41. Nothing in the reactive power section is graded. The regulations give
    a priority and a direction, not an amount, and the amount a K factor
    sets depends on settings and a rated current that a recorder file
    does not hold.

## What this does not do

1. It does not grade a station commissioned on or before 8 August 2019.
   The 2013 amendment drew its curve only for wind generating stations
   connected at 66 kV and above.
2. It does not grade frequency response, active power set points or the
   rate of change of output in B2(4), or the provision in B2(5) to
   receive the load dispatch centre's signal for varying active and
   reactive power.
3. It does not judge reactive power. It shows it, but gives no outcome
   for its priority during a dip in the proviso to B2(3), for the power
   factor range in B2(1) as set by the 2013 amendment, or for the
   absorption during an over voltage in the clarification of 6 January
   2023. A recorder file does not hold the settings.
4. It does not grade harmonics, direct current injection or flicker in
   clause B1, or the short circuit ratio in B2(8).
5. It does not check that rated output is delivered from 49.5 to 50.5 Hz,
   or the 5% voltage variation in the second proviso to B2(2).
6. It does not tell a partial trip from a slow ramp or a change of set
   point. All of them read as Real Power short of its level. A plant that
   loses part of its output still reads as connected, so B2(3) comes out
   met and the loss shows only under the proviso.
7. It does not see a stop when current still flows at the interconnection
   point with the inverters off and the floor you state is below that
   current.
8. It does not take RMS or PMU exports. The command needs sampled
   waveforms.
9. It does not correct the voltage and current transformers.
10. It has been tested on made-up events with known answers. It has not
    yet graded a record from a real plant.
11. It does not report a plant that stops with no voltage dip, no over
    voltage and frequency inside 49.5 to 50.5 Hz. Without one of those
    it sees no event.
12. It does not carry the separate regulations for plant connected below
    33 kV.
13. It does not know the plant's rating. The floor for no current is a
    share of the current before the event, so for a plant that was running
    at a small part of its output the floor is small too. The report gives
    the Real Power before the event so that this can be seen.

## Checking

`validate/check_cea.py` parses the over voltage table and the labels of
the curve out of `validate/src_cea_2019.txt`, asserts `cea.py` holds the
same rows and corners, and asserts each constant against a sentence quoted
from the same file. It runs in CI. With `--pdf` and a copy of the Gazette
issue it also checks that every quoted line is on the page it is said to
be on.

The curve is a drawing with no text behind it. Its seven labels were read
by eye from page 7, and no script can check those against the PDF.

`tests/test_cea.py` covers the values and makes sure the check script can
fail. `tests/test_cea_event.py` builds events by hand, nearly all on a
5 millisecond grid so that every time in them is exact, and checks each
branch of each sub-clause against an answer worked out by hand. It then
sends made-up events through a COMTRADE file and back.
`tests/test_cea_report.py` covers the three forms of the report, the
command and the example.
