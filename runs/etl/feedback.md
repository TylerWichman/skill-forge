# Feedback

## 2026-12-21
User: "fix the gaps please", meaning the known gaps in the 87/100 version (runs/etl/v87-eval.md, saved skill in runs/etl/v87-skill/).

Reproduced by running the script:
1. Partial API data passes as complete: `{"data":[20 rows],"meta":{"total":500}}`, `{"data":[...],"page":1,"total_pages":9}` and `{"info":{"count":500,"next":URL},"results":[...]}` saved as JSON files all give possibly_incomplete false. (A complete file with meta.total 20 must stay false.)
2. `phone_calls` and `sku_count` get role identifier: no statistics, no limits entry, a 900 spike among ~50s missed. Real phone and sku columns must stay as they are.
3. Month labels `Jan-25` ... are read as year 0001 (0001-01-25), silently, giving a wrong trend.
4. `fiscal_year` (first column, consecutive years) becomes an identifier and `2023-Q1` stays text, so trends are not tested.
5. After a duplicate is removed, an outlier's `row` is the raw row number, so it doesn't match the position in clean.csv. rare_values gives rows without values.
6. Excel works (.xlsx tested in an isolated environment with openpyxl). A two-sheet workbook loads the first sheet with nothing in `limits`; check whether the ignored sheet is disclosed anywhere, and disclose it if not.
Also in scope if small: the SKILL.md gaps in v87-eval.md section 6 item 6, and the two new rare-case regressions (items 7 and 8).
Script length is not a concern to the user; don't trade correctness for fewer lines.

## 2026-12-21, second part
User: "its very important that these gaps are dealt with these are major gaps and the grading system should be reassessed if you gave this an 87"

A blind regrade under the new rubric found 15 major, 7 moderate and 1 minor defect: runs/etl/v87-blind-regrade.md (its probe table has the reproducing inputs). All major defects must be fixed; moderate ones too unless there is a stated reason not to. An unfixable case must be disclosed in `limits`, never silent, and output must not state something false such as "no time column" when a date-like column was not parsed.
