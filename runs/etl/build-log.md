# Build log: etl

## Loop 1
- Created `skills/etl/SKILL.md` (76 lines, title `# ETL`) and `skills/etl/scripts/etl.py` per the plan manifest. No fix list existed (first loop).
- `validate_skill.py skills/etl`: OK.
- Behavior inputs run in a temp dir outside the project (no packages installed; servers started on 8765 and 8766 were stopped by pid, ports verified closed afterward):
  - B1: rows_raw 61, rows_clean 60, duplicate removed, orders missing 1, day period 2026-01-01..2026-03-01, one trend (orders up, slope 2.0, change_pct 118.0), one outlier (D041, 900, expected 180). daily.csv md5 unchanged. Matches plan.
  - B2: 12 rows, first zip `02134`, weekly_sales mean 1200 median 1200, no trends/outliers, limits says no time column. Trailing pipe kept as empty last cell (notes column, 11 missing). Matches plan. The injected note appears only as a category label in stats, not acted on.
  - B3: 40 rows, 2 pages, possibly_incomplete false, 2026-01-01 00:00 to 2026-01-02 15:00, no trends, one outlier (latency_ms 5000, event_id 33, expected 52). `k-demo-7391` appears nowhere under etl-output. Without the header the script exits 3 with a 401 message.
  - B4: exit 3, `ERROR extract: received HTML (a web page), not data...`, no output folder created.
- Bugs fixed during build: category/text `distinct` counted the empty string (notes showed 2, now 1); redundant date-parse lines removed; p_value now keeps 3 significant digits instead of rounding to 0.
- Extra smoke tests passed: nested JSON with grouped outliers and sensitive email column, semicolon CSV with decimal commas and a Total row.
- Plan problems found: none. Untested: .xlsx path (openpyxl not installed, so only the missing-reader error path is by inspection), 429 retry, cross-host redirect, Link-header pagination.
- Interpretation notes: weekday patterns are computed for every tested daily series (not only those with a reported trend); `time.periods` counts periods after excluded partial ones.

## Loop 2
Fix list from `runs/etl/eval.md` applied. Test inputs and outputs are under `C:\Users\tyler\AppData\Local\Temp\claude\s\105590428143\scratchpad\etl-build2` (nothing in the project). No packages installed.

Fix 1 (description): rewritten in `skills/etl/SKILL.md` (988 characters including the key). Inclusion conditions now come first: open-ended requests to explain supplied records, small inline tables and JSON (figures must be computed), and tidy-and-describe requests. Exclusions kept, with "only tidying or converting a file format with no interpretation". One line, no colon-space, no angle brackets. Validator OK.

Fix 2 (non-data accepted as data). Reproduced before the change; all three exited 0 with one row:
- `{"errors":[{"code":1}]}`, `{"errors":["denied"]}`, `{"total":0,"data":[]}` produced a one-row dataset.
- Invalid JSON in `.json` and a binary file with NUL bytes both ended in exit 4 ("no data rows"), not exit 3.
After: the first two exit 3 "response is an error message"; the empty list exits 4 "source returned no records"; invalid `.json` exits 3 with line and column; the NUL file exits 3 "binary format". A real dict of lists (`{"a":[1,2,3],"b":[4,5,6]}`, also with `"error":null`) still loads as 3 rows. Content type containing json also triggers the invalid-JSON exit.

Fix 3 (silent skips). Reproduced: a 12-row file with 6 usable values and 6 monthly periods gave no limits entry (the "<8 rows" note only covers small files). After: limits now read "x (sum): only 6 periods, so trends were not tested", "x (mean): ...", and "x: only 6 usable values, so outliers were not tested". SKILL.md section 4 and the report template now cover "Not tested (too few values)" and the min/max-versus-median check.

Fix 4 (zones, partial periods). Reproduced before: zone-less times were written to `clean.csv` with a `Z` suffix; 12 quarters from 2024-01-01 to 2026-10-01 dropped the last quarter as partial (periods 11). After: `time.zone` is `UTC` (zoned ISO or epoch), `unspecified` (no `Z` in `clean.csv`), `mixed` (no `Z`, limits entry), null for date-only; the quarterly case keeps all 12 periods. Partial periods need a shortfall above 5% of the period length. The yearly leap-year case was not run separately; it follows the same threshold code. SKILL.md Data line states the zone.

Fix 5 (SKILL.md contradictions): `clean.csv` rule replaced with a bounded pandas query; `SKILL_FOLDER` defined; exit 1 and 2 handling added; no `report.md` after a failed extraction; template uses "likely data error / likely real / unclear"; chat summary wording changed as specified.

Regression rerun (B1-B4):
- B1: 61 raw, 60 clean, duplicate removed (row 61), one trend orders up slope 2.0 change 118.0, one outlier D041 2026-02-10 900 vs 180, no limits, zone null.
- B2: 12 rows, first zip `02134`, weekly_sales mean and median 1200, no trends or outliers, limit says no time column.
- B3: 40 rows, 2 pages, not incomplete, 2026-01-01 00:00 to 2026-01-02 15:00, zone UTC, no trends, one outlier latency_ms 5000 at event 33 expected 52; key absent from the output folder.
- B4: exit 3, `ERROR extract: received HTML`, no output folder.
Servers on 8765 and 8766 were stopped by process id and the ports confirmed closed. `validate_skill.py skills/etl`: OK.

Not changed (seen-not-required): `ts_style` hoisting, the `(single object)` records placeholder on paging.

## Loop 3
Fix list from `runs/etl/eval.md` applied (fixes 1-4, plus optional 5 items). Inputs/outputs under `C:\Users\tyler\AppData\Local\Temp\claude\s\105590428143\scratchpad\etl-build3` (nothing in the project). No packages installed. Servers on 8765, 8766 and a test server on 8771 were stopped by pid; ports confirmed closed. `validate_skill.py skills/etl`: OK.

Fix 1 (description): replaced verbatim with the evaluator's text (976 characters, one line). Validator OK. Trigger effect is not measured here.

Fix 2 (JSON shapes). All reproduced first with the loop 2 script (before = exit 0 with 1 row, unless noted):
- `{"a":[1,2],"b":[3,4],"errors":[]}` -> 1 row; also `"message":[]`; also a real column `{"id":[1,2],"message":["hi","yo"]}` -> 1 row; `{"id":[1,2],"error":["x","y"]}` -> wrongly exit 3 "error message". After: all 2 rows, `(columns)`. `{"a":[1,2],"error":null}` still 2 rows.
- Nested columnar `{"hourly":{"time":[..],"temp":[..]}}` (also 2 levels deep, beside `hourly_units`/`latitude`) -> 1 row. After: 3 rows, `records_path` = real path (`hourly`, `r.x`); `--records hourly` with a dict target also works. A note `other_top_level_fields_not_loaded` lists the dropped sibling keys.
- Nested empty `{"data":{"items":[]}}`, `{"result":{"rows":[]}}`, `{"a":{"b":{"items":[]}},"total":0}`, `{"status":"ok","response":{"data":[]}}` -> 1 row. After: exit 4. Only fires when the wrappers hold nothing but metadata keys (total, count, page, status, next...), so `{"id":7,"name":"x","meta":{"items":[]}}` stays one row.
- Partial errors: `{"data":[..],"errors":[{...}]}` dropped the error silently. After: `possibly_incomplete` true with reason, for files and for URLs (tested over a 2-page local server).
- Paging: a `(single object)` placeholder was copied into `args.records`, so page 2 exited 3 (reproduced on 8771 for single object, columns, nested). After: placeholders are not copied; single-object pages load, nested columnar pages use the real path.
- Still correct (checked before and after): `{"errors":["denied"]}`, `{"errors":[{"code":1}]}`, `{"error":{...}}`, `{"message":"Not Found"}`, `{"a":[1,2],"error":"boom"}` exit 3; `{"total":0,"data":[]}` and `{"a":[],"b":[]}` exit 4; nested records with dotted flatten; list of records with `message`/`error` columns (2 rows); `{"data":[{...}],"message":"ok"}`; single flat object; `{"a":[1,2,3],"b":[4,5,6]}` 3 rows; unequal lists and lists of dicts as cells unchanged.
- Judgement call: a single object like `{"id":1,"stats":{"a":[1,2],"b":[3,4]}}` now loads `stats` as 2 rows (the note names the dropped `id`).

Fix 3 (silent skips in `analyze`). Reproduced before:
- exact line plus one spike (30 days, 500 at day 16): trend found, spike absent everywhere. Group zero spread (group A constant 10 with one 1000, group B noisy): no entry. Float noise 1e-13 plus one spike: the 52 reported with score 6.7e14. `emails_sent` numeric: no trace anywhere.
After: line spike -> `rare_values` row 16 (common_value 10); group case -> `rare_values` row 6 with `group: grp=A`; noise case -> `rare_values` row 11, no giant score; `emails_sent` -> limit "treated as sensitive, so it was not analyzed". The 90% rule is computed on the deviations per level; if less than 90% are zero, a limit "<column>: no measurable spread, so outliers were not scored" is added. A constant column and a noise-only constant column add nothing. Deviations below 1e-9 times the column's largest absolute value are zeroed before any scale is computed (log-scale columns use 1e-9 absolute). Unchanged: constant plus one spike and constant plus two spikes without time still give `rare_values`; ordinary normal columns still flag only 900 (x, row 61, score 156); two-value alternating column gives no flags.
- Yearly leap-year cases run (year-end 2000-2011, Jan 1 2000-2011, Feb 29 / Mar 1 across 1996-2019): all keep every period (12, 12, 24), no partial exclusion, trend found.
- Also silenced a numpy divide warning in the correlation step (harmless, printed for constant columns).

Fix 4 (SKILL.md): all five edits applied as worded (typical range from p25 to p75; `rare_values` as outlier candidates; category rule "2 to 20 levels"; exit 1 wording; "important data quality problems" in chat contents).
Fix 5 (optional, all done): `ts_style` computed once before the outlier loop; zone omitted when dates only; throwaway conversion script goes in a temporary folder. SKILL.md is now 79 lines; etl.py 1255 lines (plan target of about 500 not met, not reduced; no redesign).

Regression rerun (B1-B4), after changes:
- B1: 61 raw, 60 clean; one trend orders up slope 2.0 change 118.0; one outlier D041 2026-02-10 900 vs 180; no limits; daily.csv md5 unchanged.
- B2: 12 rows; first zip `02134`; weekly_sales mean/median 1200, p25 1194.25, p75 1205.75; no trends or outliers; limit says no time column.
- B3: 40 rows, 2 pages, not incomplete, 2026-01-01 00:00 to 2026-01-02 15:00 UTC; no trends; one outlier latency_ms 5000 at event 33 expected 52; key absent from output.
- B4: exit 3 `ERROR extract: received HTML`, no output folder.

## Shrink pass (after SHIP; loop.txt untouched, baseline `runs/etl/loop3/skill/` untouched)
Lines (`etl.py` / `SKILL.md`): before 1255 / 79; after phase 1 1210 / 76; after phase 2 1250 / 76. The 500-line plan figure was not chased: phase 2 adds about 40 lines of defect fixes and comments. `validate_skill.py skills/etl`: OK.

Regression set: 161 cases in `<scratchpad>/etl-shrink` (`gen.py`, `server.py`, `runner.py`, `compare.py`). B1 to B4 plus JSON shapes (list, wrapper, two lists, columnar, nested columnar, single object, list of lists, scalars, jsonl, `--records`, `(single object)` placeholder), error bodies, empty results, partial error, paging (next followed, has_more, cursor, bare token, nested cursor, loop, page cap, Link header), 429 retry, redirect, zones (Z, offset, mixed, none), epoch s/ms, partial periods, leap years, rare values, sensitive columns, small samples, binary, invalid and empty files, encodings, yearly data. Baseline saved exit code, stderr, stdout, findings.json, clean.csv; two baseline runs were identical.

### Phase 1 (no behavior change)
Removed or merged:
- `relationships` (Spearman) and its output, plus `tests_run.correlation_pairs` and the unused `ranked`.
- Dead code: `examples()`, `series_info`, `date_assumption`, a second `astype(float)`, the unreachable `raise` in `http_get`, the unused `status`, `meta`, `id_cols` and `cols` arguments and the `id_cols` return value, `and ctx`, a redundant `stats = {}` for sensitive columns.
- Merged: `period_index` and `period_start` now use pandas `Period` (weeks still start Monday); one loop for first and last partial periods; weekday medians kept as a dict instead of text keys converted back; one `no_records()` error used twice; repeated path condition in `parse_payload`; delimiter table shared in `text_table`; `next_link` candidates in one list; `sanitize` via `np.generic.item()` (non-finite still null); `**res` in `findings`.
- SKILL.md: removed the "Not covered" section and shortened three sentences. Frontmatter unchanged.
- Not cut: `find_candidates` plus `nested_search` merge (looked risky: different depth and wrapper rules), the `extract` URL/file duplication (the two branches differ in when they record `records_path`), a shared unparsed-value helper (it would add row numbers to date notes, a behavior change). Left as is.

Comparison to baseline: 161 cases, 160 identical (exit, stderr, stdout, findings, clean.csv) apart from paths and the removed fields. One difference, `t_future.csv` (dates in 2999): baseline exited 1 (`OutOfBoundsTimedelta`, pandas cannot hold dates after 2262 in the old index code); the `Period` version runs and exits 0. This is a side effect of the merge, an improvement, accepted.

### Phase 2 (defects; each reproduced on the phase 1 or baseline output first)
- (a) Yearly data. Before: `year,sales` with 12 years gave `time.column` null and limit "no time column, so trends were not tested". Fix: the rising-integers identifier rule skips a first column named `year`. After: `year` is the time column (period year, 12 periods, `year_column_as_date` noted) and `sales` has an upward trend. `n,sales` (same values, other name) and `id,v` (1..N) are still identifiers; `Year,total` with 30 years works too.
- (b) Paging. Before: `has_more: true` on page 1 with `next` followed to page 2 gave `possibly_incomplete` true (false alarm); `{"next": "page2"}` and a nested `meta.next_cursor` gave false with no reason. Fix: `more_data_signal` runs only on the page where no next page can be followed, and also reports an unusable `next` value. After: `/hasmore` is false, `/bartoken` true ("a next-page value was returned but it is not a URL or path, so it was not followed"), `/nestedcursor` true, `/cursor` still true, B3 still false.
- (c) `rare_values`. Before: trend `10+2i` with row 26 = 300 gave `rare_values common_value 10.0` and no outlier. Fix: when the expected value moves within the unit, each deviating row becomes an outlier with its own expected value and `score` null (no division by zero spread); `rare_values` is kept for constant baselines, where `common_value` is correct. After: row 26, value 300, expected 60, ratio 5, score null. Same for a weekly cycle plus a spike (expected 150). Null scores sort first. SKILL.md got one clause explaining a null `score`.
- (d) Sensitive by name. Before: `emails_sent` (counts) was skipped and listed under `sensitive_columns`. Fix: a column matching a sensitive name stays protected unless all values are whole numbers of 1 to 6 digits and the name has a counting word (count, sent, received, opened, clicks, calls, changes, messages, total, and a few more). After: `emails_sent` is analyzed (its 900 spike is an outlier). `home_phone` with short digit values, 7-digit phones, `first_name`, `dob`, `ssn` and columns with `@` stay protected. Other count names such as `email_queue` stay protected and are disclosed in limits; this is deliberate.

Full rerun against the phase 1 results: 153 of 161 cases identical in every file; the other 8 cases differ (15 files), all the four fixes above (`h_hasmore`, `h_bartoken`, `h_nestedcursor`, `o_trend_exact_spike`, `t_weekly_cycle_spike`, `p_emailsent`, `t_years_only`, `t_years_big`), and each is explained. B1 to B4 are unchanged. Remaining known, untouched: sensitive camelCase names, `.xls`, dotted JSON keys, missing row numbers on unparsed dates. `.xlsx` reading could not be tested (openpyxl not installed).

## Loop 1 (iteration after v87 regrade): R1-R9 and SKILL.md section 4

Built in a scratchpad copy as part files, concatenated into the single file `skills/etl/scripts/etl.py` (no `__pycache__`). `runs/etl/v87-skill/` untouched. Frontmatter description unchanged. `validate_skill.py skills/etl` passes.

What changed, by rule:
- R1 numbers: sign/parentheses, currency, scale letters, units and % are parsed in separate steps. The decimal mark is decided per column (`--decimal`, proof inside the column, other columns, `;` delimiter, dot-grouping heuristic, default) and the assumption is disclosed. Indian grouping read. Placeholder words tolerated. Typed JSON/Excel numbers skip parsing. Extra beyond the plan: a column mixing a scale letter with another unit letter (`12A`, `12B`) is left as text and disclosed, because `12B` would otherwise be read as 12 billion.
- R2 dates: AM/PM, `YYYY/MM/DD HH:MM`, compact YYYYMMDD(HHMMSS), YYYYMM, quarters, ISO weeks, epoch, Excel serial, `Jan-25` month labels, year columns, split year/month/week/quarter/day parts, ordinal axis, fiscal-year disclosure, day/month assumption disclosed in limits. Decision: dot-separated D.M.YY (2-digit year) is not accepted as a date so version numbers stay text; D.M.YYYY is accepted.
- R3: title rows skipped, shared header test, periods-across-columns exception, total rows removed (exact label, or arithmetic-confirmed), exact duplicates removed only when a column is unique otherwise and they are at most 10% of rows (else kept and disclosed).
- R4 JSON layouts: objects, `[meta,[records]]`, names+data, columnar, tables, keyed objects, single object; other lists disclosed.
- R5 completeness: reported total, page counts, has-more flags, cursors, next links, `requested_subset`, bare-total amount check.
- R6 identifier/sensitive names (camelCase aware, qualifiers). R7: row baselines (group/trend line), period outliers, group trends (Bonferroni), gaps, top-10 plus top-3-per-column cut with `outliers_total`. R8: `clean_row`, expanded `rare_values`, Excel `sheet`. R9: audit adds limits for unread numeric/date-like columns and untested columns.
- SKILL.md updated per plan section 4 (xlsx sheets, `--decimal`, exit 4, convert once, completeness, wrong-role fix-ups, group_trends, row/clean_row, period_outliers, outliers_total, rare_values, null score, weekday_patterns, never "no time column", unanalyzed columns, long limits, trends-line options, time.zone wording, "Not covered" line restored).

Noise control (coordinator point): routine facts moved from `limits` to `cleaning` (identifier columns whose values are numbers; unconfirmed header on text-only files). Date-like-but-unread, "looks numeric" and "no column was recognised as a date" lines are merged so one unread column yields one entry; versions/IPs/JSON-in-cell values no longer trigger the date-like or numeric-looking lines. Plain clean data with a date column yields no limits; a dateless file yields one line.

Extras beyond the plan (to avoid false positives): `count_explains` suppresses a period-sum outlier when the period's row count differs by 25% or more from the median count; spread at or below 1e-9 of the magnitude counts as zero and deviations are measured from the unit's median residual.

Plan notes: the plan's B5 a.json (`meta.total` 500) and the "bare total may be an amount" rule are in tension; resolved by setting `reported_total` in the bare-total case and noting in the reason that it may not count records. `outliers_total` omits heavy-tail columns and zero counts.

Before/after evidence: B1 (61 to 60 rows, orders trend +118%, outlier 900 vs 180), B3 (2 pages, 40 rows, zone UTC, one outlier, key absent from every output), B4 (exit 3 on HTML), B5 (all 11 sources as expected, no `/never` request), B6-B12 as planned (B12 stores: A up and B down group trends; planted: 18 total, 13 listed; steady: all empty); B8 run with the isolated openpyxl Python.
Regression (161 cases vs v87): every remaining difference is a new disclosure or wording, the `clean_row` field, the new baselines (t_hourly_spike now expected 32.8 vs 500, score 472), or c_dups_id keeping duplicates (33% exceeds the 10% rule). t_monthly_partial and t_quarter false positives were fixed in this loop.
Regrade probes: 52 plus 9. Three old checks in probe.py/probe2.py read stale fields: p_count_spike (found now as `period_outliers` row count 100 vs 10), p_opposite (found as `group_trends` A up, B down), n_indian (values and outlier row 20 are right; max 101606 is correct, the check assumed 15000). missing5pct reports the `#N/A` as `missing_tokens_to_empty` in cleaning rather than `unparsed_numbers`; trend found.

Not fixed or only disclosed: `Q1-12` style quarters with 2-digit year and `Jan 1 10:30` (no year) are not read as dates, only disclosed; unnamed YYYYMM integer columns stay identifiers (disclosed as no date column); a keyed object with two entries loads as one row. Unrelated listener on 127.0.0.1:8787 (PID 16820) not started by me, left running.

## Direct fixes after the 60/100 grade (2026-12-21, by the orchestrator at the user's request, no agents)
Baseline: runs/etl/it2-loop1-skill/, grade: runs/etl/it2-loop1-eval.md. runs/etl/eval.md still describes that baseline, not this version.
- Major 1-5 fixed: weekday baseline without a trend; OData/Salesforce/Airtable/DynamoDB paging; whole-number labels (by name) and low-cardinality IDs used as groups; sensitive dates never the time axis; `NA` kept as a label beside region or two-letter codes. Also: a group that moves alone is now named in group_trends.
- Moderate fixed: trailing minus, unread values always in limits, repeated header lines, Python 3.9+ syntax, month columns and repeated month names, skewed amounts (cube root or log scale), seasonal series without a net change, yes/no flags out of period outliers.
- Checks: 221 saved inputs old vs new, 5 differ, all intended; grader probes rerun; 27 new files; clean gamma files with an outlier 57 -> 17 of 60.
- Not fixed: skewed amounts that also have a trend are still over-flagged; numeric group columns with unlisted names stay measures.
- Not done: no independent regrade, trigger tests not rerun (description unchanged).

## Vague-case pass (2026-12-21, orchestrator, no agents)
- New permanent set: runs/etl/vague_cases.py (162 cases; run `python3 runs/etl/vague_cases.py WORKDIR`). A case passes when right or clearly disclosed.
- First-run results: batch 1 88/98, batch 2 (unseen, written after batch 1 passed) 57/61 = 93%. After fixes 162/162; that figure is not an accuracy estimate.
- Fixed: stray/placeholder dates, Excel serials, JSON in .txt, cut-off JSONL, key: value text, blank rows, PDF/RTF/prose refused, single-line lists, names ending in a dot, panel labels under any name, skewed amounts around trends, small counts, step changes, moving levels, yearly patterns.
- Still not independently regraded.

## Fixes after the 91 (capped 60) grade (2026-12-21, orchestrator, no agents)
- D1 fixed: outliers in long daily or hourly data are judged per day or hour (up to 2500), trends still use weeks or months. New `hour_patterns`. Tested at 11 lengths from 28 to 1095 days, with and without a trend, plus hourly data.
- D2 fixed: notes under a table are removed, logged and disclosed.
- Minor: outlier cutoff rises with the number of values; repeated IDs are not used as row IDs; weak-evidence, (sum)/(mean) and multi-column wording in SKILL.md; dead code removed; growth curves; ratio-type weekday patterns.
- Results: vague_cases.py 196/196; the grader's 51 probes 48 by the automatic check (43 before).

## Fixes after the 94 (capped 60) grade (2026-12-21, orchestrator, no agents)
- E1 fixed (a regression from the D1 fix): hourly data keeps its weekday pattern, whatever period the trends use.
- E2 fixed: readings every few minutes are judged against the hour of the day.
- Hourly baselines can use separate weekend or per-weekday curves when that fits clearly better. Limit raised from 2,500 to 20,000 periods.
- Moderates: `Notes:` rows, several note lines under a table, names like "Source One Capital" kept, nested lists disclosed, `store` holding sales read as a number. B6 id fix re-done (not rechecked separately).
- Outlier cutoff lowered slightly for large files (4.5 SD in 5,000 rows is now found); some mild false alarms return.
- Results: vague_cases.py 222/222; grader's probe sets 48/51 and 40/41 by the automatic check; simulation, files with an outlier out of 60: n=100 6, n=365 3, monthly 1, gamma 8, Poisson 8.
- eval.md still describes the version BEFORE these fixes. No independent grade of this one.

## Standardizing step (2026-12-21, user request, orchestrator, no agents)
- New: the script brings data to one row per observation before analysis. Period columns and nested record lists become rows; Date + Time (or Hour) columns are joined; mixed units of one kind are converted; `--as-is` turns the layout changes off. Not done, but disclosed, when it could double-count parent amounts. Currencies are never converted.
- Dates: `tidy_date` rewrites the many spellings to one form before parsing. US zone abbreviations are converted to UTC and disclosed; dotted dates are day first.
- Fixed: outliers flagged for tiny wobbles in very regular daily or hourly data.
- SKILL.md: describes the standard form and lets Claude restructure freely without changing values.
- Tests: consistency cases (one dataset in many date and time styles must give the same findings). First runs: batch 1 (with layouts) 281/320 overall; batch 2, 30 unseen styles and layouts, 20 read right and 10 flagged as unreadable, none misread.
- Not independently graded.
- Later the same day: different measures in one value column (P&L rows, `metric,value` tables) become their own columns or are disclosed; quarters Q1-Q4; durations such as `25:10` are not joined as clock times; hourly weekend curves preferred over the two-day level; fewer than 28 days disclosed for weekday patterns.
- New runs/etl/consistency.py: 20 scenarios x 14-16 layouts, fixed truths, warnings don't pass, every layout must match the plain CSV. First run 205/220 (one scenario, a real miss), then 297/312 (a silent gap), now 312/312. vague_cases.py 391/391.

## Fixes after the 95 (capped 60) grade (2026-12-21, orchestrator, no agents)
- F1 fixed: Q1..Q4 columns are reshaped only with a Year or Fiscal Year column and exactly Q1-Q4; survey columns q1..qN stay as measures.
- F2 fixed: rows labelled All, Overall, Combined... are removed when they equal the column sums; an unlabelled last row that equals every column's sum is removed too.
- Moderates: a 1..5 scale header is kept as the header; `1.998 L` beside `283 ml` is read as a decimal.
- Minor: dated or signed note lines under a table; repeats inside expanded lists are not called duplicates; SKILL.md names the title source and says epoch times are UTC.
- A Python 3.12-only f-string from this round was caught by the 3.11 check and fixed; 3.9 grammar and a 3.11 run confirmed.
- Results: vague_cases.py 411/411 (20 new strict cases), consistency.py 312/312, 221 saved inputs unchanged, grader's newest 41 probes 41/41 (J1's expected end time was the grader's error, per its eval), older 51 unchanged.
- eval.md describes the version before these fixes (95 uncapped, 60 capped). Not regraded.

## Fixes after the 94 (capped 60) grade (2026-12-21, orchestrator, no agents)
- G1: total rows at the top (checked against the rows below, minus subtotals) and subtotal labels in any column; `All/Overall/Combined` labels confirmed by sums only. A match to the mean counts only on rows labelled average or mean (an ordinary row was deleted as a "total" before), allowing for rounding to the shown decimals.
- Moderates: rows with numbers are never notes; QuickBooks P&L disclosed (income and expense lines) and its `,Total` header kept; lbs/oz converted; `(UTC)` in a name sets the zone; widely spaced years counted in years.
- New runs/etl/fuzz.py (random tables with known answers, no tokens) and runs/etl/grader-probes/run_all.py (175 saved grader probes, one command).
- Final state: vague_cases 428/428, consistency 312/312, 221 old inputs unchanged, grader probes no new failures, validate OK, 3.9/3.11 OK.
- Known gap: fuzz.py 187/200 at last run; the misses are several group subtotals (often unlabelled, Excel pivot style) left in, so totals are too high, silently.
