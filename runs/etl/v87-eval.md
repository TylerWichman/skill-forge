# Evaluation: etl, re-evaluation after cleanup (loop.txt 0)

Basis: every listed file read in full, including both versions of `scripts/etl.py`. I could not execute code. "Traced" means found by reading the source, so reproduce it before changing anything.

## 1. Score

| Category | Points | Score | Why |
|---|---|---|---|
| Trigger precision | 25 | 25 | 8 of 8 official cases passed and no repeat went the wrong way. Those runs are from loop 3; the description is identical, so they still apply. |
| Task success | 25 | 24 | B1 to B4 meet every expected result. One point off: B3's reply cites an "API total of 40" that the tester took from the mock server's source, not from `findings.json`. |
| Clarity | 20 | 16 | The confusing `common_value` on trend lines is gone. Most SKILL.md gaps from the last evaluation are still open, and the new null-`score` wording is slightly wrong. |
| Economy | 15 | 11 | Dead code and an unused feature are gone and SKILL.md is 76 lines. The script is still 1,250 lines, 5 fewer than before. |
| Robustness | 15 | 11 | Three of the four fixes are right and one is partial. Some incomplete API responses still pass silently. |
| **Total** | **100** | **87** | Bar is 80. |

Hard fails: none. The build log records `validate_skill.py` as OK, and the script ran in the behavior tests.

## 2. Verdict

**SHIP**

87 is above the bar and no trigger test failed.

## 3. Are the four fixes correct?

| Fix | Result | Evidence |
|---|---|---|
| (a) Yearly data | Correct for a column named `year` | X6 passes. `fiscal_year` and similar names still become identifiers (defect 4). |
| (b) Paging completeness | Correct for the reported cases, with one small regression | X7 passes. `more_data_signal` runs only when no next page can be followed. If `next` points to a page already fetched, the loop now exits with no reason, even when `has_more` is true; loop 3 reported it (traced, rare). |
| (c) Spike on an exact trend | Correct | X4 gives row 16, value 400, expected 130, null score. Constant baselines still use `rare_values`. Null scores always sort first, which causes defect 7. |
| (d) Count columns with sensitive names | **Partial** | X5 passes for `emails_sent`. The code comment also promises `phone_calls`, but that is not analyzed (defect 2). |

## 4. Did the cleanup remove anything needed?

No.

- **Code:** I compared the merged parts with the loop 3 code: periods, partial periods, weekday medians, `next_link`, `sanitize` and the shared error. I found no unwanted behavior change. The executor's comparison agrees: 160 of 161 cases identical, and the other one now works instead of crashing.
- **Protections:** everything on the last evaluation's "Do NOT cut" list is still present.
- **`relationships`:** this was in the plan, so removing it departs from the plan. SKILL.md never used it and no test needed it, so the cut is reasonable.
- **"Not covered" in SKILL.md:** a small loss. The description still excludes building and scheduling pipelines, but nothing now says that comparing runs or loading a remote database is out of scope.

## 5. Comparison with loop 3

| Category | Loop 3 | Now |
|---|---|---|
| Trigger precision | 25 | 25 |
| Task success | 25 | 24 |
| Clarity | 16 | 16 |
| Economy | 10 | 11 |
| Robustness | 9 | 11 |
| **Total** | **85** | **87** |

Loop 3 keeps its published score. Most defects below exist in both versions, so they do not affect the difference. The lost Task success point comes from the tester's reply, not from a change in the skill.

**Keep the current version.** It fixes wrong or missing results that loop 3 gives on yearly files, paged APIs and spikes on a steady trend. Its only regressions are rare. The 2-point gap is small; the reason to keep it is the fixes, not the score.

## 6. Remaining defects, by impact

### Matter for ordinary use

1. **Incomplete API data can pass as complete (traced, both versions).** `extract` reads only a top-level `total`, `total_count` or `count`. It misses `{"meta":{"total":500},"data":[...]}`, page-number paging (`"page":1,"total_pages":10`) and a next link under other wrappers, such as `info.next` or `pagination.next`. A JSON file saved from an API is not checked for `total` or `has_more` at all. SKILL.md asks for a comparison with the API total, but `findings.json` does not record it.
   - Change: look one level down for totals, `total_pages` and next links; run the same checks on JSON files; save the total as `extract.reported_total`.
2. **`phone_calls` is skipped without a notice (traced).** `is_sensitive` lets it through, but `is_name_id` then makes it an identifier because `phone` is in `ID_ANY`. It gets no statistics and no `limits` entry, and it can be used as an outlier's `id`. Loop 3 at least listed it as sensitive. `sku_count` has the same identifier problem in both versions.
   - Change: in `is_name_id`, return False when the name has a word from `COUNT_WORDS` and its last word is not in `ID_LAST`.
3. **Month labels such as `Jan-26` may get wrong dates (likely, not confirmed; both versions).** Excel often exports months this way. The value goes to `pd.Timestamp`, which may read it as 26 January of the current year.
   - Change: reproduce it first. If confirmed, parse `Mon-YY` explicitly as month and year.
4. **Some time columns are not recognized (traced, both versions).** `fiscal_year` rising by 1 in the first column becomes an identifier. `2026-Q1` stays text. Both can lead to "no time column, so trends were not tested".
   - Change: accept names whose last word is `year` in both year checks, and parse `YYYY-Qn`.
5. **Row numbers do not match `clean.csv` (traced, both versions).** `row` counts raw data rows, and `clean.csv` has no row column. After duplicates are removed, looking up a row by position can return the wrong record. This matters most for `rare_values`, which gives rows but no values.
   - Change: add the actual values to `rare_values`, and state in SKILL.md section 4 that `row` is the raw row number.
6. **SKILL.md gaps (both versions, except the last).**
   - No instruction for when a within-group trend disagrees with the overall trend.
   - `weekday_patterns` is never mentioned, and its keys (0 is Monday) are not explained.
   - `time.zone` value `mixed` has no report wording; `unspecified` has to be guessed.
   - An empty result (exit 4) is not listed among the cases that should not be converted.
   - Columns skipped as sensitive are not covered. Count or rate columns such as `births` and `email_opens` are skipped, and only `limits` says so.
   - No advice for a `(single object)` result that should hold many records, which would cover the JSON shapes in the last evaluation's defect 4.
   - New: a null `score` is explained by "neighbouring values", but the spread is measured over the whole column.

### Rare cases

7. **Tiny deviations can rank first (traced, new).** On an otherwise exact trend, a value off by 1 gets a null score and sorts above real spikes. In wide data it could push one out of the top 10. Change: rank null scores by relative deviation.
8. **Lost warning on a repeated `next` page (traced, new).** Change: in the `nxt in seen` branch, add the `more_data_signal` reason before `break`.
9. **Very long numbers (traced, both).** If the first column holds unique whole numbers too large for a 64-bit integer, `astype(np.int64)` fails with exit 1, and the advice to convert to CSV does not help.
10. **Sensitive camelCase names (traced, both).** `homePhone` and `billingAddress` are not protected.
11. **Small items (both).** Unparsed dates lack row numbers. `.xls` goes to a reader that cannot open it. JSON keys containing a dot fail with exit 3. A mostly empty column with one value is labelled `constant_column`. Removed thousands separators are not logged.

Still untested: `.xlsx` reading. The build log lists 429 retry, redirects and `Link`-header paging in the executor's comparison set, but the tester did not check them.

If only a few are fixed, do 1, 2 and 5, and check 3. Leave the description alone so the trigger results stay valid.

## 7. What's good (do not break)

- Statistics are exact, leading zeros survive, the API key does not leak, and non-data sources fail with clear errors.
- The description triggers reliably, and the cleanup was checked against a saved baseline.
