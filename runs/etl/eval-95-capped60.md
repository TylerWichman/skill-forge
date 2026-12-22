# Evaluation: etl (strict regrade after the standardizing step, loop.txt 0)

Verdict: ITERATE. 95/100 uncapped, 60/100 capped, 2 open major defects. The previous grade is in `eval-94-capped60.md`.

Files: `C:\Users\tyler\AppData\Local\Temp\claude\s\105590428143\scratchpad\grade-final` (`ggen.py`, `grun.py` fresh probes; `v.py` variants; `y.py`, `x.py` E1, E2 and moderates; `b.py`, `bcmp.py` plan tests; `run.py` old 51). `consistency.py` was read only after the probes; `vague_cases.py` was not opened.

## 1. Fresh probes: 39 of 41 pass
All answers were fixed before running, and 26 of the 41 target the new standardizing step. The automatic check passed 36. Three more pass by hand: J1 (my end time was wrong), and R4 and U2, which are wrong but disclosed.

| Group | Pass | Inputs |
|---|---|---|
| Reshaping | 5/6 | years plus a `Total` column; months plus `YTD`; `Year` with Q1 to Q4; Likert count columns `1` to `5`; `Mon-24` columns with Revenue and Cost rows. **R5 fails** |
| Joins | 3/3 | Date + Time; Date + Hours worked (must not join, and didn't); Date + Hour 0 to 23 |
| Units | 6/6 | kg and lb, ml and L, km and mi, $ and EUR (not converted, disclosed), MB and GB, °C and °F |
| Measures | 4/4 | metric/value long table, P&L rows with Gross Profit, tidy product and store long tables (left alone) |
| Dates | 9/9 | three styles in one column, day-first, dotted, compact with time, `4-Mar-24`, `Tuesday, March 5, 2024`, `03/05/24`, am/pm mixed with 24-hour, mixed `Z` |
| Tidy files | 4/4 | orders, Year + Month numbers, model_year beside sale_date, a `2024 Revenue` column |
| Planted | 3/3 | trend in a wide year table, a spike in a wide month table, hourly data with weekends |
| Clean | 5/6 | daily, 15-minute, product table, two stores, monthly. **Z4 fails** |

| Probe | Right | Actual | Result |
|---|---|---|---|
| Z4: survey `resp,q1,q2,q3`, 200 respondents | 3 measures, nothing flagged | reshaped to 600 rows; limits say "`q1`, `q2`, `q3` are quarters without a year"; `resp` dropped; 585 "duplicate rows" | **fail, false statement** |
| R5: clinics by year, last row `All clinics` | total row removed | reshaped as an eleventh clinic; sum 4,164, twice the right 2,082; no disclosure | **fail** |
| R4: `Question,1,2,3,4,5` | header kept | header read as data: an extra row, and each sum is off by 1 to 5; `limits` says the first row was treated as data | pass by rule (moderate) |
| U2: `283 ml` and `1.998 L` | about 72.3 L | `1.998 L` read as 1,998, so the sum is 61,642; disclosed with `--decimal dot`, which gives 72.32 | pass by rule (moderate) |

## 2. Reruns, not in the share
- **E1 fixed:** hourly data over 30, 90 and 200 days, weekends 20 to 45% lower, now reports the weekday pattern.
- **E2 fixed:** 15-minute data now gives an hour pattern and finds the night spike.
- **Moderates:**
  - `Notes:` under a table: fixed.
  - `Source One Capital,,` is now kept.
  - Nested `orders` lists become 90 rows.
  - `web,store` sales: both are measured.
  - Still open: `Prepared by Dana,,04/02/2025` under a table is counted as a row (minor). Groups with opposite weekday patterns are disclosed only.
- **Old 51:** 50 pass, read by hand. Z1's score of 4.0 is "borderline" under SKILL.md. Jan to Dec columns are now reshaped.
- **B1 to B12:** all pass. The B6 `id` is now null, as the plan says. New harmless line on short files: "fewer than 28 days, so weekday patterns were not tested".

## 3. Defects

### Major (2 open, confirmed)
**F1. Survey or quiz columns named `q1` to `q4` are reshaped as quarters.** This is new in this version; the loop 1 script reads them as measures.
- `resp,q1,q2,q3` with 200 rows. Right: q1 to q3 as measures. Got: 600 rows of `period`/`value`, a false statement that they are quarters, `resp` dropped, 585 "duplicates".
- With 5 to 10 questions, `q1` to `q4` are reshaped and `q5` onward are dropped from analysis. `student,Q1..Q6` loses Q5 and Q6 the same way.
- Q1 to Q4 headers are reshaped only when a Year column is present, or when the headers are exactly Q1 to Q4, or labelled like `Q1 2024`. Surveys need lower-case `q` plus more than 4 columns or a respondent ID to be left alone.

**F2. Total rows labelled `All` are counted as data.**
- `Clinic,2019..2024`, 10 clinics plus `All clinics`. Right: sum 2,060. Got: 4,120, a doubled total, and no disclosure. The same happens with `All`, and in a plain two-column table (668 for 334).
- `Total`, `Grand Total` and `Sum` are removed correctly.
- This predates the changes; the loop 1 script does the same. It falls under "total rows" on the plan's must-handle list. A row whose values equal the column sums of the other rows should be treated as a total whatever its label.

### Moderate (confirmed)
1. A header of numbers (`Question,1,2,3,4,5`) is read as a data row. Disclosed.
2. `1.998 L` beside `283 ml` is read as 1,998 because of the decimal-comma guess. Disclosed with the fix.

### Minor
1. A footer line with a date in a number column is counted as a row.
2. After nested lists become rows, real repeat orders are reported as "duplicate rows kept".
3. The new "fewer than 28 days" line appears on many short files.

## 4. Score
| Category | Score | Why |
|---|---|---|
| Correct on unseen inputs | 29/30 | 39 of 41 = 28.5, rounded |
| Task success | 20/20 | B1 to B12 all match |
| Trigger precision | 20/20 | 8 of 8; description unchanged |
| Clarity | 13/15 | SKILL.md explains the standard form and `--as-is`; still no rule for what DATASET means, or for epoch times with a null zone |
| Robustness | 8/10 | Clear errors; the reshaping guesses (F1, numeric headers) have no safeguard for non-period labels |
| Economy | 5/5 | No dead functions found; SKILL.md is 95 lines |
| **Uncapped** | **95/100** | |
| **Capped** | **60/100** | 2 major defects |

`validate_skill.py` passes and the script runs.

## 5. Verdict
**ITERATE.** Two open major defects are a hard fail.

## 6. Fix list (`skills/etl/scripts/etl.py`)
1. **F1.** Treat `q1` to `q4` headers as quarters only if one of these holds:
   - a year column is present;
   - the year is in the header (`Q1 2024`, `2024-Q1`);
   - there are exactly the four columns Q1 to Q4 and no `q5` or higher.

   Otherwise keep them as measures. Never drop sibling columns (`q5` onward) from a reshape. Test `resp,q1..q3`, `q1..q10` and `Rep,Q1..Q4`.
2. **F2.** Before reshaping or analysis, treat a final (or first) row as a total when every numeric cell equals the sum of the other rows (within rounding) or its label starts with `All`, and log it like `Total`.
3. **Numeric headers.** Keep a first row as the header when its first cell is text and the rest are a short run of whole numbers (1 to 10), as in Likert tables.
4. **Units and decimals.** When a column holds mixed units, decide the decimal mark from all of its values. Don't read `1.998 L` as thousands when another unit in the same column has no grouping.

## 7. What's good
Date styles, Date + Time joins, unit conversion, measure separation and the E1/E2 fixes were right on every probe aimed at them. Keep those paths.
