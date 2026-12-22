# Evaluation: etl (iteration 2, after the direct fixes; standalone, loop.txt 0)

51 fresh probes, assertions fixed before running and before opening the build log or `vague_cases.py`. The plan and SKILL.md were read first, and the earlier evaluation was opened only after the probes had run. Files, generator, checks and outputs: `C:\Users\tyler\AppData\Local\Temp\claude\s\105590428143\scratchpad\grade-final` (`gen.py`, `run.py`, `sim.py`, `s.py`, `old.py`, `b.py`).

## 1. Fresh probes: 47 of 51 pass

The automatic check passed 43. Read by hand, 4 more pass because the assertion was wrong (P5, Z1, Z4, Z7) and 4 are real failures.

| Group | Pass | Inputs |
|---|---|---|
| Numbers | 7/7 | SAP trailing minus, Swiss `CHF 1'234.50`, percent mixed with fractions, GB and MB, `$1.25M`/`$875K`/`Call for price`, `<0.5` and `ND`, 1,200 German euro rows |
| Dates | 7/7 | RFC 2822, dd.mm.yyyy, Excel serials, `1/05/24` week endings, offsets across a DST change, `2024-Q1`, `2015-16` school years (not read, disclosed) |
| Column meaning | 7/7 | zip and phone, survey code 99, year_built beside sold_date, a per-row `total`, part codes like `1E05`, region `NA`, employee, manager and department numbers |
| Table layouts | 6/7 | no header, Markdown, xlsx with title and total rows and a second sheet, UTF-16 TSV, Jan to Dec columns, 1,100 cp1252 rows with line breaks inside quotes. **L1 fails** |
| JSON and APIs | 8/8 | Open-Meteo, GeoJSON, 1,000-line JSONL, exchange rates keyed by date, total 240 with 100 returned, `Link` header paging, `has_more`, error body with status 200 |
| Planted | 6/7 | opposite regions, one-step change, one slipped decimal in 1,200 rows, `-999` codes with a 5-day gap, yearly pattern, one quiet day in 80. **P1 fails** |
| Clean | 6/8 | **Z3 and Z8 fail** |

| Probe | Right answer | Actual | Result |
|---|---|---|---|
| P1: 1,500 orders over 500 days, slow rise, weekend baskets 50% larger | trend and weekend pattern | trend right; weekend pattern never mentioned; 23 "outliers", and all 10 listed are Saturdays or Sundays | **fail** (major) |
| L1: food bank report with title rows, 24 sites, Total, then `Source: volunteer sign-in sheets` | 24 rows | 25 rows; the note became a site, and one missing value was added to each numeric column. Sums are right | **fail** (moderate) |
| Z3: 250 members, random join dates and visits | nothing | "visits up, 7.4 to 11.7", p = 0.009 | **fail** (chance result, minor) |
| Z8: 24 monthly bills, noise only | nothing | $126.23 flagged against $109.36, score 3.55; the value is about 2.7 standard deviations out | **fail** (minor) |
| P5: freezer readings with `-999` | not used as readings | 6 set to missing and logged in `cleaning`, which the report must list; gap found | pass by hand |
| Z1, Z4, Z7: 400, 1,500 and 1,000 noise rows | nothing | 1 or 2 values each. They are true extremes (3.4 to 4.0 standard deviations), at about the rate a 3.5 cutoff gives | pass by hand |

If Z1, Z4 and Z7 are held to the literal "nothing flagged" rule, the share is 44 of 51 and the category score is 26 instead of 28.

False alarms on 80 generated clean files each: a trend in 0, 1, 0, 0 and 0 files. At least one outlier in 17 (400 normal rows), 1 (member dates), 6 (24 months), 34 (1,000 normal rows) and 38 (1,500 log-normal rows). The average is under 1 per file.

### Following SKILL.md to the reply (`report.md` in `out\P1`, `out\P2`, `out\L1`)
- **P2:** right and useful. It leads with the two regions and says the total hides them.
- **P1:** misleading. The trend is right, but the reply lists 23 unusual orders and never says weekends are simply higher. Nothing in SKILL.md or `limits` prompts a check.
- **L1:** the figures are right, but "25 sites" is wrong.

## 2. Reruns, not in the share above

**Seven failed probes from `it2-loop1-eval.md`: all 7 fixed.** N6 sum 1,052,521.72. C2 uses hireDate, with no birth date in the findings. C6 reports store 4 down. T6 1,200 rows. A3 follows to 180 rows. P6 keeps `NA`. K7 has the weekday pattern and no heavy tail (it now also lists 3 mild values, scores 3.5 to 3.7).

| Old major | Status |
|---|---|
| M1 weekday pattern ignored | **Partly fixed, still open.** The original 91-day input is right. It fails from 121 days on, see D1 |
| M2 OData, Salesforce, Airtable paging | fixed, all three partial with the reason |
| M3 numeric labels as measures | fixed on all reproductions: store 3 down; invoice, zip, account and G/L numbers are labels |
| M4 birth date as time axis | fixed, and disclosed when it is the only date |
| M5 `NA` read as missing | fixed, NA region down |

**B1 to B12:** rerun on every input with the current script. All findings match the plan except one field: in B6 `calls.csv` the outlier `id` is `10057` (the sku), where the plan says null because the leftmost identifier is the sensitive phone column. Findings were checked, not twelve written replies.

## 3. Defects

### Major (1 open, confirmed)
**D1. Weekday patterns disappear once daily data covers more than 120 days.** The analysis period becomes the week, and `weekday_pattern()` only accepts day, month or quarter. Nothing discloses this.
- Input: `date,sales`, 365 days, about 1,400 on weekdays and 700 at weekends, one Wednesday (row 73) at 700.
- Right: weekday pattern, row 73 flagged. Got: no pattern, no outliers, `heavy_tail` 104 of 365, row 73 not named, no `limits` line about it. SKILL.md then says to report "a skewed distribution".
- The same file cut to 120 days is right; at 121 days it is wrong.
- With a rising trend added, `heavy_tail` lists 365 of 365 values.
- A year of daily sales is ordinary input, and "more than 120 days" is on the plan's must-handle list.

### Moderate (1, confirmed)
**D2. Notes under a table are counted as records.** `Site,Volunteers,Boxes`, 12 sites, then `Source: sign-in sheets`: right 12 rows, got 13, with one extra missing value per column and no disclosure. Three note lines give 15. If the first column is a date, the note is disclosed as an unread date but still counted. Rated moderate, like the repeated header rows last time, because sums and medians stay right.

### Minor (confirmed)
1. About 4 in 10 clean files of 1,000 or more rows list one or two values scoring 3.5 to 4. 6 of 80 clean 24-month files do too, above what the cutoff should give.
2. A trend with p just under 0.01 reads as a finding (Z3); SKILL.md has no wording for weak evidence.
3. B6 outlier `id` differs from the plan (above).
4. With a weekday pattern, one spread is used for all days, so noisier weekdays are over-flagged (K7).
5. `merge_lines` (line 3540) is never called.

## 4. Score

| Category | Score | Why |
|---|---|---|
| Correct on unseen inputs | 28/30 | 47 of 51 |
| Task success | 19/20 | One B6 field differs |
| Trigger precision | 20/20 | 8 of 8 in `trigger-results.md`; description line identical to that version |
| Clarity | 12/15 | Tester points fixed: gaps, Python version. Still open: (sum) and (mean) entries for one column, one row flagged in several columns, epoch times with a null zone, what DATASET means |
| Robustness | 8/10 | Clear errors, good disclosure; loses points for D2 and the silent 120-day switch |
| Economy | 4/5 | One dead function |
| **Total, uncapped** | **91/100** | previous 87 |
| **Total, capped** | **60/100** | 1 open major defect, previous 5 |

`validate_skill.py` passes and the script runs.

## 5. Verdict
**ITERATE.** The open major defect is the only hard fail.

## 6. Fix list
In `skills/etl/scripts/etl.py` unless stated.
1. **D1.** When the data is daily or finer, spans 28 or more days and the analysis period is the week, compute weekday medians from the daily values (after removing the weekly line or level), apply the same 0.5 variance test, and use them in `baseline()` and `line_baseline()`. Add the entry to `weekday_patterns`. Do this for one row per day (wk365) and several (P1). If it isn't computed, say so in `limits`. Check 120 against 121 days, 365 days with and without a trend, and P1.
2. **D1, safety.** When `heavy_tail` would cover more than about 20% of a column, don't report it as a tail; say in `limits` that the baseline does not fit.
3. **D2.** Drop trailing rows where only the first cell is filled and the rest of the table is not like that, especially after a total row or a blank line or when the text starts with Source, Note, `*` or Report generated. Log the count and text in `cleaning` and `limits`.
4. **Weak findings.** In SKILL.md section 4, say that a lone outlier scoring under about 4 in a large file, or a trend with p above 0.001, should be called weak and may be chance.
5. **Small cleanups.** Settle the B6 `id` rule in the plan or the code, delete `merge_lines`, and say in SKILL.md that (sum) and (mean) entries for one column, or one row flagged in several columns, are reported once.

## 7. What's good
Number and date parsing, JSON layouts, paging checks and label handling had no failures in 29 fresh probes. Disclosures are short and specific. Keep them as they are.
