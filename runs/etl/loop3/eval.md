# Evaluation: etl, loop 3

Basis: all listed files read in full, including `scripts/etl.py`. I could not execute code. Defects marked "traced" come from reading the source, so reproduce each one before changing it.

## 1. Score

| Category | Points | Score | Why |
|---|---|---|---|
| Trigger precision | 25 | 25 | 8 of 8 official cases pass, and no diagnostic repeat went the wrong way. The description names concrete situations. |
| Task success | 25 | 25 | B1 to B4 meet every expected result. The invented range in B3's reply is gone. |
| Clarity | 20 | 16 | The loop 2 wording fixes landed. About six of the 13 confusions are real, all small. Two result fields are never explained. |
| Economy | 15 | 10 | Two files and a 79-line SKILL.md are right. The script grew again, to 1,255 lines against about 500 planned, and has dead code. |
| Robustness | 15 | 9 | All reported loop 2 cases are fixed. Tracing found new ones: yearly data can lose its time column, and paging completeness is misjudged both ways. |
| **Total** | **100** | **85** | Bar is 80. |

Hard fails: none. The triggers passed, the build log records `validate_skill.py` as OK, and the script ran in every behavior test.

### Did the loop 2 fixes land?

| Loop 2 fix | Status | Evidence |
|---|---|---|
| 1. Description | Landed | Text matches; T3 and T4 pass officially and in every repeat. |
| 2. JSON shapes | Landed | `columnar_keys`, `nested_search`, `partial_error` and the `(` placeholder guard are in place. X1, X2, X3 and X6 confirm four shapes. The paging guard was tested only by the executor. |
| 3. Silent skips | Landed, one flaw | Zero spread, per-level spread, the 1e-9 tolerance and the sensitive-column limit are present. `common_value` is wrong when the baseline is a trend line (defect 3). |
| 4. SKILL.md wording | Landed | All five edits are present. |
| 5. Optional cleanups | Landed | `ts_style` is computed once; the zone and temporary-folder wording is in. |

### Do the tester's passes hold up?

- **B1 to B4: all hold.** The quoted figures agree with the setup data and the plan. B1 now includes the within-region check.
- **X1, X2, X3, X6: hold.**
- **X4: "partly" is fair.** Listing the spike under `rare_values` is what my loop 2 fix asked for. The wrong `common_value` is a script bug.
- **X5: holds.** The skip is disclosed, but the 5000 is not visible because `stats` is empty.
- **Confusions that are real:** 2, 6, 7, 9, 10 and 12. Confusion 4 is a minor Windows gap. The rest are not defects. For 8, the code does name the series in `limits`; the tester had no run that showed it.

## 2. Verdict

**SHIP**

85 is above the bar of 80 and no trigger test failed. This is not a claim that the script is defect-free: fix defects 1 and 2 below during the shrink pass.

## 3. Remaining defects, by impact

1. **Yearly data can lose its time column (traced).** In `clean`, a first column of unique integers rising by 1 becomes an identifier. A plain `year,sales` file for 2010 to 2025 matches, and the later year-to-date step only accepts columns with role `number`. The output then wrongly says "no time column, so trends were not tested". The plan's rules 3 and 4 conflict here. Change: skip the rising-integers rule when `leaf(c0).lower() == "year"`.
2. **Paging completeness is wrong in both directions (traced), in `extract`.**
   - False alarm: `has_more: true` or a cursor on page 1 sets `possibly_incomplete` even when the next URL was followed to the end. Check these only on the last page fetched.
   - Missed: a `next` value that is a bare token, a number or a path such as `events?page=2` is neither followed nor reported. Nested cursors such as `meta.next_cursor` are also missed. With no top-level total, page one passes as the full dataset. Change: if any of these is present and no next page was followed, add a reason.
3. **Wrong `common_value` in `rare_values` (confirmed by X4).** `exp[mm][0]` is the first row's expected value, which is meaningless on a trend line. Change: replace `common_value` with an `expected` list matching `rows`, and add the actual values.
4. **Some JSON shapes still load as one row with exit 0 (traced).** Examples:
   - records keyed by date or ID: `{"series":{"2026-01-01":{...}}}`
   - top-level columns beside metadata: `{"status":"ok","time":[...],"temp":[...]}`
   - a wrapped scalar list or list of lists: `{"data":[1,2,3],"total":3}`
   - empty results under other names: `{"found":0,"hits":[]}`

   Do not add more parsers. In SKILL.md section 3, add: "If `records_path` is `(single object)` and the source should hold several records, rerun with `--records`; if that fails, convert it to CSV once, as for exit 3."
5. **Sensitive-column gaps (traced).** `SENS_RE` misses camelCase names such as `homePhone` and `billingAddress`, and a missed phone column can be used as an outlier's `id`. Sensitive columns also skip the missing-value check under `quality`.
6. **SKILL.md gaps.**
   - `relationships` and `weekday_patterns` are never mentioned, and weekday keys 0 to 6 (Monday is 0) are not explained.
   - `time.zone` values `unspecified` and `mixed` are not mapped to report wording.
   - There is no instruction for when a within-group trend disagrees with the overall one.
   - An empty result (exit 4) is not listed among the cases that should not be converted.
   - Section 4 does not cover columns skipped as sensitive.
7. **Small script issues (traced).**
   - Unparsed dates are logged without row numbers, which plan rule 6 requires.
   - `.xls` is sent to openpyxl, which cannot read it.
   - JSON keys containing a dot break `get_path`, with a clear exit 3.
   - Data spaced more than 366 days apart gets a misleading limits message.

Still untested: `.xlsx` reading, 429 retry, cross-host redirect and `Link`-header paging.

## 4. Shrink candidates

Line savings are estimates from reading. The safe cuts (A and B) save about 85 lines, leaving roughly 1,170. **About 500 is not reachable without removing planned behavior;** the plan underestimated its own spec.

### A. Dead code: cut first (about 10 lines)

| Where | What | Lines |
|---|---|---|
| `examples()` | Never called | 4 |
| `analyze` | `ranked` (computed, never used) and `series_info` | 2 |
| `clean` | `date_assumption` (set, never read); second `astype(float)` on a float series | 3 |
| `http_get` | Final `raise` after the loop is unreachable | 1 |
| Signatures | Unused: `meta` in `clean`, `id_cols` in `analyze` (and in `clean`'s return), `status` from `http_get`, the repeated `and ctx` | 0, simpler |

### B. Merge without changing behavior (about 75 lines)

| Where | What | Lines | Risk |
|---|---|---|---|
| `period_index`, `period_start` | Use pandas `Period` ordinals and `start_time`; weeks must still start on Monday | 20 | Medium |
| `find_candidates`, `nested_search` | One walker collecting record lists, column tables and empty lists | 10 | Medium |
| `text_table` | Tighten the row parsers and the separator map | 8 | Low |
| `extract` | One helper to copy `format`, `records_path`, notes and partial errors for URLs and files | 6 | Low |
| `sanitize` | Shorten, but keep non-finite values as null | 5 | Low |
| `clean` | One helper for unparsed dates and numbers (also fixes the missing row numbers); shorter `year` block | 7 | Low |
| `analyze` | One loop for first and last partial periods; keep weekday medians as a dict instead of converting keys to text and back | 8 | Low |
| `json_rows`, `parse_payload` | Share the "no records" error; merge the two repeated path conditions | 7 | Low |
| `run` | Use `**res` in `findings` | 2 | Low |

### C. Planned features: the user decides

| Feature | Lines | Recommendation |
|---|---|---|
| `relationships` (Spearman) | about 16 | Best candidate. SKILL.md never uses it and the user did not ask for it. If kept, add a SKILL.md line. |
| `read_excel` body | about 20 | Keep. Excel is a named input, though reading is untested. |
| Weekday pattern | about 15 | Keep. It stops normal weekly cycles from being flagged as outliers. |

Not requested by the plan or a fix list: the `other_top_level_fields_not_loaded` note in `parse_payload` (about 4 lines). Keep it, because it is the only disclosure when a nested table is loaded and its sibling fields are dropped.

### D. Do NOT cut: each protects against a defect found in loops 1 to 3

- **JSON checks:** `columnar_keys` with its `ERR_KEYS` handling, the nested column search, `--records` on a dict, and the empty-list exits with code 4, including the `META_KEYS` wrapper test.
- **Loud failures:** error-object rejection, the invalid-JSON exit and the NUL-byte check in `decode`.
- **Incomplete data:** `partial_error`, and the guard that keeps `(` placeholders out of `args.records`.
- **`limits` entries:** too few periods, too few usable values, no measurable spread, sensitive column not analyzed, mixed time zones.
- **Outlier safety:** the 1e-9 tolerance, the per-level zero-spread rule and `rare_values`.
- **Time handling:** `date_zones`, `time.zone`, `Z` written only for UTC columns, and the 5% partial-period threshold.
- **Small build fixes:** `distinct` ignoring empty strings, and `p_value` kept to 3 significant digits.

Also keep these planned protections, even though no loop found a defect in them: `redact`, `redact_source`, `_Redirect`, `unique_dir`, leading-zero identifiers and the trailing-pipe handling.

### How to verify the shrink

1. Save `findings.json` and `clean.csv` for B1 to B3 and every X input that succeeds, plus the error text and exit code for B4 and X2.
2. Do A and B with no behavior changes. Outputs must match, apart from the output path and, if the shared unparsed-value helper is used, the added date row numbers.
3. Then fix defects 1 to 3 as a separate change with their own test inputs, and rerun B1 to B4.
4. Leave the `description` alone, so the trigger results stay valid.

## 5. What's good (do not break)

- Statistics are exact, leading zeros survive, the key does not leak, and skipped tests are disclosed.
- The description triggers reliably, and non-data sources fail with clear errors.
