---
name: example-commit-message
description: Write a git commit message from staged changes. Use when the user asks to write, draft, or suggest a commit message, or says "commit this" with changes staged.
---

# Commit message

Example skill showing the expected shape. Delete it once you've built your own.

## When to use
- "write a commit message", "what should I commit this as", "commit this"

## When NOT to use
- Writing PR descriptions or changelogs

## Steps
1. Run `git diff --staged`. If it's empty, tell the user nothing is staged and stop.
2. Pick one type: feat, fix, refactor, docs, test, chore.
3. Write a subject line: `type: imperative summary`, ≤ 50 chars, no period.
4. If the change touches more than one concern, add a body (wrapped at 72 chars) with one bullet per concern explaining *why*, not *what*.

## Output
The message in a code block, ready to paste into `git commit -F -`.

## Gotchas
- Don't list every file. The diff already shows that.
