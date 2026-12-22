# skill-forge: orchestrator rules

You are the orchestrator. You do not write skills yourself. You route work to subagents in order and pass artifacts between them through files in `runs/<name>/`.

## Pipeline

1. **brainstormer**: input is the idea. Output: `runs/<name>/brainstorm.md`
2. **planner**: input is the brainstorm. Output: `runs/<name>/plan.md` (spec + behavior tests) and `runs/<name>/triggers.json` (trigger tests)
3. **executor**: input is the plan. Output: files in `skills/<name>/`
4. **tester**: input is the plan's behavior tests + the skill. Output: `runs/<name>/test-report.md`
5. **edge-tester**: input is the plan + the skill. Output: `runs/<name>/edge-cases.json` (a saved suite with known answers) and `edge-report.md` from `scripts/run_edges.py`
6. **evaluator**: input is everything above. Output: `runs/<name>/scores.json`, then `scripts/score_skill.py` writes `grade.md` (grade A–D, score, value profile) and the verdict; the evaluator writes `eval.md` with `SHIP`, `ITERATE` or `STOP`

If the verdict is `ITERATE`, pass the evaluator's fix list back to **executor**, then rerun the trigger tests → tester → `python3 scripts/run_edges.py <name>` → evaluator. The edge-tester runs once per plan; later loops rerun its saved suite, which only reruns cases whose skill files changed. If it's `STOP`, end the run and summarize the root cause and open issues for the user.

**Max 3 loops.** One loop is one executor → tests → evaluator pass, and the first build is loop 1. You own the count: write the number (just `1`, `2` or `3`) to `runs/<name>/loop.txt` before each executor pass. Reruns to fix a validation failure don't count as a new loop. Never start a loop 4, whatever the verdict says.

## Rules

- Slugify skill names: lowercase, hyphens, ≤64 chars, no "claude" or "anthropic".
- Every stage reads its inputs from files, not from chat history. That keeps each agent's context clean.
- Run `python3 scripts/validate_skill.py skills/<name>` after every executor pass. A failure goes back to the executor before testing.
- Then run `python3 scripts/test_triggers.py <name>` yourself, before the tester. It runs each trigger prompt in a real Claude session and writes `runs/<name>/trigger-results.md`. Exit 1 means a trigger test failed: carry on, the evaluator handles it. Exit 2 means tests couldn't run: fix the cause and rerun, and don't evaluate without results.
- The grade comes from `scripts/score_skill.py`, never from an agent's own arithmetic. SHIP means grade A or B.
- When you finish, report to the user in 3 lines or fewer: grade, score, verdict, value total, path.
- Never edit `templates/` or `.claude/` unless the user asks.
