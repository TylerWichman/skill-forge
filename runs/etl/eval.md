# Evaluation: etl (standalone re-evaluation, loop.txt 0)

Probes: `C:\Users\tyler\AppData\Local\Temp\claude\s\105590428143\scratchpad\grade-new\probes.py` (answers fixed in each check before running; results in `results.txt` there). 56 fresh inputs, none duplicating `edge-cases.json`, run 4 at a time. The plan's Broad input is `yes`, so at least 30 were needed.

## 1. Probes: 52 of 56 pass

Two expectations of mine were wrong and were corrected before the final run. N01: `.4E` formatting rounds 1500.25 to 1500.2, so the right sum is 15134.95, which the script gave. K04: my first value, 14, was exactly the mean of the rows above, so it was a coincidence, not a lookalike. With 17 the row is kept and the reason is given.

One earlier batch hit the 600 s timeout while the machine was idle overnight. Each case then ran in 2 to 3 s, and two full reruns finished in about 20 s. I couldn't reproduce it, so it isn't counted as a defect.

| id | input | right answer | actual | result |
|---|---|---|---|---|
| F01 | Markdown table with alignment row | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)] | pass |
| F02 | pipe-delimited, no outer pipes | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)] | pass |
| F03 | pandas print output (unnamed index column) | 40 rows, day, trend up, outlier 2024-01-26 | exit 3; check error KeyError: 'trends'; out: ERROR extract: 40 of 40 rows have a different number of columns than the header (first lines... | **FAIL** |
| F04 | UTF-16 LE BOM tab-delimited (Excel Unicode text) | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)] | pass |
| F05 | JSONL hourly, UTC, one latency spike | 72 rows, zone UTC, outlier 900 | rows 72, zone UTC, outliers [('2024-03-02 16:00', 900.0)] | pass |
| F06 | JSON column lists | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)] | pass |
| F07 | JSON object keyed by date | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)] | pass |
| F08 | JSON list of lists, header first | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)] | pass |
| F09 | JSON meta.total plus results | std + reported_total 40, complete | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)], reported_total 40, partial False | pass |
| F10 | GeoJSON FeatureCollection with epoch-ms time | 30 rows, time 2024-05-01 00:00, outlier mag 7.9 | rows 30, mag cols ['properties.mag'], time properties.time 2024-05-01 00:00, outliers [('properties.mag', 7.9)] | pass |
| N01 | Excel scientific notation 1.2345E+03 | sum 15134.95 (of the 4-digit E values) | role number, sum 15134.95, limits ['no column was recognised as a date, so trends were not tested'] | pass |
| N02 | French 1 234,56 with semicolons | sum 15135 | role number, sum 15135.0, limits ['no column was recognised as a date, so trends were not tested'] | pass |
| N03 | Swiss 1'234.50 | sum 15135 | role number, sum 15135.0, limits ['no column was recognised as a date, so trends were not tested'] | pass |
| N04 | K/M suffixes mixed | sum 12,050,000 | role number, sum 12050000.0, limits ['`amount`: scale letters (k, m) were multiplied out (K=1000, M=million, B=billion)', 'no column was ... | pass |
| N05 | percent column 12.5% | median 12.5 or 0.125 | role number, median 12.5, unit % | pass |
| N06 | Excel errors #DIV/0! #N/A #VALUE! as missing | 3 missing, median 115 | role number, missing 3, median 115.0 | pass |
| N07 | quoted numbers with padding and grouping | sum 15135 | role number, sum 15135.0, limits ['no column was recognised as a date, so trends were not tested'] | pass |
| N08 | Unicode minus sign from web tables | sum 18.5 | role number, sum 18.5, limits ['no column was recognised as a date, so trends were not tested'] | pass |
| N09 | mixed $ and EUR in one column must be disclosed | mixed currency disclosed | limits ['`amount`: values use more than one currency, so the column was not read as numbers', 'no column was recognised as a date, so tre... | pass |
| N10 | thousands with trailing CR (credit) like 1,200.00 CR | CR read as negative, or disclosed | role number, sum 15135.0 (neg-read 9634.5, plain 15135.0), limits ['`amount`: 8 values have no unit and were read in the same unit (CR)',... | pass |
| D01 | ISO weeks 2024-W01 | week, 30 rows, up | time when 2024-01-01..2024-07-22 week zone None, rows 30, trends ['value:up'] | pass |
| D02 | compact dates 20240101 | day 2024-01-01..01-30, up | time when 2024-01-01..2024-01-30 day zone None, rows 30, trends ['value:up'] | pass |
| D03 | epoch milliseconds column 'timestamp' | day from 2024-01-01, up | time timestamp 2024-01-01..2024-01-30 day zone None, rows 30, trends ['value:up'] | pass |
| D04 | separate Year and Month (name) columns | month 2022-01..2023-12, up | time Year + Month 2022-01-01..2023-12-01 month, trends ['revenue'], limits ['`Year` is a calendar part, not a measure, so it was not test... | pass |
| D05 | US AM/PM datetimes 1/5/2024 3:15 PM | 2024-01-01 09:00 start, zone unspecified, up | time when 2024-01-01 09:00..2024-01-09 20:00 day zone unspecified, rows 30, trends ['value (mean):up'] | pass |
| D06 | ISO with +02:00 offsets converted to UTC | start 2024-01-01 08:00 UTC, up | time when 2024-01-01 08:00..2024-01-15 20:00 day zone UTC, rows 30, trends ['value (sum):up', 'value (mean):up'] | pass |
| D07 | full month names 'January 2024' | month 2022-01..2023-12, up | time when 2022-01-01..2023-12-01 month zone None, rows 24, trends ['value:up'] | pass |
| D08 | fiscal years FY2015..FY2024 | year, 10 periods, up | time None None..None None zone None, rows 10, trends [] | **FAIL** |
| D09 | slashed ISO 2024/01/05 | day 2024-01-01..01-30, up | time when 2024-01-01..2024-01-30 day zone None, rows 30, trends ['value:up'] | pass |
| D10 | RFC 2822 'Thu, 01 Feb 2024 10:00:00 GMT' | start 2024-02-01 10:00 UTC, up | time when 2024-02-01 10:00..2024-03-01 10:00 day zone UTC, rows 30, trends ['value:up'] | pass |
| L01 | 'Average' row at the bottom | 10 rows, revenue sum 1450 | rows 10, revenue sum 1450.0, cleaning ['removed_total_row'] | pass |
| L02 | two exports concatenated: header repeated mid-file | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)] | pass |
| L03 | blank column name | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)] | pass |
| L04 | duplicate column names value,value | 3 unique names, 40 rows | names ['date', 'value', 'value_2'], rows 40 | pass |
| L05 | trailing empty columns from Excel (,,,) | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)] | pass |
| L06 | UTF-8 BOM before header | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['sales:up'], outliers [('sales', '2024-01-26', 589.2)] | pass |
| L07 | 15 stores x 12 months, one store-month spike | 180 rows, top outlier row 91, 2024-07-01 | rows 180, outliers [(91, '2024-07-01', 4240.5, 'store')] | pass |
| B01 | constant column over 40 days | no trends or outliers | trends 0, outliers 0 | pass |
| B02 | 12 planted spikes in 300 daily rows | outliers_total 12 | outliers_total {'load': 12}, listed 10 | pass |
| B03 | 10-day missing stretch | 10 missing days from 2024-01-31 | missing 10, gaps [{'from': '2024-01-31', 'to': '2024-02-09', 'count': 10}] | pass |
| B04 | tiny values 0.0012 with a 10x spike | outlier 2024-01-26 | outliers [('2024-01-26', 0.012, 9.975062)] | pass |
| B05 | JSON with two records | 2 rows, no tests | rows 2, trends [], outliers [], limits ['only 2 rows, so only descriptive statistics are given; no trend or outlier tests were run'] | pass |
| K01 | employee_id and zip are identifiers, not measures | ids not measures, outlier in salary only | employee_id identifier, zip identifier, outlier cols {'salary'} | pass |
| K02 | integer year column with a value | year axis, up | time year 2010-01-01..2024-01-01 year zone None, rows 15, trends ['members:up'] | pass |
| K03 | a 'Total' column per row does not remove rows | 10 rows kept | rows 10, cleaning [] | pass |
| K04 | last row product named "Average Joe's" is data | 10 rows, sum 143 | rows 10, sum 143.0 | pass |
| K05 | phone column is sensitive, not a number | phone sensitive, not number | phone identifier, sensitive ['phone'] | pass |
| M01 | Parquet bytes | exit 3 naming Parquet | exit 3: ERROR extract: the file looks like a binary format (such as Parquet, SQLite or zip), which is not supported. Convert it to CSV an... | pass |
| M02 | old .xls | exit 3 suggesting .xlsx | exit 3: ERROR extract: old-style .xls workbooks are not supported. Save the sheet as .xlsx or CSV and rerun. | pass |
| M03 | wrapped empty list {data: []} | exit 4 | exit 4: ERROR extract: the source returned no records ('data' is an empty list). Check the query or date range, or supply a different sou... | pass |
| M04 | header and blank comma rows only | exit 4 | exit 0: Trends: 0; outliers: 0; period outliers: 0; heavy-tail columns: 0; limits: 4 | **FAIL** |
| M05 | JSON with a trailing comma | exit 3 clear | exit 3: ERROR extract: the source is labelled JSON but is not valid JSON (line 1, column 37: Expecting value). Fix the JSON, or convert t... | pass |
| M06 | HTML saved as .csv | exit 3 HTML | exit 3: ERROR extract: received HTML (a web page), not data. Supply a CSV or JSON file, a direct data URL, or paste the rows. | pass |
| M07 | unbalanced quote in one row | 40 rows, or a clear error/disclosure | rows 11, limits [] | **FAIL** |
| X01 | xlsx with real Excel dates and currency format | 40 rows, day, trend up, outlier 2024-01-26 | rows 40, period day, trends ['Revenue:up'], outliers [('Revenue', '2024-01-26', 589.2)] | pass |
| X02 | xlsx: cover sheet first, data on sheet 2 | Data sheet loaded, or named in limits | sheet About, rows 2, limits ['only the sheet `About` was read; 1 other sheet(s) hold data and were not included: `Data`', 'only 2 rows, s... | pass |

## 2. Defects

### Major
None open. The previous major, G1 (totals at the top and subtotals in other columns), is covered by L4 to L10, which pass.

### Moderate (all confirmed and saved as edge cases)
1. **EV4. A stray quote silently drops rows** (malformed input). Input: a `note` cell that opens with `"ok` and is never closed. Result: 11 rows instead of 40, sales sum 4030 instead of 5560, and `limits` is empty. The same stray quote followed by a comma gives a clear exit 3 (variant q4). It is silent, but only on malformed input, so it is moderate rather than major.
2. **EV2. `FY2015`..`FY2024` values are not read as years** under the headers `Fiscal Year`, `FY`, `year`, `period` or `when`. The plan lists fiscal years as supported. Result: the column has role `text`, there are no trends, and the only disclosure is the generic "no column was recognised as a date". SKILL.md section 3 ("if a number or date column is `text` ... fix it and rerun") gives Claude a way to recover.
3. **EV3. Header plus rows of only commas** (`,,`) exits 0 and reports 2 rows, "1 duplicate row(s) were kept" and "the source may be text". The right answer is exit 4, no records.
4. **EV1. pandas print output with an unnamed index column** stops with exit 3: "40 of 40 rows have a different number of columns than the header". The error is clear, and SKILL.md's convert-once rule recovers. But the plan supports space-aligned tables, and this is the most common one users paste.

### Minor
1. K04: a last row whose label starts with `Average` is removed when its value happens to equal the mean of the rows above. The removal is logged in `cleaning` (`removed_total_row`, row 10).
2. Duplication: `etl.py` lines 1990 and 2021 repeat the same `("year", "yr", "fiscal year", "fy")` test and the same `(?:FY ?)?(?:19|20)\d{2}` regex.

### Confusions (tester's 11, 1 counted)
- Counted: #2. The plan's CLI spec omits `--as-is`, which SKILL.md and the script both have.
- Not real:
  - #3: `ast.parse(..., feature_version=(3,9))` on `etl.py` succeeds, so the 3.9 claim holds.
  - #1, #7 to #10: test-harness setup, not the skill.
  - #4 to #6: SKILL.md settles them. "do not drop any that affect a reported column", "mention both only if they disagree", and `hour_patterns` is documented in section 4.
  - #11: the tester says both rules are satisfied.

## 3. Grade

**B: Solid**, 90/100. Verdict **SHIP**. Value 24/30 (strong).

| Quality part | points | evidence |
|---|---|---|
| Saved edge suite | 32.3/35 | 48/52 |
| Behavior tests | 15.0/15 | 12/12 |
| Trigger tests | 15.0/15 | 8/8 |
| Fresh probes | 13.9/15 | 52/56 |
| Clarity | 8.0/10 | 1 confusions |
| Error handling | 3.0/5 |  |
| Economy | 3.0/5 |  |

| Gate | result |
|---|---|
| G1 validates and scripts run | pass |
| G2 all trigger tests pass | pass |
| G3 no open major defect | pass |
| G4 edge suite passes and is complete | FAIL |
| G5 all behavior tests pass | pass |

Edge suite: 52 cases (need 40); missing categories: none.

| Value | score | evidence |
|---|---|---|
| Usefulness | 4/5 | Making sense of an export is a regular task. The script prevents expensive mistakes: probe L01 removed an 'Average' row (revenue sum 1450, not 1595), N09 refused to add $ and EUR values ('values use more than one currency, so the column was not read as numbers'). It saves minutes to an hour per file, not hours every day, so 4. |
| Lift over plain Claude | 5/5 | Exact computation and checks that unprompted Claude can't do reliably: B02 counted all 12 planted spikes in 300 rows (outliers_total {'load': 12}), N02/N03 read French '1 234,56' and Swiss 1'234.50 to the exact sum 15135.0, F10 read epoch-ms GeoJSON times as 2024-05-01 00:00 UTC. |
| Creativity | 3/5 | A fresh angle on a known task: one call gives a fixed snapshot with disclosures ('cleaning', 'limits', 'possibly_incomplete'). Trend, outlier and quality reports are a familiar framing, so 3. |
| Ingenuity | 4/5 | Non-obvious methods remove whole classes of failure: total rows are confirmed against column sums (K04 'Average Joe's,17' kept with the note 'its numbers do not match the sums or means of the rows above'), the decimal mark is inferred per column, and layouts are brought to a standard form. These are still heuristics, with gaps: EV2 'FY2015' values are not read, EV4 a stray quote loses 29 rows silently. So not 5. |
| Breadth | 4/5 | 52 of 56 fresh probes passed across Markdown, pipe, UTF-16, JSONL, column-list, keyed and GeoJSON JSON, xlsx, ISO weeks, compact, epoch, AM/PM, RFC 2822 and offset dates. It misses some common variants: a pandas printout with an index column (EV1, exit 3) and FY-prefixed years (EV2). |
| Ease of use | 4/5 | Fires on vague requests (trigger-results.md 8/8, V1 'anything i should worry about?' passes) and output is ready to use. It needs pandas and numpy, and openpyxl for .xlsx ('Do not install without a yes', SKILL.md section 1), so 4. |

## 4. Fix list
The verdict is SHIP, so these fixes aren't required. They are what stands between B and A: G4 needs the whole edge suite to pass. All four are in `skills/etl/scripts/etl.py`.

1. **EV4.**
   - After CSV parsing, check each text cell for embedded newlines. If they hold delimiters and number-like lines, or the parsed row count is much lower than the physical line count, raise `EtlError("extract", "an unclosed quote on source line N swallowed the rest of the file", ...)` with exit 3.
   - The message must contain the word "quote".
2. **EV2.**
   - Treat a column whose values all fully match `FY ?(19|20)\d{2}` (or `FY\d{2}`) as a year date column, whatever its name.
   - Reuse the existing fiscal disclosure ("placed on the calendar year").
   - Fold the duplicated test at lines 1990 and 2021 into one helper. That also fixes minor 2.
3. **EV3.** Before building the table, drop rows whose cells are all empty after stripping. If no rows remain, exit 4 with "the source holds a header but no records".
4. **EV1.** In the whitespace-table reader, when every data row has exactly one more field than the header and that first field is the integers 0..n-1 or 1..n, treat it as an unnamed index. Either drop it or name it `index` with role `identifier`.

## 5. What's good
Number parsing (French, Swiss, scientific, K/M, Unicode minus, Excel errors), JSON layouts including GeoJSON, and date forms (ISO week, compact, epoch, RFC 2822, offsets) were all exact. Total and average rows are confirmed by sums before removal. Keep those rules as they are.
