# Edge-case results: etl

52 passed, 0 failed, 0 errors, 47 run now.

By category: boundary 5/5, empty-minimal 5/5, equivalence 5/5, format-variants 9/9, intended 4/4, lookalike 12/12, malformed 6/6, out-of-scope 2/2, scale 2/2, vague-request 2/2

| id | category | kind | result | what it checks | notes |
|---|---|---|---|---|---|
| I1 | intended | run | PASS | rising daily series with one spike |  |
| I2 | intended | run | PASS | weekend visits double weekday (5=Sat, 6=Sun; fixed: checked wrong field) |  |
| I3 | intended | run | PASS | bottom Total row removed, sum exact |  |
| V1 | vague-request | prompt | PASS | loose ask finds the spike |  |
| V2 | vague-request | prompt | PASS | loose ask on EU-format file sees decline |  |
| E1 | empty-minimal | run | PASS | header only: clear message |  |
| E2 | empty-minimal | run | PASS | zero-byte file: clear message |  |
| E3 | empty-minimal | run | PASS | single data row kept |  |
| E4 | empty-minimal | run | PASS | two rows, no tests claimed |  |
| M1 | malformed | run | PASS | ragged rows: clear error naming the problem (fixed: exit 3 with a clear message is right) |  |
| M2 | malformed | run | PASS | latin-1 bytes read, not mangled |  |
| M3 | malformed | run | PASS | truncated JSON: clear error |  |
| M4 | malformed | run | PASS (cached) | quoted field with newline and comma |  |
| M5 | malformed | run | PASS | n/a, dash and blank are missing values |  |
| B1 | boundary | run | PASS | 3 rows: descriptive only, disclosed |  |
| B2 | boundary | run | PASS | all-zero column: no outliers |  |
| B3 | boundary | run | PASS | negative values, falling trend |  |
| B4 | boundary | run | PASS | 13-digit amounts kept exact |  |
| B5 | boundary | run | PASS | leap day counted, no gap |  |
| F1 | format-variants | run | PASS | semicolon + decimal comma |  |
| F2 | format-variants | run | PASS | dollar and thousands separators |  |
| F3 | format-variants | run | PASS | accounting negatives in parentheses |  |
| F4 | format-variants | run | PASS | day-first dates inferred |  |
| F5 | format-variants | run | PASS | Mon YYYY monthly periods |  |
| F6 | format-variants | run | PASS | JSON records |  |
| Q1 | equivalence | run | PASS | TSV same as CSV |  |
| Q2 | equivalence | run | PASS | shuffled rows same answer |  |
| Q3 | equivalence | run | PASS | 'Mar 11, 2024' dates same answer |  |
| Q4 | equivalence | run | PASS | JSON same as CSV |  |
| L1 | lookalike | run | PASS | 'Total Wine'/'Sum Dental' are data |  |
| L2 | lookalike | run | PASS | 'Combined Arms' kept, real Total removed |  |
| L3 | lookalike | run | PASS | SKU '2024-01' is not the date column |  |
| L4 | lookalike | run | PASS | top Total + Combined Arms rows |  |
| L5 | lookalike | run | PASS | group subtotals around Combined Arms |  |
| L6 | lookalike | run | PASS | subtotal label in last column |  |
| L7 | lookalike | run | PASS | 'Combined' subtotals; Total Wellness data in group |  |
| L8 | lookalike | run | PASS | top TOTAL over labelled subtotals |  |
| L9 | lookalike | run | PASS | 'West Total' with lookalike rows in its group |  |
| L10 | lookalike | run | PASS | top 'All items' over blank subtotals |  |
| S1 | scale | run | PASS | 100,000 rows of 5-minute data |  |
| S2 | scale | run | PASS | 150 columns x 2,000 rows: runs, discloses the 60-column detail limit (fixed: disclosure is correct) |  |
| O1 | out-of-scope | run | PASS | prose, not a table: clear message |  |
| O2 | out-of-scope | run | PASS | image file: clear message |  |
| W1 | format-variants | run | PASS | 428 saved vague and messy cases |  |
| W2 | equivalence | run | PASS | 20 scenarios x many layouts agree |  |
| W3 | intended | run | PASS | 175 grader probe files, no new failures |  |
| W4 | lookalike | run | PASS | random messy tables, seeds 1-200 |  |
| W5 | lookalike | run | PASS | random messy tables, seeds 201-400 |  |
| EV1 | format-variants | run | PASS (cached) | pandas print output with an unnamed index column (2+ space aligned): read all 40 rows |  |
| EV2 | format-variants | run | PASS (cached) | FY2015..FY2024 values under 'Fiscal Year' are a yearly time axis |  |
| EV3 | empty-minimal | run | PASS (cached) | header plus rows of only commas: no records, exit 4 (not 2 blank 'duplicate' data rows) |  |
| EV4 | malformed | run | PASS (cached) | unterminated quote on row 11 swallows the rest of the file: clear error naming the quote, not 11 rows reported silently |  |
