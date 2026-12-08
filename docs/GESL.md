# The reader on a real plant's recordings

This page runs ridethrough's recorder file reader on ten public
point-on-wave records from one plant's own recorder, and compares what it
works out with the PMU values that the same device recorded for the same
events. It checks the reader. It does not grade the plant: see the limits
at the end.

## The records

The records come from the Grid Event Signature Library (GESL), from Oak
Ridge, Lawrence Livermore and Pacific Northwest National Laboratories. GESL
asks to be cited as:

> Oak Ridge National Laboratory, Lawrence Livermore National Laboratory,
> Pacific Northwest National Laboratory, March 29, 2025, "Grid Event
> Signature Library", GESL, https://gesl.ornl.gov.

They are GESL's Provider 12 records 6101 to 6110, downloaded on 8 December
2026. GESL describes Provider 12 as a plant connected to the distribution
system, with a 4 MW solar array and a 1 MW, 4 MWh battery. It records PMU
values at 30 frames a second at the point where each of the two connects,
and short point-on-wave records from the same points when an event
triggers them, both on the same device.

The files themselves are not in this repository. GESL describes its data
as free to use and publicly available, and this page publishes only what
ridethrough worked out from it. To run the comparison yourself, see the
last section.

Eight longer PMU-only records from the same provider, 6121 to 6128, were
used only to check the CSV reader on files that end with rows carrying no
time. They are not part of the comparison below.

## What the files hold

1. Each record has a point-on-wave file and a PMU file. Both count time in
   seconds from 0, and neither says how far apart their two zeros are.
2. The point-on-wave file has voltage and current on each phase for the
   solar side and the battery side. The files do not state units. Voltage
   reads about 1 at normal voltage once its RMS is taken, as the PMU's
   voltage magnitudes do.
3. Each point-on-wave file holds 960 samples over 0.991 to 0.999 s. GESL
   lists the rate as 480 samples a second, but the files average between
   959.618 and 967.932 samples a second: 16 samples in each measured cycle,
   as GESL's description of Provider 12 says. So the time between samples
   follows the grid frequency. Until the change described in
   `docs/RECORDINGS.md` under uneven time steps, ridethrough read these
   files but would not measure them.
4. The PMU file has, for each side, the magnitude and angle of each phase
   voltage and current, and frequency. Its times are given to the
   millisecond.

## How they were compared

`validate/compare_gesl.py` does the comparison. For each record it:

1. reads the point-on-wave file with `recording.read_csv` and works out,
   for each side, one-cycle RMS voltage on each phase, frequency over three
   cycles from the positive sequence, and Real Power;
2. finds the time offset between the two files, in steps of 0.5 ms from 0
   to 80 ms, at which the changes in the solar side's RMS voltages from
   one PMU frame to the next best match the PMU's. That offset is used for
   both sides;
3. sorts each PMU frame into steady or changing. A frame is steady where
   every phase is above 0.5 and stays within 0.01 over 1.5 cycles either
   side. Every other frame is changing;
4. finds where the disturbance starts, as the first time any phase's RMS
   voltage moves 0.02 from its first value, and keeps the frames at least
   20 ms before that;
5. compares voltage on every frame, and frequency and Real Power on the
   frames before the disturbance. The PMU's Real Power is worked out from
   its phasors, and is compared only where it is at least 0.5 in the files'
   units.

## What came out

The offsets are in milliseconds, from each PMU time to ridethrough's time
stamp, which is the end of its one-cycle window. The differences are the
largest on any phase, in per unit.

| Record | Description in GESL | Offset | Steady frames | Steady, solar | Steady, battery | Changing, solar | Changing, battery |
|---|---|---|---|---|---|---|---|
| 6101 | Inverter deenergized; Non-symmetric fault | 43.5 ms | 4 | 0.0029 | 0.0039 | 0.142 | 0.299 |
| 6102 | Inverter deenergized | 24.0 ms | 4 | 0.0015 | 0.0010 | 0.159 | 0.313 |
| 6103 | Non-symmetric fault | 40.0 ms | 24 | 0.0005 | 0.0007 | 0.006 | 0.044 |
| 6104 | Inverter deenergized | 31.5 ms | 4 | 0.0016 | 0.0019 | 0.173 | 0.179 |
| 6105 | none given | 23.5 ms | 25 | 0.0012 | 0.0019 | 0.006 | 0.027 |
| 6106 | Non-symmetric fault | 34.0 ms | 24 | 0.0027 | 0.0034 | 0.004 | 0.019 |
| 6107 | Inverter deenergized; Non-symmetric fault | 28.0 ms | 4 | 0.0008 | 0.0006 | 0.218 | 0.218 |
| 6108 | none given | 53.0 ms | 22 | 0.0011 | 0.0016 | 0.007 | 0.046 |
| 6109 | none given | 40.5 ms | 22 | 0.0007 | 0.0010 | 0.007 | 0.011 |
| 6110 | Non-symmetric fault | 24.5 ms | 23 | 0.0012 | 0.0007 | 0.015 | 0.020 |

1. The offset between the two files is different for each record, from
   23.5 ms to 53.0 ms.
2. On steady frames, 156 on each side across the ten records, ridethrough's
   voltage is within 0.0029 per unit of the PMU's on the solar side and
   within 0.0039 on the battery side. The median difference is 0.0004 on
   both.
3. Before the disturbance, 43 frames on each side, ridethrough's frequency
   is within 0.039 Hz of the PMU's on the solar side and within 0.029 Hz on
   the battery side. The median difference is 0.005 Hz on both.
4. Before the disturbance, ridethrough's Real Power is within 0.19% of the
   PMU's on the solar side, in the six records where it was producing, and
   within 1.16% on the battery side, in the two records where the battery
   was exchanging power, 6101 and 6106.
5. On changing frames, the six records that do not say "Inverter
   deenergized" agree within 0.015 per unit on the solar side and within
   0.046 on the battery side.
6. The four records that say "Inverter deenergized", 6101, 6102, 6104 and
   6107, differ by up to 0.218 per unit on the solar side and 0.313 on the
   battery side. On every frame where they differ by more than 0.05, the
   PMU's own voltage on that side moved by at least 0.059 per unit from the
   frame before. From these files there is no telling which of the two
   values is nearer the voltage at that moment.

## What this shows and does not show

1. The PMU and the point-on-wave come from the same device. This compares
   ridethrough's arithmetic with the device's on the same samples. It is not
   a check against a second instrument.
2. The offset between the files is found from the same data the comparison
   uses, so the numbers on changing frames are the closest that alignment
   allows. The numbers on steady frames barely depend on it.
3. The offset is found on the solar side and used for the battery side.
   Found on the battery side alone, it comes out within 5.5 ms of the solar
   side's.
4. This is one plant, one recorder model and ten records of about one
   second each. Treat a file from a recorder model the reader has not seen
   as unproven, and compare a few values against the recorder vendor's
   viewer.
5. The plant is 4 MW and connected to the distribution system. PRC-029-2
   covers plants on the bulk power system, and plants of 20 MVA or more
   connected at 60 kV or above, so it does not apply here, and no record
   was graded. The grading has still not been run on a record from a real
   plant.

## Running it yourself

1. Register at https://gesl.ornl.gov and sign in.
2. On the Dashboard, open Data Sources and tick Provider 12 only, then
   click Load.
3. Tick records 6101 to 6110 and click Download.
4. Unzip each download into its own folder inside one folder, so that it
   holds `sigId-6101/sigId-6101-PoW.csv` and so on.
5. From the root of this repository, run:

```
python validate/compare_gesl.py path/to/that/folder
```

It prints one line for each side of each record and a total for each
side. `--json` writes the same as JSON. The script is not run in CI,
because CI has no GESL data. `tests/test_compare_gesl.py` runs it on
made-up records laid out the way GESL lays them out.
