# India: the CEA's 2026 draft for inverter-interfaced bulk consumers

The Central Electricity Authority has published draft regulations that
would replace its 2007 connectivity regulations. Chapter IV of the draft
asks inverter-interfaced bulk consumers of 50 MW or more to ride through
voltage and frequency disturbances. The `cea-2026-draft` code grades a
facility against those requirements.

**These are draft regulations. They are not in force**, and the values may
change before the Authority makes them. Every report against this code
names it as a draft.

## Source

| key | document |
| --- | --- |
| `g26` | Draft Central Electricity Authority (Technical Standards for Connectivity to the Grid) Regulations, 2026. Gazette of India, Extraordinary, Part III, Section 4, No. 485, New Delhi, 31 July 2026, Gazette ID CG-DL-E-04082026-275152, 104 pages |

The draft was published for objections and suggestions, to be taken into
consideration after thirty days from the date copies of the notification
were made available to the public (page 61). When made, the regulations
come into force on publication in the Official Gazette (page 62) and
supersede the 2007 regulations and their amendments, including clause B2,
which [CEA.md](CEA.md) grades for wind and solar plants.

## Who it binds

| Item | As printed | Page |
| --- | --- | --- |
| Bulk consumer, definition (x) | "a consumer who avails supply at voltage of 33 kV or above" | 62 |
| Inverter-interfaced bulk consumer, definition (xxxvi) | "a bulk consumer who receives power through electronic based converters for feeding the loads" | 64 |
| Regulation 133 | voltage disturbance, frequency and voltage phase angle ride-through apply to inverter-interfaced bulk consumers "having capacity of 50 MW or above at PoI" | 82 |

The draft does not name any kind of site. A data centre whose IT load is
fed through UPS rectifiers and server power supplies reads as an
inverter-interfaced bulk consumer, but that is a reading. This package
grades a site only as an inverter-interfaced bulk consumer of 50 MW or more
at the point of interconnection, and says so.

## The values as printed

| Item | Value | Regulation | Page |
| --- | --- | --- | --- |
| Continuous range | 0.9 pu to 1.1 pu at the PoI, able to draw rated power | 139 | 84 |
| Low voltage ride-through | stay connected for the under voltage depicted by the thick line in Figure 13 | 143 | 84 |
| High voltage ride-through | stay connected for the over voltage depicted by the thick line in Figure 14 | 150 | 85, 86 |
| Recovery | active power restored to at least 90% of the pre-fault level within 1 second of restoration of voltage | provisos to 144 and 151 | 85, 86 |
| Recovery setting | adjustable within a configurable range of 1.0 to 10 seconds | provisos to 144 and 151 | 85, 86 |
| Repeated dips | remain connected for "a series of up to 15 voltage disturbance below 0.9 p.u within any 5-minute period", and for "at least 06 voltage disturbance below 0.5 p.u", meeting the LVRT performance requirements during them | 157 and provisos | 87 |
| Recloses | "a fault that is re-established following operation of automatic re-close Protection Scheme shall be counted as a separate voltage disturbance" | 158 | 87 |
| Frequency | operate from 47.5 to 52 Hz, and draw rated power from 49.5 to 50.5 Hz on a continuous basis | 159 | 87 |

Figures 13 and 14 are drawings, with the time axis not to scale. Their
labels, read by eye:

| Figure 13, low voltage | | Figure 14, high voltage | |
| --- | --- | --- | --- |
| 0 ms | 0.15 pu | 0 ms | 1.3 pu |
| 300 ms | 0.15 pu | 200 ms | 1.2 pu |
| 3000 ms | 0.85 pu | 2000 ms | 1.1 pu, then dashed |
| 10000 ms | 0.90 pu, then dashed | | |

Figure 13 has the same four corners as clause B2(3) of the 2019
regulations, which `cea.py` stores. Figure 14 has the levels and times of
the B2(7) table of 2019, drawn as steps.

## How a run is graded

A voltage run against `cea-2026-draft` gets these checks.

1. **envelope**, regulations 143 and 150. Each dip below 0.90 pu is judged
   against the floor of Figure 13, and each rise above 1.10 pu against the
   ceiling of Figure 14, each measured from its own start. If one goes
   past its curve, ride-through is not required.
2. **repeated dips**, regulations 157 and 158. Reported, never failed, in
   a run with two or more dips below 0.90 pu. It says how many dips there
   are inside 5 minutes and how many of them go below 0.50 pu. If a dip
   takes either count past 15 or past 6, the run is graded up to the start
   of that dip, and the check says so. See below.
3. **stays connected**, regulations 143 and 150.
4. **current ceiling**. Reported as not applicable: the draft sets none.
5. **power recovery**, provisos to 144 and 151. At least 90% of the power
   drawn before the run's first disturbance, reached within 1 second of
   voltage getting back to 0.90 pu and still held when that second is up.
   It is checked after every dip, each from its own return to 0.90 pu. A
   dip followed by the next one before its recovery time is up is not
   checked, and the check names it. When the next dip starts just as that
   time is up, the power just before that dip is what counts. In a run cut
   at the limit of repeated dips, the dip it was cut at counts as the next
   one. Every other code in this package checks recovery after the first
   dip only.
6. **power recovery after over voltage**, proviso to 151. The same, timed
   from the voltage first getting back to 1.10 pu or below after the first
   rise. A dip that starts before the recovery time is up leaves the rise
   unchecked, and the check says so; the dip's own recovery is checked
   under 5. When the dip starts just as that time is up, the power just
   before it is what counts. No other code has this check.

A frequency run gets the range and stays connected, both regulation 159.

Nothing requires the facility to keep drawing power during the
disturbance. The draft's default reactive current priority mode
constrains the active current, and the draft gives no floor for it.

`ridethrough check` reads the facility's `rated_power_mw`. Below 50 MW it
grades nothing and says the ride-through part does not apply. `sweep`,
`simulate`, `repeated` and `reclosing` do the same for the archetypes'
`--rated-power`. `grade` on a run file has no facility size and grades
every run.

A facility description may give `directed_recovery_s`, the recovery time
the facility is set to, within the configurable range of 1.0 to 10 seconds
the draft gives. The draft does not say who sets it. `check` then grades
against that time, and the report's code name says so. Any other code
refuses it.

## Repeated dips

Regulation 157 asks the facility to remain connected through a series of
up to 15 dips below 0.9 pu in any 5 minutes, and through at least 6 below
0.5 pu, as per the LVRT capability. Regulation 158 counts a fault
re-established after an automatic reclose as a separate dip.

**How dips are counted.** A dip is one stretch of voltage below 0.90 pu,
and a deep dip is one whose lowest voltage is below 0.50 pu. A dip is
counted in a 5 minute window from its start, and a window includes both
its ends. Up to 15 dips in any window, up to 6 of them deep, are graded.
At the first dip that makes a window hold 16 dips, or 7 deep ones, the
run is cut at that dip's start: every trace keeps its value from just
before the cut, and everything after it is left out. A failure before the
cut still fails. For the recovery after the last dip before the cut, the
dip the run was cut at is the next dip.

**The test series.** The draft prints no series to test with, so `check`
and `sweep` run one of their own next to the corners of Figure 13. It has
15 dips, the most the draft asks for. Six go to 0.15 pu for 0.3 s, the
deepest corner of the curve, and they are the 6 deep dips the draft asks
for. Nine go to 0.85 pu for 3 s, the longest corner. Each is the most the
curve allows at that depth. The first twelve alternate deep and shallow,
starting deep, and the last three are shallow. Each dip is followed by
nominal voltage for the recovery time in use, 1 s or the time it is set to,
and 10 ms more, so that the recovery after every dip is checked. The 10 ms
is there because the model records every 1 ms, so a gap of exactly the
recovery time can measure up to 1 ms short. With 1 s the series runs 42.94 s
from the start of the first dip to the end of the last, and with the
longest time the draft allows, 10 s, it runs 168.94 s, both inside 5 minutes.
`check` prints it as one more line and `sweep` as one more column,
`series`, and both write it to the JSON report.

**What the series grades.** Each dip is judged against Figure 13, the
facility must stay connected through all 15, and the power must recover
after each. The second proviso to regulation 157 asks the facility to
"meet the performance requirements specified in LVRT conditions" during
the series. The recovery in the proviso to regulation 144 sits under the
LVRT heading, so it reads as one of them, and that is why recovery is
checked after every dip for this code.

## Readings

Carried on the code as `open_questions`.

- **A draft.** The values may change before the regulations are made.
- **Which sites.** The draft names no kind of site, so whether a data
  centre is an inverter-interfaced bulk consumer is a reading.
- **50 MW at the PoI.** Read as the facility's rated power.
- **"Restoration of voltage".** The draft gives it no number. It is read
  as the voltage back in the continuous range of regulation 139: at or
  above 0.90 pu after a dip, and at or below 1.10 pu after a rise.
  Regulations 146 and 153 speak of "the return of the voltage within the
  continuous operating range" in the same way. ERCOT's 2.15(3)(b)
  ("returning to above 0.9 per unit") and EirGrid's CC.7.4.3.2
  ("recovering to 90% of the nominal Voltage") start their recovery clocks
  at the same voltage.
- **The drawings.** Read by eye. Figure 13 is stored as straight lines
  between its labelled corners, Figure 14 as steps. A voltage exactly on
  the thick line is one the facility must ride through, so 0.15 pu for
  exactly 300 ms, 0.85 pu for exactly 3 seconds, 1.3 pu for exactly
  200 ms and 1.2 pu for exactly 2 seconds all must be ridden through.
- **No time limit in the frequency range.** Regulation 159 gives none
  between 47.5 and 49.5 Hz or between 50.5 and 52 Hz, so the whole range,
  both ends included, is one the facility stays connected through for any
  time.
- **Repeated dips.** Regulation 157 asks for at least 6 dips below
  0.5 pu. The 6 is read as the most deep dips graded in one window, so a
  seventh there is past what the draft asks. Regulation 158 counts a
  reclosed fault as a separate dip, but the voltage alone does not show a
  reclose. A reclose after which the voltage gets back to 0.90 pu before
  the fault returns counts as a second dip. One after which it does not is
  counted with the fault before it as one dip, judged against Figure 13
  from the first fault's start. Recovery after each dip is measured
  against the power drawn before the run's first disturbance, and a dip
  followed by the next before its recovery time is up is not checked for
  recovery, nor is a rise followed by a dip that soon. In a run cut at the
  limit, the dip it was cut at counts as the next.

## What is not graded

Carried on the code as `out_of_scope`, each with its reason.

- **132**, the short circuit ratio at the PoI, and operating stably at a
  ratio of 5, or at the actual ratio if that is lower. The model takes the
  voltage as given and has no network, so it cannot show stability
  against one.
- **134 to 136, Figures 11 and 12**, the reactive power capability. The
  facility model carries active power only.
- **140 and 141**, ride-through activation settings and the filtering and
  one-cycle measurement window of protection. Settings, not outcomes.
- **142, Table 6, 144 to 149 and 151 to 156**, the reactive current
  response: step response of 30 ms or less, settling time of 100 ms or
  less, the settling band, the current priority modes, the 1.1 pu
  overload capability, and the K+ and K- gains, which the draft leaves to
  simulation studies for each site. The facility model carries no
  reactive current.
- **159, rated power and proviso**, drawing rated power from 49.5 to
  50.5 Hz and keeping the performance with a voltage variation of up to
  5%. A frequency run is checked for staying connected only.
- **160 and 161**, a rate of change of frequency up to and including
  5.0 Hz per second, averaged over at least 0.1 second. The facility model
  has nothing that responds to it.
- **162**, a positive sequence phase angle change up to and including
  25 electrical degrees. The facility model carries voltage magnitude
  only.
- **163 to 168**, ramp rates, minimum power level, despatch signals and
  reactive power control modes. Control, not ride-through.

## Checking the numbers

```
python validate/check_cea2026.py
python validate/check_cea2026.py --pdf g26 275152.pdf
```

The first reads the corners of Figures 13 and 14 out of
`validate/src_cea_2026_draft.txt` and asserts the package holds the same
curves, then asserts each constant against a quoted sentence, the
frequency range at its ends, and that the code is built from those values.
It runs in CI. The second also checks that each quoted line is on its
stated page of a copy of the Gazette PDF.
