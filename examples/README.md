# Example runs

Each run file describes one run: what the grid voltage did, and what the
facility did in response. Grade one with:

    ridethrough examples/sag_065pu_400ms.json

These two are hand-written illustrations, not measurements. No facility was
measured to produce them. Measured runs will live under `results/` once the
facility model lands in 0.2.0.

## Two made-up recorded events at a generator

With the package installed:

    python examples/recorded_events.py some/dir
    ridethrough event some/dir/stops_in_the_sag.json --html report.html

The script builds two events at a made-up 230 kV solar plant delivering
100 MW, writes each as a COMTRADE file with a JSON description beside it,
and grades both against NERC PRC-029-2. All three phases fall to 0.45 per
unit for 0.20 seconds, which Table 2 of the standard asks the plant to ride
through for 1.20 seconds. In the first event Real Power falls with the
voltage and comes straight back. In the second the plant stops exchanging
current 80 milliseconds into the sag and stays off. Nothing in either is a
measurement. `docs/EVENTS.md` says how each clause is judged.

## A made-up recorded event at a solar plant in India

With the package installed:

    python examples/cea_recorded_event.py some/dir
    ridethrough event some/dir/restores_late.json --html report.html

The script builds one event at a made-up 220 kV solar plant, commissioned
in 2022 and delivering 100 MW, writes it as a COMTRADE file with a JSON
description beside it, and grades it against clause B2 of the Central
Electricity Authority's connectivity regulations as amended in 2019. All
three phases fall to 0.40 per unit for 0.25 seconds, which the curve in
B2(3) asks the plant to stay connected through, and it does. Its Real Power
then comes back to 90% of the pre-fault level 1.6 seconds after the voltage
is restored, where the proviso to B2(3) gives 1 second. The record runs
for 11 seconds, long enough to take in the 10 seconds the curve covers from
the start of the dip. Nothing in it is a measurement. `docs/CEA.md` says
how each sub-clause is judged.

## EirGrid's test faults, run through the model

With the package installed:

    python examples/eirgrid_test_faults.py

EirGrid's Fault Ride Through (FRT) / Active Power Recovery (APR) Study
Assessment Guide for Demand Facilities, March 2026, lists the faults a
demand facility in Ireland is asked to study. The script takes the five
three-phase ones from its Table 11, A1 to A5, runs each through every
archetype and grades the result against the EirGrid code for a 110 kV
connection. A5 holds 0.89 pu for 2 seconds, which the Grid Code's curve
does not require a facility to ride through, so it comes out not
required. This is not the study the guide asks for: the guide sets the
prefault voltage at 0.9 pu and 1.118 pu and asks for unbalanced faults
and an auto-reclosing case as well, and the model starts from 1.0 pu with
a balanced sag. Nothing in it is a measurement. `docs/EIRGRID.md` says how
each obligation is judged.

## The two counting cases

With the package installed:

    python examples/counting_cases.py

Two voltage events, each counted two ways against a band table. In each
case one way of counting requires the facility to ride through and the other
does not.

Case 1 is one sag through two bands: 0.45 pu for 0.2 s, then 0.85 pu for
1.9 s. Counted band by band it stays inside every band's time. Counted as
total time below each band's upper edge it spends 2.1 s below 0.90 pu,
against the 2.0 s allowed there.

Case 2 is six sags to 0.85 pu, each 0.4 s, inside 90 seconds. Assessed one
at a time, each is inside the 2.0 s allowed. Added together they come to
2.4 s.

The output marks the reading this package uses in each case and prints the
package's own verdict next to it. The other reading is worked out in the
script, from the same table. Why the package reads the table the way it does
is in `docs/METHOD.md`, section 3.

These are the two cases in Tech4Biz's comments of 26 November 2026 on PJM's
filing on operational requirements for Large Computational Load, FERC Docket
No. ER27-522-000. The comments state them against PJM's draft Manual 14B,
Attachment D-2, Table 1, as presented to the PJM Planning Committee on
6 October 2026. That table is a draft and is not in this package, so the
script runs the same two events against ERCOT Section 2.15(3), Table A. From
0.35 pu upward that draft table gives the same times as ERCOT's, and neither
case goes below 0.45 pu, so the times and limits the comments quote are the
ones printed.

The comments give the count, depth and duration of the six sags and the
90 seconds. The spacing of one sag every 15 seconds is ours.
