# Grade: etl

**A: Polished**, 93/100. Verdict **SHIP**. Value 24/30 (strong).

| Quality part | points | evidence |
|---|---|---|
| Saved edge suite | 35.0/35 | 52/52 |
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
| G4 edge suite passes and is complete | pass |
| G5 all behavior tests pass | pass |

| Value | score | evidence |
|---|---|---|
| Usefulness | 4/5 | Making sense of an export is a regular task. The script prevents expensive mistakes: probe L01 removed an 'Average' row (revenue sum 1450, not 1595), N09 refused to add $ and EUR values ('values use more than one currency, so the column was not read as numbers'). It saves minutes to an hour per file, not hours every day, so 4. |
| Lift over plain Claude | 5/5 | Exact computation and checks that unprompted Claude can't do reliably: B02 counted all 12 planted spikes in 300 rows (outliers_total {'load': 12}), N02/N03 read French '1 234,56' and Swiss 1'234.50 to the exact sum 15135.0, F10 read epoch-ms GeoJSON times as 2024-05-01 00:00 UTC. |
| Creativity | 3/5 | A fresh angle on a known task: one call gives a fixed snapshot with disclosures ('cleaning', 'limits', 'possibly_incomplete'). Trend, outlier and quality reports are a familiar framing, so 3. |
| Ingenuity | 4/5 | Non-obvious methods remove whole classes of failure: total rows are confirmed against column sums (K04 'Average Joe's,17' kept with the note 'its numbers do not match the sums or means of the rows above'), the decimal mark is inferred per column, and layouts are brought to a standard form. These are still heuristics, with gaps: EV2 'FY2015' values are not read, EV4 a stray quote loses 29 rows silently. So not 5. |
| Breadth | 4/5 | 52 of 56 fresh probes passed across Markdown, pipe, UTF-16, JSONL, column-list, keyed and GeoJSON JSON, xlsx, ISO weeks, compact, epoch, AM/PM, RFC 2822 and offset dates. It misses some common variants: a pandas printout with an index column (EV1, exit 3) and FY-prefixed years (EV2). |
| Ease of use | 4/5 | Fires on vague requests (trigger-results.md 8/8, V1 'anything i should worry about?' passes) and output is ready to use. It needs pandas and numpy, and openpyxl for .xlsx ('Do not install without a yes', SKILL.md section 1), so 4. |
