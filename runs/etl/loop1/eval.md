# Evaluation: etl, loop 1

Basis: files read in full, including `scripts/etl.py`. I had no way to execute code, so script defects below come from tracing the source, not from runs.

## 1. Score

| Category | Points | Score | Why |
|---|---|---|---|
| Trigger precision | 25 | 12 | All 4 no-fire cases held, but only 2 of 4 should-fire cases fired (T3, T4 failed). |
| Task success | 25 | 21 | B1, B2, B4 hold. B3 is partial (see below). |
| Clarity | 20 | 13 | The `clean.csv` rule contradicts the checks that need it; two outlier label sets; exit codes 1 and 2 are not covered; no time zone guidance. |
| Economy | 15 | 11 | Two files and a 76-line SKILL.md are right. The script is about 1,130 lines against a plan target of about 500. |
| Robustness | 15 | 7 | Several kinds of non-data can be analyzed as data, and skipped tests are not disclosed. |
| **Total** | **100** | **64** | Bar is 80. |

### Do the tester's passes hold up?

- **B1: holds.** Every expected value matches.
- **B2: holds.** The tester broke the "do not load `clean.csv`" rule to check it. That is a fault in the rule, not in the result.
- **B3: partial, not a pass.** The plan expects the period in UTC. Neither `findings.json` nor the reply says UTC, and the reply says the zone is unlabeled. The underlying defect is wider: `clean.csv` appends `Z` to every timestamp, including zone-less local times (fix 4). The reply also gives normal latency as "50-55 ms", but the setup's normal values are 50 to 54, so 55 did not come from the findings or a command as SKILL.md requires. The tester missed this.
- **B4: holds.** It covers only HTML. A JSON error body returned with status 200 can get through (fix 2).

## 2. Verdict

**ITERATE**

64 is below 80, and two failed trigger tests are a hard fail on their own.

## 3. Fix list

1. **`skills/etl/SKILL.md`, frontmatter `description`: cover open-ended requests to interpret supplied data.**
   - State that the skill applies when the user supplies records and wants them explained in general terms, even if they never mention trends, outliers or a snapshot.
   - State that a request to tidy data and also describe its content qualifies; only tidying or converting with no interpretation is excluded.
   - State that it applies to small inline tables and JSON that could be read by eye, because the figures must be computed. Both misses were short inline data, so this is the likely cause, though not proven.
   - Move these conditions ahead of the exclusions. Keep all current exclusions, one line, valid unquoted YAML, within the validator's length limit. Write it in general terms; do not copy test prompts.

2. **`skills/etl/scripts/etl.py`: stop accepting non-data as data.**
   - `json_rows`: `{"errors": [{...}]}` is picked as the record list, and `{"errors": ["..."]}` is read as a column. Drop candidates whose first path segment is `error` or `errors`. If no candidate is left, run the error-message check before the dict-of-lists check. Let a dict of lists count as columns only if it has a key other than `error`, `errors`, `message`.
   - `json_rows`: `{"total": 0, "data": []}` becomes a one-row dataset. After the error check, if no candidate exists and a top-level `data`, `results`, `items`, `records`, `rows`, `features` or `entries` is an empty list, raise `EtlError` with code 4 saying the source returned no records.
   - `parse_payload`: invalid JSON falls through to the delimited-text parser. If the extension is `.json` or the content type contains `json`, and both the JSON and JSONL attempts fail, raise exit 3 with the parse error's line and column.
   - `decode`: binary files (Parquet, SQLite, zip) are decoded as cp1252 and can come out as a one-column table with exit 0. After the BOM checks, if the first 8,192 bytes contain a NUL byte, raise exit 3 naming an unsupported binary format. SKILL.md's conversion fallback depends on that exit.

3. **`skills/etl/scripts/etl.py`, `analyze`: disclose every skipped test.** The `len(ser) < 8` and `ok.sum() < 8` branches `continue` silently, so 7 usable values or 6 monthly periods get reported as "None" when nothing was tested.
   - Add to `limits`, once per column: `<column>: only N usable values, so outliers were not tested`.
   - Add to `limits`, once per series: `<series>: only N periods, so trends were not tested`.
   - In `SKILL.md` section 5, add "Not tested (too few values)" as an allowed entry under Trends and Outliers. In section 4, say that for an untested column Claude should check `min` and `max` against `median` in `stats` and mention an extreme value as untested.

4. **`skills/etl/scripts/etl.py`: correct time zones and partial periods.**
   - Have `parse_dates` report whether values were zoned or epoch (`UTC`), zone-less (`unspecified`) or both (`mixed`). Add `time.zone` to `findings.json`, null for date-only columns.
   - In `run`, write the `Z` suffix only for `UTC` columns. For `mixed`, omit it and add a `limits` entry.
   - In `SKILL.md`, have the template's **Data** line state the zone when times are present ("UTC" or "zone not stated in the source").
   - In `analyze`, exclude a first or last period only if the shortfall is more than 5% of the period's length. Today, quarterly data dated at quarter starts has a median gap near 91.5 days, so a final Q3 or Q4 (92 days) is dropped as partial. Yearly data ending in a leap year loses its last year the same way.

5. **`skills/etl/SKILL.md`: remove the contradictions the tester hit.**
   - Section 2: replace "Do not load `clean.csv` into context" with "Do not read all of `clean.csv`; query it with a short pandas command that prints at most 20 rows or an aggregate".
   - Section 2: define `SKILL_FOLDER` as the absolute path of the folder containing SKILL.md. Add: exit 2 means fix the option or ask for the missing variable; exit 1 means an unexpected error, so convert to CSV once as for exit 3.
   - Section 2: after any failed extraction, write no `report.md` and skip sections 3 to 5.
   - Section 5: use the exact labels "likely data error", "likely real", "unclear" in the template. Replace "give the same content in chat, shortened to about 15 lines" with "in chat, give the bottom line, trends, outliers and important limits in about 15 lines".

**Seen, not required this loop:**
- `analyze` calls `ts_style` on the whole time column for every flagged row, so a large heavy-tailed file could be very slow. Compute it once before the loop.
- With paging, `args.records` can be set to the placeholder `(single object)` or `(columns)`, which makes page 2 fail.
- `.xlsx`, 429 retry, cross-host redirect and Link-header paging remain untested, per the build log.

## 4. What's good (do not break)

- Trend and outlier results on B1 to B3 are exact, cleaning is logged, leading zeros survive, and the key and the injected instruction were both handled safely.
- The two-file structure, the clear HTML failure, and all four correct no-fire results should stay as they are.
