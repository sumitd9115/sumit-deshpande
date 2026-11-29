Full name: Sumit Nitin Deshpande <br>
Email: sumitd9115@gmail.com <br>
Video: https://drive.google.com/file/d/1G7qGljl62XkQ2DT1UP5m8hFi6rTVIFLc/view?usp=sharing <br>
Run: python checker.py <br>

# Weather network quality checker

Needs Python 3 with the packages in `requirements.txt` (`pip install -r requirements.txt`).
`flags.csv` is written into the folder you run the command from.
The data pack is not part of this repository.

## What each check does

Thresholds are in `LIMITS` at the top of `checker.py`. They are judgement calls, not calibrated values.
No station ids or dates are written into the rules.

| Check | Rule | Action |
|---|---|---|
| Logger clock | GPS time (valid checksum, valid fix) differs from logger time by over 2 min; the first and last row come from the jump in record times | correct |
| Position, elevation | GPS median is over 1 km or 100 m from `stations.csv` | correct |
| Duplicates, conflicts, gaps | Exact copies, same time with different values, absent 10-minute rows | exclude |
| Temperature spike | Over 15 °C from the 1-hour running median | exclude |
| Stuck sensor | 3 h of identical temperature, pressure or wind direction | exclude |
| Humidity | Episode near 100% that goes above 102% | exclude |
| Rain gauge | No tips while the neighbour median totals 10 mm or more; or a burst neighbours do not see | exclude |
| Pressure step | Sudden shift of 3 hPa or more against neighbours that persists over 3-day medians | correct |
| Wind level | Ratio to neighbours falls below 0.5 or rises above 2 and stays | exclude |
| Sunshine warm bias | Sunny readings rise 1.2 °C or more against neighbours while nights change much less | exclude sunny readings |
| Real events | Heavy rain, or sharp temperature change unusual for the time of day, also seen elsewhere | keep |

Before comparing stations, each station's median over the record is subtracted from pressure and temperature,
so that altitude does not look like a fault.

## Assumptions

- `start_utc` and `end_utc` are the first and last affected record. For a wrong clock they are **corrected** times;
  the note gives the original logger stamps and file rows. Other flags on that station also use corrected times.
- Missing data is listed as `exclude`. For duplicates, only the extra copies are dropped.
- For the sunshine bias, only readings with `ghi_wm2` above 400 are excluded (see the note).
- The maintenance log is not read by the program.

## Testing

The checker was run on altered copies of the pack (the test script is not in this repository):

- Renaming and reordering stations gave identical flags.
- Planted faults were detected: pressure step, wind scaling, sunshine bias, blocked gauge, stuck pressure,
  temperature spike and clock error. Some detected start times differ from the planted ones.
- Two-week slices were used to look for false alarms.

These tests reuse the same weather and were also used to fix bugs, so they are not independent proof
that the checker works on an unseen pack.

## Limitations and what is not done

- Neighbour checks need at least 4 stations and assume most are healthy. They have not been designed for stations
  in very different climates.
- Level-change checks (wind, sunshine bias) need many days on both sides. A fault present from the first day,
  or one that starts near either end, can be missed. They find one change per station.
- Not detected: slow drift, sunlight sensor faults, wind direction offset, small rain under-catch.
- Pressure correction is a single constant estimated from neighbours. Several steps at one station are untested.
- Faults that end and recover are handled poorly by the wind and sunshine checks, which flag to the end of the record.
- `keep` rows cover only heavy rain and sharp temperature changes. Other odd but real behaviour is not listed.
- Start of the blocked gauge, the high humidity episode and the sunshine bias are uncertain.
