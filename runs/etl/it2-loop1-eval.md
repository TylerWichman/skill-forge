# Evaluation: etl (iteration 2, loop 1)

50 fresh probes, answers fixed before running and before opening the build log, old grade or test report. Files, expected answers and outputs: `C:\Users\tyler\AppData\Local\Temp\claude\s\105590428143\scratchpad\grade-it2-1` (`gen.py`, `expected.json`, `r1.txt`, `r2.txt`, `r3.txt`; suspected defects in `sgen.py`, `s1.txt`; plan tests in `b.txt`; old probes in `old/`).

## 1. Probes: 43 of 50 pass

| Group | Pass | Probe | Right answer | Actual | Result |
|---|---|---|---|---|---|
| Numbers | 5/6 | N1 300 invoices, `$1,234.56`, `($45.00)`, `$ -` | sum 517,929.22 | same; `$ -` logged as unread | pass |
| | | N2 German bank export, cp1252, `;`, `1.234,56` | sum -27,969.64, dates day first | same | pass |
| | | N3 `1.2M`, `850K` subscribers | scaled | sum 16,836,100, disclosed | pass |
| | | N4 lab results, 16 of 120 are `<1.0` | not silently lost | column unread, disclosed | pass |
| | | N5 kg and lb mixed | disclosed | disclosed | pass |
| | | N6 1,200 SAP rows, credits as `123.45-`, G/L account codes | sum 1,052,521.72, or a clear warning | sum 1,122,542.12; 74 credits set to missing, only in `cleaning`; G/L Account called heavy-tailed | **fail** |
| Dates | 6/6 | D1 1,440 hourly rows with `-05:00` | UTC, no trend | same | pass |
| | | D2 `Mar 3, 2025` | up 200 to 398 | 198 to 400 | pass |
| | | D3 730 days dd/mm/yyyy | down 900 to 462 | 898 to 466 | pass |
| | | D4 `Q1 2019`, 24 quarters | up 40 to 74 | 38 to 74 | pass |
| | | D5 `2025-01-06 08:00 EST` | read, or disclosed | disclosed; converting once works | pass |
| | | D6 1,100 rows, `1/4/2025 9:03 AM` | read, no trend | same (the `Register` label was measured, see M3) | pass |
| Column names | 4/6 | C1 emails_sent, phone_calls, open_rate | all measured, row 31 = 52,000 | same | pass |
| | | C2 HR list with birthDate, hireDate, salary | hireDate is the time axis, no birth dates in findings | birthDate is the axis, period 1960 to 1998, E0077's birth date printed | **fail** |
| | | C3 Invoice Number beside Net Amount | no trend or outlier on it | none (but it was read as a measure) | pass |
| | | C4 1,500 house sales | bedrooms 33 at row 700 | found (zipcode was read as a measure) | pass |
| | | C5 blank and repeated headers | kept apart | same | pass |
| | | C6 10 stores numbered 1 to 10, 104 weeks, store 4 falls 60% | decline reported | not mentioned; "heavy tail" instead | **fail** |
| Table layouts | 5/6 | T1 title rows, GRAND TOTAL | 10 rows, sum 428,331 | same | pass |
| | | T2 no header | 90 rows | same | pass |
| | | T3 Markdown table | 10 rows, up and down trends | same | pass |
| | | T4 Jan to Dec across columns | reshaped, or not tested and said so | not tested, said so (see moderate 4) | pass |
| | | T5 xlsx, title row, two sheets | Sales read, Targets named | same | pass |
| | | T6 header line repeated 11 times | 1,200 records | 1,211 records, a region called `Region`, "10 duplicate rows ... may be real repeats" | **fail** |
| JSON layouts | 6/6 | J1 GeoJSON, 400 quakes | mag 25.0 found, complete | same | pass |
| | | J2 Open-Meteo hourly, 1,008 rows | read, no outliers | same | pass |
| | | J3 date-keyed stock prices | 100 rows, up 100 to 150 | same | pass |
| | | J4 JSONL, 1,500 log lines | 9,000 ms at row 901 | same | pass |
| | | J5 orders with nested line_items | 120 rows, lists visible | same; SKILL.md conversion works | pass |
| | | J6 GraphQL edges, hasNextPage | partial | same | pass |
| API completeness | 5/6 | A1 count/next, 3 pages | 250 rows, complete | same | pass |
| | | A2 offset/limit/total 500 | partial | same | pass |
| | | A3 `@odata.nextLink` | followed, or partial | 100 of 180 rows, "not incomplete" | **fail** |
| | | A4 HubSpot `paging.next.after` | partial | same | pass |
| | | A5 `has_more: true` | partial | same | pass |
| | | A6 page 1 of 4 | partial | same | pass |
| Planted | 5/6 | P1 1,200 rows, trend plus a 100x value | both | both | pass |
| | | P2 Basic down, Pro up | group trends | both | pass |
| | | P3 4,384 payments, one day loaded twice | 2025-03-05 | found (34 ordinary amounts also listed) | pass |
| | | P4 churn 6% to 3% | down | same | pass |
| | | P5 Support salary 140,000 | found within department | same | pass |
| | | P6 100,000 orders; regions NA, EU, APAC | 3 planted values, +50% price, no false claims | values and trend right; "region mostly missing: 33,421" is false | **fail** |
| Clean data | 7/8 | K1 1,500 orders; K2 200 scores; K3 36 seasonal months; K4 1,000 survey rows; K5 40 products; K6 2,016 hourly readings; K8 300-row API | nothing notable | nothing flagged | 7 pass |
| | | K7 91 days, quiet weekends | weekday pattern only | pattern found, but 26 of 91 days also called heavy-tailed | **fail** |

100,000 rows (P6): 9.6 s alone, 19.0 s in the first run.

### Following SKILL.md to the final reply
- **P2, P1:** right and useful. Groups lead, and `limits` is empty or one line.
- **D5:** right after the one conversion. The single `limits` entry says exactly what to fix.
- **J5:** right. Splitting the line items gives a usable second table.
- **T4:** poor. After the one allowed conversion to Product, Month, Units, `Month` is still not a time axis, so the reply says "trends were not tested" about a 90% rise. Honest, not useful.
- **C2:** wrong. The Data line would state a period of 1960 to 1998, and `findings.json` shows a birth date.
- **C6:** wrong. The reply would describe a skewed distribution and never mention store 4.
- **K7:** contradicts itself, a weekday pattern and a "skewed distribution" for the same thing.
- **`limits`:** 0 to 4 lines on nearly every file, so nothing important gets buried. The problem is what is absent: unread values in an accepted column, `NA` read as missing, and numeric labels treated as measures never appear. Noise is small: `$1,105 was read as 1105, not 1.105` on plain US prices, and the "no column was recognised as a date" line on files with no date.

## 2. Defects

### Major (5 open, all confirmed)
**M1. Weekday patterns are ignored unless there is also a trend.** `baseline()` and `line_baseline()` use the weekday medians only when `fit["trend"]` is true.
- Input: 91 days, about 1,400 on weekdays and 700 at weekends, Wednesday 2025-08-13 = 690, Sunday 2025-08-17 = 1,410.
- Right: both days flagged. Got: `outliers` empty, `heavy_tail` "26 of 91", neither day named.

**M2. Three common paging styles are reported as complete.**
- `{"value":[...100],"@odata.count":5400,"@odata.nextLink":"..."}`, `{"totalSize":5400,"done":false,"nextRecordsUrl":"...","records":[...200]}` (Salesforce) and `{"records":[...100],"offset":"itrX/recY"}` (Airtable).
- Right: partial. Got: `possibly_incomplete` false, no `limits` entry.

**M3. Numeric labels are treated as measures and never as groups.**
- `store` 1 to 5 for 52 weeks, store 3 falls from 20,000 to 4,700. Right: store 3 down, others up. Got: no trends, 11 separate "outliers". The same file with `Store 3` gives the right answer.
- `Account Number` among 4001xxxx values: 90010001 is listed as an outlier. `zipcode` 10001 among 606xx: outlier. `Invoice Number` 1001 to 1300: "trend up". `G/L Account`: heavy tail. Right in each case: a label, not tested.
- SKILL.md has a remedy for a number read as text, but none for a label read as a number.

**M4. A birth date can become the time axis.** `resolve_axis()` does not skip sensitive columns.
- `birthDate, ..., hireDate, salary`: period 1960 to 1998, and an outlier's `time` field shows that person's birth date. With `dob` as the only date, cholesterol is reported as "down, 238 to 177" from 1940 to 2013.
- Right: use hireDate, or say there is no usable time column. If the hire date comes first in the file, the result is right.

**M5. `NA` as a category value is read as missing.**
- Regions NA, EMEA, APAC over 24 months, NA falling from 9,000 to 2,100. Right: NA down, others flat. Got: overall revenue down 36%, no mention that one region causes it, region 24 of 72 missing. On P6 it also states "mostly missing", which is false. The token appears only in `cleaning`.

### Moderate (all confirmed)
1. **Trailing minus.** `1234.56-` in under 10% of rows becomes missing. 600 rows with 43 credits: the sum leaves out every credit. Logged in `cleaning` with examples, not in `limits`. The same path hides any unread values up to 10% of a column.
2. **Python 3.11 and older cannot start the script.** Line 2971 nests double quotes inside an f-string, so it stops with a raw `SyntaxError`. `python` on this machine is 3.11.9. SKILL.md does not state a version.
3. **Repeated header lines are counted as records** (T6).
4. **`Jan` to `Dec` columns** are not recognised as periods, and the reshaped table SKILL.md asks for is not tested either, because `month_name_axis()` needs each month to appear once.
5. **Ordinary skewed amounts are over-flagged.** 57 of 60 clean files of 365 gamma-distributed amounts had an outlier (average 2.65). For normal data it was 10 of 60. P3 listed 34.
6. **One seasonal year reads as a change.** 52 weekly temperatures starting March to June give -45% to -58%, and starting September to December give +83% to +133%, though they end where they began. `autocorrelated` is true, and SKILL.md then says to call it a drift.

### Minor
1. Yes/no columns fill `rare_values` and `period_outliers` (`Holiday_Flag`: 4 periods). Confirmed.
2. The `$1,105` assumption note on plain US prices. Confirmed.
3. Weekday patterns have no minimum size (`Register`: plus or minus 0.1). Confirmed.
4. SKILL.md does not mention `time.gaps` or `excluded_periods`, or how to report a (sum) and a (mean) entry for one column (tester, Confusions 4 and 7).
5. Disclosed leftovers from the build log: `Q1-12` and `Jan 1 10:30` are not read as dates but are disclosed; a keyed object with two entries loads as one row. Taken from the build log, not rerun.

### Old major defects (`v87-blind-regrade.md`), not counted above
All 61 old probes rerun: 57 pass their original check. The other 4 checks look at old fields or were set wrong; read by hand, all 4 results are right (`n_indian`, `p_count_spike`, `p_opposite`, `missing5pct`).

| Old major | Now |
|---|---|
| 1 number formats turned into text, 2 European thousands, 3 `Jan-22` in year 0001, 4 date formats | fixed |
| 5 incomplete APIs | original four cases fixed; the class is still open, see M2 |
| 6 outliers in trending data, 7 period spikes, 9 gaps, 10 cut outlier list | fixed |
| 8 opposite group trends | fixed for text groups; open for numeric groups, see M3 |
| 11 no header, 12 xlsx title row, 13 `Totals` row | fixed |
| 14 `sku_count` skipped, 15 long account numbers corrupted | fixed |

## 3. Score

| Category | Score | Why |
|---|---|---|
| Correct on unseen inputs | 26/30 | 43 of 50 |
| Task success | 20/20 | B1 to B12 pass in the tester's report. I ran the script on all of their inputs as well, before that report was finished, and the findings agree |
| Trigger precision | 20/20 | 8 of 8 on Haiku; the earlier repeats agree |
| Clarity | 11/15 | No remedy for a label read as a number; heavy tail and weekday pattern conflict; no Python version; 10 mostly small confusions from the tester |
| Robustness | 6/10 | Clear errors for bad sources, but M5, trailing minus and the 3.11 crash |
| Economy | 4/5 | Unused `merge_lines`, `alt` in `try_number`, `removed_total_rows`; `one_unit` has two identical branches |
| **Total, uncapped** | **87/100** | |
| **Total, capped** | **60/100** | 5 open major defects |

The uncapped figure is high because 40 of its points come from the plan's own tests and the triggers, which all pass. `validate_skill.py` passes.

## 4. Verdict
**ITERATE.** Open major defects are a hard fail. This is loop 1 of 3.

## 5. Fix list
In `skills/etl/scripts/etl.py` unless stated.

1. **M3, numeric labels.** Add a `label` decision for whole-number columns:
   - By name: last word `number`, `no`, `num`, `#`, `account`, `acct`, `invoice`, `zipcode`, `postcode`, `store`, `register`, `branch`, `terminal`, unless the name also has a counting word (`number_of_...`, `store_count`). Split `zipcode` and `postcode` like `zip` and `postal`.
   - By shape: 2 to 20 distinct whole numbers, each on 8 or more rows, that repeat across periods. Keep such a column as a measure, but also offer it as a group in `group_pass()` and `category_split*()`.
   - Leave labels out of `numcols`, and add one `limits` line naming them.
   - SKILL.md section 3: add "if a label such as a store or account number has role `number`, ignore its trends and outliers, or rewrite it as text (`Store 3`) and rerun".
2. **M1, weekday baseline.** In `baseline()` use the weekday medians whenever `fit["weekday"]` exists, with the line's slope set to 0 when there is no reported trend. Do the same where `(mean)` series are used. Test with the 91-day input above: exactly two outliers, no `heavy_tail`.
3. **M2, paging.** In `norm_key()` or `scan_meta()` strip `@odata.` and treat `nextlink`, `nextrecordsurl` and `nextpageurl` as next links. Add `totalsize` and `odata.count` to the totals. Treat `done: false` beside `totalSize` or `nextRecordsUrl` as more data. Treat a non-numeric string `offset` beside the records as a cursor.
4. **M4, birth dates.** In `resolve_axis()` drop columns in `self.sens` from `datecols`. If only sensitive dates remain, set no axis and add a `limits` line saying so without values. Never write a sensitive date to `time` or an outlier.
5. **M5, `NA`.** In `trim_and_missing()` keep `NA` as text when the column's other values are mostly short capital codes or region names (EU, EMEA, APAC, US, ...), or when it is over 5% of a column whose other values are all labels. Add a `limits` line either way.
6. **Unread values (moderate 1, 3).** Read a trailing minus as negative in `split_number()`. Drop rows whose cells equal the header, and log the count. In `unparsed()`, always add a `limits` line with the count, share and samples.
7. **Python version (moderate 2).** Rewrite line 2971 without nested double quotes, check the file compiles on 3.9 or later, and state the minimum version in SKILL.md section 2.
8. **Months (moderate 4).** Count three or more month names in the header as periods in `periods_in_first_row()`. Let `month_name_axis()` accept repeated months when each group holds each month at most once.
9. **Skewed amounts (moderate 5).** Use the log scale when values are positive and the right tail is clearly longer, for example `(p90 - med) > 1.3 * (med - p10)`, including for residuals around a trend. Target: under 20 of 60 clean gamma files flagged, with B1 to B12 unchanged.
10. **Seasonal drift (moderate 6).** When `autocorrelated` is true, compare the mean of the first and last eighth of the series. If they differ by under 10%, do not report a trend. Add `limits` text saying the series is seasonal or curved.

## 6. What's good
Every old major reproduction is fixed, numbers and date formats are solid, clean data stays quiet, and disclosures are short and specific. Keep the decimal-mark logic, the within-group outliers, the paging reasons and the row numbering as they are.
