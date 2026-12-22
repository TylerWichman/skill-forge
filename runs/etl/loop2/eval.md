# Evaluation: etl, loop 2

Basis: all listed files read in full, including `scripts/etl.py`. I could not execute code. Script defects below come from tracing the source, so reproduce each one before changing it.

## 1. Score

| Category | Points | Score | Why |
|---|---|---|---|
| Trigger precision | 25 | 19 | 7 of 8 official cases pass; T4 failed. All 4 no-fire cases held. The repeats show T3 is unreliable too. |
| Task success | 25 | 23 | B1 to B4 meet the plan's expected results. B3's reply again contains a figure that is not in the data. |
| Clarity | 20 | 16 | Loop 1 contradictions are gone. Still vague: the within-group check, exit 1 versus refused sources, and the chat contents. |
| Economy | 15 | 11 | Two files and a 78-line SKILL.md are right. The script is 1,170 lines against a plan target of about 500. |
| Robustness | 15 | 9 | The reported loop 1 cases are fixed, but related JSON shapes still load as one bogus row and some skipped tests are still silent. |
| **Total** | **100** | **78** | Bar is 80. |

### Did the loop 1 fixes land?

| Loop 1 fix | Status | Evidence |
|---|---|---|
| 1. Description | Landed, not sufficient | All requested conditions are present. T3 now passes officially; T4 does not. |
| 2. Non-data as data | Landed as specified | Error objects, top-level empty lists, invalid JSON and NUL bytes all raise. Neighboring cases remain (fix 2). |
| 3. Skipped tests | Landed as specified | Both "too few" branches write to `limits`, naming the column or series. Other silent skips remain (fix 3). |
| 4. Zones, partial periods | Landed | `time.zone` exists, `Z` is written only for UTC columns, and the 5% tolerance is applied at both ends. |
| 5. SKILL.md contradictions | Landed | All requested wording is in place. |

### Do the tester's passes hold up?

- **B1: holds.** The skipped within-group check is a fault in the vague instruction, not in the result.
- **B2: holds.** The note in the data is described, not obeyed.
- **B3: holds against the plan, with a rule violation.** UTC is now correct. The reply says "about 50 to 55 ms", but normal values are 50 to 54. The same error was flagged in loop 1, so SKILL.md needs a specific rule (fix 4).
- **B4: holds.**
- Tester confusion 8 is mostly wrong: the "too few" entries in `limits` do name the column or series.
- Tester confusion 9 is not a defect: the description differs from the plan because loop 1 required it.

### Trigger evidence

- The official T4 failure is a hard fail under the rubric. The repeats do not cancel it.
- On Haiku, counting the official run and the repeats, T4 fired 5 of 6 times and T3 fired 4 of 6. T3 is the weaker case even though it passed officially.
- These samples are small. At those rates, both cases would pass together in a single run only a little over half the time. A pass next loop would be weak evidence of improvement, and a fail weak evidence against it, unless repeats are also run.

## 2. Verdict

**ITERATE**

One official trigger test failed, which is a hard fail, and 78 is below 80.

## 3. Fix list

**Required: fixes 1 to 4. Optional: fix 5.**

1. **REQUIRED (hard fail). `skills/etl/SKILL.md`, frontmatter `description`: put the trigger condition first and shorten the path to it.** The weak kind of request is a vague ask to interpret a small amount of data pasted inline, which the model can answer without a skill. The current text puts that condition inside a long parenthesis. Replace the description with:

   > Computes a snapshot of a dataset the user supplies by running a bundled script that extracts, cleans, saves and analyzes it. Use this skill before answering whenever a message contains or points to records (an API URL, a CSV, TSV, JSON or Excel file, or rows or JSON pasted inline) and the user wants to understand them, including vague requests to explain, interpret, review, summarize or describe the data, to check it for anything unusual, or to ETL it. This applies even when the data is only a few rows and looks easy to read, because figures must be computed by the script and not by eye. Cleaning data and describing its contents also qualifies. Reports trends, worrisome outliers and data quality problems. Do not use for building or scheduling production pipelines, explaining ETL concepts, debugging data code, training predictive models, only cleaning or converting a format with no interpretation, or answering one narrow question such as a single chart or lookup.

   Keep it on one line and confirm the validator accepts its length. This is a reasoned change, not a proven cure.

2. **REQUIRED. `skills/etl/scripts/etl.py`, `json_rows` and `extract`: fix JSON shapes that still load wrongly with exit 0.**
   - **Columnar data beside an empty error list.** `{"a":[1,2],"b":[3,4],"errors":[]}` becomes one row, because `lists` counts `errors` but `data_keys` does not. A real `message` column causes the same result. Ignore `error`, `errors` and `message` only when their value is empty or null, and compute both lists from the remaining keys.
   - **Nested columnar data**, such as `{"hourly":{"time":[...],"temp":[...]}}`, a common API layout. It becomes one row, and `--records hourly` does not help because a dict target is flattened. Move the column check into a helper. Use it on a `--records` target that is a dict, and on nested dicts within 3 levels when there is no list of objects. Return the real path.
   - **Nested empty results**, such as `{"data":{"items":[]}}`, become one row. Apply the existing empty-list check to nested dicts within 3 levels, still with exit 4.
   - **Partial errors.** When records are found but top-level `error` or `errors` is non-empty, the error is now dropped without a trace. Set `possibly_incomplete` with a reason, for files and URLs.
   - **Paging.** Do not copy a placeholder path that starts with `(` into `args.records`; page 2 then fails.

3. **REQUIRED. `skills/etl/scripts/etl.py`, `analyze`: close the remaining silent skips.** Each of these can be reported as "None" when nothing was tested.
   - **Zero spread around a baseline.** If a series is an exact line apart from one spike, every scale is 0 and the code hits `continue` with no entry, so the spike is lost. Base the 90% check on the deviations `d`, not on the raw values: if at least 90% of `d` is 0, list the deviating rows as `rare_values`; otherwise add `<column>: no measurable spread, so outliers were not scored` to `limits`. Add nothing for a constant column.
   - **Zero-spread groups.** With `grouped_by`, a level whose scale is 0 gets score 0 for every row, however extreme. Apply the same rule per level.
   - **Rounding noise.** Before computing any scale, set deviations smaller than 1e-9 times the column's largest absolute value to 0.
   - **Numeric columns treated as sensitive.** A count such as `emails_sent` matches the sensitive-name pattern and is dropped from all tests. Keep the masking, but add `<column>: treated as sensitive, so it was not analyzed` to `limits`.

4. **REQUIRED. `skills/etl/SKILL.md`: replace vague instructions.**
   - Section 4, after "Every number must come from...": add "For a typical range, quote `p25` to `p75` exactly as given, or query `clean.csv`. Do not widen or estimate a range."
   - Section 4: add "Treat `rare_values` under `quality` as outlier candidates."
   - Section 3, last bullet: replace "or a trend might differ by category" with "or a trend is reported and a category column has 2 to 20 levels".
   - Section 2: change the exit 1 rule to "Exit 1 means an unexpected error: if the source is real data, convert it to CSV once, as for exit 3."
   - Section 5: add "important data quality problems" to the list of chat contents.

5. **OPTIONAL. Small cleanups.**
   - `etl.py`, `analyze`: compute `ts_style(cl[tcol])` once before the outlier loop. It now rescans the column for every flagged row.
   - `SKILL.md` section 5, **Data** line: add "omit the zone when the data has dates only".
   - `SKILL.md` section 2: say the throwaway conversion script goes in a temporary folder.

Not a skill defect: `.xlsx` reading, 429 retry, cross-host redirect and Link-header paging are still untested.

**For the next test pass:** rerun B1 to B4, and run each JSON shape in fix 2 and each case in fix 3 before and after the change. Check that the four no-fire cases still hold, since fix 1 widens the trigger wording.

## 4. What's good (do not break)

- B1 to B3 statistics are exact, leading zeros survive, the key does not leak, and time zones are now honest.
- Error objects, HTML, invalid JSON and binary files fail loudly. Keep the exclusions in the description and the two-file structure.
