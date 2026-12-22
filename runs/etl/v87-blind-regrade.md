# Evaluation: etl (blind)

## 1. Probes
61 inputs, 19 pass, 42 fail. Scripts: `work/probe.py` (52) and `work/probe2.py` (9). Right answers were set before the run. The harness printed 13+6 passes; `d_mon_yy` is corrected to a fail (its check ignored the parsed dates) and `title_csv` to a pass (exit 3 is the behavior SKILL.md documents). "Text" means the column lost its number/date role with no note in `cleaning`, `quality` or `limits`.

| Input | Right answer | Actual | Result |
|---|---|---|---|
| Dates M/D/YYYY; DD.MM.YYYY; "January 01 2024"; "January 2022" | up trend | up trend | 4 pass |
| `1/15/2024 3:45 PM` | up trend | text, "no time column" | fail |
| `2024/01/15 10:00` | up trend | text, "no time column" | fail |
| `20240115` | up trend | number, "no time column", 9 dates called heavy-tail | fail |
| `Jan-22` ... `Dec-23` (Excel mmm-yy) | 24 months, +100% | dates 0001-01-22 to 0001-12-23, trend +39% | fail |
| `2018-Q1`; `2024-W05` | up trend | text, "no time column" | 2 fail |
| `fiscal_year` 2000-2019 | up trend | number, "no time column" | fail |
| `year` + `month` columns, 24 rows | monthly up trend | 2 yearly periods, "not tested" | fail |
| `week` 1-30 | up trend | identifier, "no time column" | fail |
| `ts` epoch seconds | up trend | number, "no time column" | fail |
| Ambiguous dd/mm | assumption noted | noted | pass |
| `"$1,500.00"`; `1.500,00` | row 20 outlier | found | 2 pass |
| `1500,00`; `1 500`; `1500 kg`; `USD 1500`; `$1.5K`; `1,01,500` | number, row 20 outlier | text, nothing reported | 6 fail |
| `1.500` whole EU thousands, `;` file | max 15000 | max 15.0, no note | fail |
| `0,999` ... `1,206` in `;` file | about 1.0-1.2 | 999-1206, no note | fail |
| 15% `#N/A` or `unknown` in a number column | 34 numbers, row 20 outlier | whole column text, silent | 2 fail |
| One `#N/A` in 40 | noted, trend kept | as expected | pass |
| Mixed $ and EUR | noted | noted | pass |
| `sku_count` with 500 among 50s | outlier | identifier, silent | fail |
| `births` with 500 among 50s | outlier | "treated as sensitive, not analyzed" | fail |
| 16-digit `account_number` | intact in clean.csv | `4.00012341234123e+15` | fail |
| 365 daily rows 100 to 400, one day at 130 (expected 371) | trend and row 330 | trend only | fail |
| Same over 90 days; flat year with one drop | flagged | flagged | 2 pass |
| 10 orders a day, 100 on Feb 10 | Feb 10 flagged | nothing | fail |
| 10 missing days in daily data | gap reported | nothing | fail |
| Store A 100 to 200, store B 200 to 100 | two opposite trends | nothing | fail |
| 60 days of noise | no trend | none | pass |
| 18 planted outliers in 3 columns | 18, or cap stated | 10 (all column a), no note | fail |
| Dog weighing 4 among 30 kg dogs | flagged | flagged | pass |
| CSV without header, mixed types | 40 rows or warning | 39 rows, first row became names, silent | fail |
| Last row `Totals` | removed, sum 2040 | kept, sum 4080, flagged as an outlier | fail |
| `date sales` separated by one space | 2 columns, up | 1 text column | fail |
| 40 real sales with `store_id` | 40 rows, sum 200 | 20 rows, sum 100, removal logged | fail |
| UTF-16 tab file; plain xlsx; ragged last row; title rows in CSV | handled, or exit 3 | as expected | 4 pass |
| xlsx with a title row | column `sales` | columns "Quarterly Sales Report", "col2"; real header counted as data | fail |
| API: list of objects; Open-Meteo columns | up trend | as expected | 2 pass |
| API: `{"rates":{"2024-01-01":{...}}}` | 40 rows | 1 row | fail |
| API: `[{"page":1,"pages":3},[...]]` (World Bank) | 40 rows, incomplete | 2 text rows | fail |
| API: Census `[["NAME","POP"],["S1","1007"],...]` | named columns, 40 rows | col1..col3, 41 rows | fail |
| API: `{"prices":[[ts,v],...]}`; `{"columns":[],"data":[[]]}` | 40 rows | 1 row | 2 fail |
| API: `pageInfo.hasNextPage:true`; `meta.total:400`; `total_pages:10`; `hasMore:true` | flagged incomplete | `possibly_incomplete: false` | 4 fail |

## 2. Defects
All confirmed by running.

Major
1. A mostly numeric column with unsupported formatting (`1500,00`, `1 500`, `1500 kg`, `USD 1500`, `$1.5K`, `1,01,500`) or over 10% unlisted placeholders (`#N/A`, `unknown`) becomes text silently, so its outliers vanish.
2. European numbers misread by 1000x with no ambiguity note (`1.500` to 1.5; `0,999` to 999).
3. `Jan-22` becomes year 0001, day 22; period, periods and trend size are wrong.
4. Common date columns are not recognised (AM/PM, `YYYY/MM/DD HH:MM`, `YYYYMMDD`, quarters, ISO weeks, `fiscal_year`, epoch in `ts`), and the output falsely says "no time column".
5. Incomplete API data reported as complete (`hasNextPage`, `hasMore`, nested `total`, `total_pages`).
6. Outliers in trending data are missed once there is more than one row per period, which includes any daily series over 120 days.
7. Spikes in per-period row counts or totals are never tested.
8. Opposite trends within groups cancel out, and SKILL.md only checks groups when a trend was already found.
9. Missing stretches in a time series are not reported.
10. The outlier list is cut at 10 with no note.
11. A headerless CSV loses its first row to the column names.
12. An xlsx title row becomes the header and the real header becomes data.
13. A final row labelled `Totals` is kept, doubling the sum.
14. `sku_count` (any name containing sku, zip, postal or phone) is treated as an identifier and skipped silently.
15. Identifiers of 16 digits are corrupted in clean.csv.

Moderate
16. Date-keyed, pair-list, `columns`/`data` and World Bank JSON collapse to 1-2 rows with exit 0. The limits line shows the row count, but the conversion fallback only applies to exit 3 or 4.
17. Census-style arrays lose their column names (the unparsed header cell is logged).
18. Any `*_id` column is taken as a row key, so legitimate repeat rows are deleted (logged).
19. `year` + `month` columns are not combined; trends are "not tested".
20. `week` 1-30 in the first column is treated as an identifier.
21. `births`, and by the same pattern `birth_rate`, is withheld as personal data (stated in limits).
22. Single-space-separated text loads as one column.

Minor
23. SKILL.md section 3 asks whether each role makes sense but gives no remedy for a wrong text or identifier role.

## 3. Score
| Category | Score |
|---|---|
| Correct on unseen inputs | 7/30 |
| Task success | 20/20 (given) |
| Trigger precision | 20/20 (given) |
| Clarity | 10/15 |
| Robustness | 4/10 |
| Economy | 5/5 |
| Raw total | 66 |
| **Total, capped for open major defects** | **60/100** |

## 4. Verdict
**ITERATE**. Below the bar of 80, and open major defects are a hard fail.

## 5. Fix list
All in `scripts/etl.py` unless stated.
1. `parse_numbers`: accept plain decimal commas, space/NBSP/apostrophe grouping, Indian grouping, ISO currency codes, K/M/B suffixes and one consistent trailing unit (report the unit). Add `#n/a`, `n.a.`, `unknown`, `?`, `tbd` to `MISSING`.
2. `clean`: when 50-90% of a column parses as number or date, or most values contain digits but none parse, add a `limits` line naming the column, the share parsed and sample failures.
3. `parse_numbers`: decide the decimal mark using the `;` delimiter, other columns and leading `0,`; when values fit both readings, log `number_format_assumed` and add an option to override it.
4. `parse_dates`: match `Mon-YY` explicitly before `pd.Timestamp`, and reject years outside 1900-2100.
5. `parse_dates`: add AM/PM, `YYYY/MM/DD HH:MM`, `YYYYMMDD`, `YYYY-Qn`, `Qn YYYY`, `YYYY-Wnn`; accept `*_year` names and epoch values in `ts`/`t`. Say "no column was recognised as a date" and name candidates instead of "no time column".
6. `more_data_signal` and `extract`: search for `hasMore`, `has_more`, `hasNextPage`, `total*` and `total_pages`/`pages` against `page` at any depth up to 3, in either naming style.
7. `analyze`: when periods hold several rows, detrend each row by the fitted per-period mean before scoring.
8. `analyze`: run the outlier test on the per-period row count and sums, and report the period.
9. `analyze`: run the trend test per level for category columns with 2-20 levels, with a stricter p-value, and report the group. In SKILL.md section 3, drop the "a trend is reported" condition.
10. `analyze`: add a `quality` entry for missing periods between first and last.
11. `analyze`: when more than 10 outliers exist, add per-column totals to `limits`; keep at least the top 3 per column.
12. `table_frame`: if the first row parses as the same types as the rows below, name columns col1... and log it.
13. `read_excel`: skip leading rows that fill far fewer cells than the rows below, and log them.
14. `clean`: match total labels `total(s)`, `grand total(s)`, `sum`, `subtotal`, with an optional colon.
15. `is_name_id`: match `ID_ANY` only when no counting word is present in the name.
16. `clean`: treat whole-number columns of 15 or more digits as identifiers and keep the original text.
17. `json_rows`: support date- or key-indexed objects, lists of pairs, `columns`+`data`, and `[meta, [records]]`; use the first row as header when all cells are strings but later rows are numeric text.
18. `clean`: remove duplicates only when an ID column is otherwise unique; else report them as kept.
19. `clean`: combine `year` + `month` columns into a date, and treat first-column `week`/`month`/`day` sequences as an ordered axis.
20. `SENS_RE`: match `birth` only as `birth_?(date|day)` or `date_of_birth`.
21. SKILL.md section 2: also apply the one-time conversion when exit is 0 but rows or columns collapsed; section 3: say what to do when a role is wrong.

## 6. What's good
Loud, clear errors; careful secret handling; sound trend test with no false trend on noise; group-aware outliers. Keep these.
