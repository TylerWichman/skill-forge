---
description: Improve an existing skill from feedback
argument-hint: <skill-name> <feedback>
---

Arguments: $ARGUMENTS. The first word is the skill name. The rest is the user's feedback.

1. Append the feedback to `runs/<name>/feedback.md` with today's date.
2. Use the **planner** subagent to revise `runs/<name>/plan.md` and `runs/<name>/triggers.json`. It should read the feedback, the last `eval.md`, and the current skill files. It should add or adjust test cases that cover the feedback.
3. Restart the count: write `1` to `runs/<name>/loop.txt`. Run **executor** → validate and trigger tests → **tester** → **edge-tester** (it adds cases for the feedback; later loops just rerun `python3 scripts/run_edges.py <name>`) → **evaluator**, up to 3 loops total on ITERATE, updating `loop.txt` as CLAUDE.md describes. On STOP, end the run.
4. Report what changed, the new grade, score, verdict and value total.
