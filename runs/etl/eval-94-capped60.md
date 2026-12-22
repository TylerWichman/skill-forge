# Evaluation: etl (standalone regrade after the D1/D2 fixes, loop.txt 0)

Verdict: ITERATE. 94/100 uncapped, 60/100 capped, 2 open major defects. The previous grade is in `eval-91-capped60.md`.

Files: `C:\Users\tyler\AppData\Local\Temp\claude\s\105590428143\scratchpad\grade-final` (`fgen.py`, `frun.py` fresh probes; `run.py` old 51; `d1.py` D1/D2 shapes; `x.py`, `y.py`, `z.py` suspected defects; `b.py` plan tests; `sim.py` false alarms). `vague_cases.py` was not opened during this regrade.

## 1. Fresh probes: 40 of 41 pass
Assertions were fixed before running. The automatic check passed 38; C4 and Z6 pass by hand.

| Group | Pass | Inputs |
|---|---|---|
| Numbers | 5/5 | rupee lakh grouping, `($1,234.50)`, comma decimals, no-break-space thousands, `72°F` |
| Dates | 5/5 | `Jan-23` months, day-first with times, ambiguous dates (disclosed), ISO weeks, hourly AM/PM |
| Column meaning | 5/5 | repeated customer IDs (outlier named by order ID), counts named like labels, two date columns, `web`/`store` sales, emails |
| Table layouts | 5/5 | legitimate last row with one cell (2 files, kept), notes under a Grand Total, xlsx title and source note, regional subtotals |
| JSON | 4/5 | cursor, complete `count`/`next`, Google Sheets `values`, Elasticsearch hits. **J5 fails** |
| Planted | 10/10 | value 5.6 standard deviations out in 2,000 rows; 6-hour and 5-day anomalies; night spike in hourly data; opposite teams with a weekday pattern; salary within its level; 12% monthly growth; step; one thin day in 200; age 230 and 98.6 among Celsius |
| Clean | 6/6 | hourly temperatures, 700 days with weekends, 1,200 skewed amounts, two lines, 36 months, 1,000 tickets |

| Hand-checked | Right | Actual | Result |
|---|---|---|---|
| J5: 30 customers, each with a list of `orders` | list not analyzed, and said so | `orders` is a text column; no `limits` line | **fail** |
| C4: `store` holds store sales, falling | trend, or disclosed | read as a label; `limits` says so and to rename it | pass |
| Z6: 1,000 tickets | nothing | 4 duplicate rows kept; they really are duplicates | pass, assertion wrong |

## 2. Reruns, not in the share
- **Old 51:** 48 pass automatically, 49 with P5 by hand as before. Z3 (p = 0.009, now called borderline by SKILL.md) and Z8 (score 3.55, also borderline) still show an entry.
- **Old failed probes and majors:** the 6 file probes and every M1 to M5 reproduction are still right (K7 now lists 1 mild value). The A3 server probe was not rerun.
- **False alarms:** clean files listing an outlier fell from 34 to 1 of 80 (1,000 normal rows), 38 to 4 (1,500 log-normal) and 17 to 4 (400 days). The 24-month files stay at 6 of 80.
- **B1 to B12:** no result changed except the B12 expected value, 371.10 instead of 371.26, still in range. The B6 outlier `id` is still the sku where the plan says null. Findings were checked, not replies.

### D1 and D2
| Item | Status |
|---|---|
| D1 daily data over 120 days | **Fixed.** Right on 121 and 365 days, with a trend, a 20-day gap, two series, several rows per day, 1,000 days with a season, Monday peaks in business days, and no false pattern on 500 plain days |
| D1 two groups with opposite weekday patterns | Partly: the odd day is named through its total, and `limits` says a pattern was not identified |
| D2 notes under a table | **Mostly fixed**, dropped and disclosed. Leftovers in moderate 1 |

## 3. Defects

### Major (2 open, both confirmed)
**E1. Weekday patterns vanish from hourly data.** The hourly pass overwrites the daily result (the loop near line 3325 copies `weekday_patterns` from the hourly analysis, which can only find hour patterns).
- Input: `time,hits`, one row an hour for 90 days, a day and night cycle, weekends 45% lower.
- Right: hour pattern and weekday pattern. Got: `hour_patterns` only, `weekday_patterns` empty, nothing in `limits`. The same happens with no daily cycle (then no pattern at all), at 30 and at 200 days, and with weekends 20% lower.
- The loop 1 version reported this pattern on the same file, so this is a regression.
- Planted hourly spikes are still found.

**E2. Time-of-day patterns are not looked for at 15-minute spacing, and nothing says so.** The hourly pass only runs when the typical gap is 30 to 90 minutes.
- Input: `time,hits` every 15 minutes for 45 days, about 200 at night and 1,600 at midday, with 1,550 at 01:00 on one night.
- Right: hour pattern, that row flagged, or a disclosure. Got: no pattern, no outlier, empty `limits`. The same shape at 30 and 60 minutes is right.
- Meter and sensor exports are often at this spacing, so it counts as ordinary input. The loop 1 version misses it too.

### Moderate (confirmed)
1. **Notes, leftovers.** `Notes:,,` under a table is still counted as a row (13 for 12), silently. A real last row with a name and blanks is dropped when the name looks like a note (`Source One Capital,,`), though this is disclosed. Three uneven note lines under 12 rows stop with exit 3, which is loud and convertible.
2. **Nested lists are not disclosed** (J5). The plan says unloaded lists must be. SKILL.md has the remedy but nothing prompts it.
3. **A measure named `store`** (`date,web,store`) is not analyzed, although its values are nearly all different. Disclosed.

### Minor (confirmed)
1. The higher cutoff misses a value 4.5 standard deviations out in 5,000 rows; 5 is found.
2. 6 of 80 clean 24-month files list an outlier.
3. B6 `id` differs from the plan.

## 4. Score
| Category | Score | Why |
|---|---|---|
| Correct on unseen inputs | 29/30 | 40 of 41. E1 and E2 came from follow-up tests of the new code, so they count as defects, not in the share |
| Task success | 19/20 | B6 `id` |
| Trigger precision | 20/20 | 8 of 8; description unchanged |
| Clarity | 13/15 | (sum)/(mean), one row in several columns and weak evidence are now covered. Open: epoch times with a null zone, what DATASET means |
| Robustness | 8/10 | Silent at 15-minute spacing; note leftovers |
| Economy | 5/5 | Dead function gone |
| **Uncapped** | **94/100** | previous 91 |
| **Capped** | **60/100** | 2 open major defects |

`validate_skill.py` passes and the script runs.

## 5. Verdict
**ITERATE.** The open major defects are the only hard fail.

## 6. Fix list (`skills/etl/scripts/etl.py`)
1. **E1.** When copying results from the finer pass, keep the daily `weekday_patterns` when the finer unit is the hour. Better, also use weekday medians in the hourly baseline. Past 120 days, compute the weekday pattern from daily means for hourly data too. Test 30, 90 and 200 days.
2. **E2.** For gaps under 30 minutes, group by hour for the pattern and judge each row against its hour. If that is not done, add a `limits` line saying time-of-day patterns were not tested.
3. **Notes.** Treat a bare `Notes:` or `Note:` row as a note even with trailing commas. Require a colon after Source, or a sentence, before dropping a row.
4. **Nested lists.** Add a `limits` line naming any column that holds JSON lists.
5. **Labels.** Don't apply the name rule when nearly every value in a whole-number column is different and the name is `store` or similar without `id`, `no` or `number`.

## 7. What's good
All 10 planted-pattern probes and all 6 clean files are right, so the higher cutoff paid off without hiding clear anomalies. Keep it.
