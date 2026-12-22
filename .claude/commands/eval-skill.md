---
description: Re-test and re-score a skill without changing it
argument-hint: <skill-name>
---

Skill: $ARGUMENTS

1. Run `python3 scripts/validate_skill.py skills/$ARGUMENTS`.
2. Run `python3 scripts/test_triggers.py $ARGUMENTS` → `runs/$ARGUMENTS/trigger-results.md`.
3. Use the **tester** subagent → `runs/$ARGUMENTS/test-report.md`.
4. If `runs/$ARGUMENTS/edge-cases.json` is missing, use the **edge-tester** subagent to write it. Otherwise run `python3 scripts/run_edges.py $ARGUMENTS`.
5. Write `0` to `runs/$ARGUMENTS/loop.txt` (standalone re-evaluation), then use the **evaluator** subagent → `runs/$ARGUMENTS/eval.md`.
6. Report the grade, score, verdict and value total. Don't modify the skill.
