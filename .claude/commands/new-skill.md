---
description: Build a new skill through the full brainstorm → plan → execute → test → evaluate pipeline
argument-hint: <skill idea>
---

Build a new skill from this idea: $ARGUMENTS

1. Choose a slug for the skill name and create `runs/<name>/`.
2. Use the **brainstormer** subagent → `runs/<name>/brainstorm.md`.
3. If the brainstorm has open questions that block the design, ask the user (at most 3 questions) before you continue.
4. Use the **planner** subagent → `runs/<name>/plan.md` and `runs/<name>/triggers.json`.
5. Write `1` to `runs/<name>/loop.txt`, then use the **executor** subagent → `skills/<name>/`.
6. Validate, then run `python3 scripts/test_triggers.py <name>` → `runs/<name>/trigger-results.md`.
7. Use the **tester** subagent → `runs/<name>/test-report.md`.
8. Use the **edge-tester** subagent → `runs/<name>/edge-cases.json` and `edge-report.md`.
9. Use the **evaluator** subagent → `runs/<name>/eval.md` and `grade.md`.
10. On ITERATE, loop through executor → trigger tests → tester → `python3 scripts/run_edges.py <name>` → evaluator (the saved suite reruns; no edge-tester needed), up to 3 loops total, updating `loop.txt` as CLAUDE.md describes. On STOP, end the run.
11. Report the grade, score, verdict, value total and the skill path.
