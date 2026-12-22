# Trigger repeats (loop 3, diagnostic only)

The official result is trigger-results.md: one run per case on Haiku, 8 of 8 passed.
These extra runs were made afterwards to measure noise.

| cases | expected | Haiku | Sonnet |
|---|---|---|---|
| T1, T2 | fire | fired 5/5 each | not run |
| T3, T4 | fire | fired 5/5 each | fired 3/3 each |
| T5, T6, T8 | not fire | fired 0/5 each | not run |
| T7 | not fire | fired 0/5 | fired 0/3 |
