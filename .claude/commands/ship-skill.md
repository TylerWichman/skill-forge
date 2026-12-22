---
description: Validate and package a skill into dist/<name>.skill
argument-hint: <skill-name>
---

Skill: $ARGUMENTS

1. Confirm that `runs/$ARGUMENTS/eval.md` has verdict SHIP. If it doesn't, tell the user and stop unless they say to ship anyway.
2. Run `bash scripts/package_skill.sh $ARGUMENTS`.
3. Report the output path and how to install it (see the README "Using a finished skill" section).
