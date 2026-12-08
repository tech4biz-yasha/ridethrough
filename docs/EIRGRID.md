# Ireland: EirGrid's Grid Code and MPID 345

Since 27 October 2026, the Grid Code in Ireland has required every demand
facility connected to the transmission system, data centres included, to
ride through faults. The rule is Grid Code Modification MPID 345. This
page sets out what this package takes from it, where each value is
printed, who each clause binds, and the readings the grading rests on.

## Sources

| key | document |
| --- | --- |
| `gc18` | EirGrid Grid Code, Version 18, issue date 27 October 2026 |
| `cru` | Commission for Regulation of Utilities, Grid Code Modification MPID 345 and Compliance and Derogation Framework Decision Paper, CRU2026145, published 22 September 2026 |
| `rec` | EirGrid, MPID 345 Recommendation Paper, submitted to the CRU on 1 April 2026 |
| `guide` | EirGrid, Fault Ride Through (FRT) / Active Power Recovery (APR) Study Assessment Guide for Demand Facilities, March 2026 |

The values come from the Grid Code. The decision paper gives the approval
and when it took effect: the CRU approved MPID 345 and said it "will come
into effect five weeks from the date of this Decision", which from 22
September 2026 is 27 October 2026. The Recommendation Paper is used for one
thing, what "remain connected" means. The guide is used for its test
faults and for how it marks a late recovery.

Each quoted sentence, with its document and page, is in
`validate/src_eirgrid.txt`, together with where each PDF was downloaded
and its sha256.

## Who each clause binds

The Grid Code marks some requirements with a symbol and a border, and
Table 1, Demarcation of Requirements, says which users each symbol
covers. Requirements with no mark apply to all relevant users.

- CC.7.4.2, with the frequency table and the continuous voltage ranges,
  sits inside a border carrying the symbol Table 1 gives to DCC Units.
- CC.7.4.3.1 and CC.7.4.3.2, the rules MPID 345 added, sit outside that
  border. The decision paper says MPID 345 applies to "all current and
  future transmission-connected Demand Facilities".

So the fault ride-through curve and the recovery after it bind every
transmission-connected demand facility, and the frequency table binds DCC
Units. The Recommendation Paper says EirGrid intends to apply CC.7.4.2.1
and CC.7.4.2.2 to non-DCC units too, which needs a consultation and a
cost-benefit analysis first. The frequency checks name the clause as
"CC.7.4.2.1, DCC Units" for that reason.

The symbol for DCC Units and the one for Non-DCC Units differ only by a
stroke, which the PDF's text layer does not carry, so which one the
border has was read by eye.

## The values as printed

**Figure CC.7.4.3.2** (`gc18`, page 119, printed page 103). A drawing with
no text behind it, so its labels were read by eye: "0.15, 0%", "0.15, 50%",
"0.45, 50%" and "0.45, 90%". The line starts at 0 seconds and 0%, and is
drawn flat from each label to the next.

| from fault inception | the voltage must stay on or above |
| --- | --- |
| 0 to 0.15 s | 0 pu |
| 0.15 to 0.45 s | 0.50 pu |
| after 0.45 s | 0.90 pu |

The same four labels appear on the figure in the Recommendation Paper
and on Figure 4 of the guide.

**Recovery** (CC.7.4.3.2). "Following clearance of the Fault Disturbance,
the Demand Facility should return to at least 90% of its prefault Active
Power Demand within 500 ms of the Transmission System Voltage recovering
to 90% of the nominal Voltage."

**Continuous voltage range** (CC.7.4.2.2), for an unlimited time:

| system | kV | pu |
| --- | --- | --- |
| 400 kV | 360 to 420 | 0.9 to 1.05 |
| 220 kV | 198 to 245 | 0.9 to 1.114 |
| 110 kV | 99 to 123 | 0.9 to 1.118 |

The curve is the same at every voltage and the range is not, which is why
there are three codes: `eirgrid-110`, `eirgrid-220` and `eirgrid-400`.

**Table CC.7.4.2.1**, minimum time to remain operational without
disconnecting:

| frequency | time |
| --- | --- |
| 47 to 47.5 Hz | 20 seconds |
| 47.5 to 48.5 Hz | 90 minutes |
| 48.5 to 49 Hz | 90 minutes |
| 49 to 51 Hz | Unlimited |
| 51 to 51.5 Hz | 90 minutes |
| 51.5 to 52 Hz | 60 minutes |

**Rate of change of frequency** (CC.7.4.3.1). Remain connected "up to and
including 1Hz per second as measured over a rolling 500 milliseconds
period". Not graded, for the reason below.

## How a run is graded

A voltage run against an EirGrid code gets four checks.

1. **envelope**, CC.7.4.3.2. Whether each dip stays on or above the
   curve, measured from the moment that dip falls below 0.90 pu, so a
   reclosing train is judged dip by dip. If one does not, ride-through is
   not required.
2. **stays connected**, CC.7.4.3.2.
3. **current ceiling**. Reported as not applicable: the Grid Code sets
   none.
4. **power recovery**, CC.7.4.3.2. At least 90% of the power drawn before
   the dip, reached within 500 ms of voltage first getting back to 0.90 pu
   and still held when those 500 ms are up. In a run with more than one
   dip, recovery is checked after the first only, as it is for every code
   in this package except `cea-2026-draft`.

A frequency run gets the table and stays connected, both CC.7.4.2.1.

Two things are deliberately not checked. EirGrid's Recommendation Paper
explains "remain connected" as remaining electrically connected to the
transmission system, and says that during the dip demand may switch to
backup systems. So nothing requires the facility to keep drawing power
during the dip, and no current ceiling applies. And CC.7.4.2.1 asks a
facility to remain synchronised and operate, and says nothing about how
much power it draws, so the keep-consuming check that ERCOT's 2.6.4(5)
has is left out.

## Readings

These are carried on each code as `open_questions`.

- **The guide tests a dip the Grid Code does not require.** The guide's
  test faults include 0.89 pu held for 2 seconds: A5, A10, A15 and A20 in
  Table 11, and B5, B10, B15 and B20 in Table 12. The curve asks for
  0.90 pu from 0.45 seconds on, so the Grid Code does not require that dip
  to be ridden through, and this package grades it as not required.
- **"Should" is scored.** The recovery clause says the facility "should"
  return to 90%, not "shall". It is scored here, because Table 16 of the
  guide prints a 700 ms recovery in red, the colour the guide uses for a
  non-compliance. The guide says its sample values are for demonstration
  only. ERCOT's "should" in 2.6.4(5) stays reported and not scored, as
  before.
- **Shared ends in the frequency table.** Each range runs from one value to
  the next, so neighbouring rows share an end. A shared end goes to the
  row nearer 50 Hz, which is the longer time. Below 47 Hz or above 52 Hz
  the table says nothing, and ride-through is not required.
- **A dip that ends on a corner is on the curve.** 0 pu for exactly
  150 ms and 0.50 pu for exactly 450 ms must be ridden through. EirGrid's
  own test faults A1 and A3 sit on those two corners.

## What is not graded

Carried on each code as `out_of_scope`, each with its reason.

- **CC.7.4.3.1**, the rate of change of frequency. The facility model has
  nothing that responds to it, and a relay's own setting and window cannot
  be compared cleanly with a rolling 500 millisecond measure.
- **CC.7.4.3.2**, the post fault ramp up rate, which the TSO and the
  facility owner agree. The Grid Code gives no value.
- **CC.7.4.2.3**, agreeing controls, protection and settings with the TSO
  in advance. A process.
- **CRU2026145**, reporting a non-compliance and requesting a derogation
  under the Compliance and Derogation Framework. A process.

## EirGrid's test faults, run through the model

```
python examples/eirgrid_test_faults.py
```

Runs the guide's five three-phase faults, A1 to A5, through every
archetype and grades them against `eirgrid-110`. It is not the study the
guide asks for. The guide sets the prefault voltage at 0.9 pu in Table 11
and at 1.118 pu in Table 12, and asks for unbalanced faults and an
auto-reclosing case as well. The model starts from 1.0 pu and takes a
balanced sag. Nothing in it is a measurement.

## Checking the numbers

```
python validate/check_eirgrid.py
python validate/check_eirgrid.py --pdf gc18 GridCodeVersion18.pdf
```

The first parses the table, the three ranges and the figure's labels out
of `validate/src_eirgrid.txt` and asserts the package holds the same, then
asserts each constant against a quoted sentence and that the three codes
are built from those values. It runs in CI. The second also checks that
each quoted line of a document is on its stated page of a copy of the
PDF. Give `--pdf` once for each of `gc18`, `cru`, `rec` and `guide` you
have.
