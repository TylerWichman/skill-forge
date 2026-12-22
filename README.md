# skill-forge

A Claude Code playground for building Agent Skills with a multi-model agent pipeline.

```
idea ──► brainstormer (Opus) ──► planner (Opus) ──► executor (Sonnet) ──► tester (Haiku) ──► edge-tester (Sonnet) ──► evaluator (Opus)
                                                        ▲                                        │
                                                        └──────────── fix list (max 3 loops) ◄───┘
```

| Stage | Agent | Model | Why this model |
|---|---|---|---|
| Brainstorm | `brainstormer` | Opus | Divergent thinking, edge cases, trigger phrasing |
| Plan | `planner` | Opus | Picks one direction, writes a spec + test cases |
| Execute | `executor` | Sonnet | Fast, reliable file writing against a spec |
| Test | `tester` | Haiku | Cheap; follows instructions literally, so gaps show up |
| Edge cases | `edge-tester` | Sonnet | Writes a saved suite of edge cases with known answers; `scripts/run_edges.py` reruns it for free |
| Evaluate | `evaluator` | Opus | Runs its own probe inputs, judges against the rubric, decides ship vs. iterate |

Before the tester runs, `scripts/test_triggers.py` sends each trigger prompt to a fresh headless Claude session (Haiku by default, change it with `--model`) and records whether the skill really loaded. These sessions count toward your Claude usage.

There's no orchestration code. Claude Code runs the pipeline through subagents (`.claude/agents/`) and slash commands (`.claude/commands/`).

## Setup

```bash
git clone <your-repo-url> skill-forge && cd skill-forge
claude
```

## Use

| Command | What it does |
|---|---|
| `/new-skill <idea>` | Runs the full pipeline and builds a new skill in `skills/<name>/` |
| `/iterate-skill <name> <feedback>` | Re-plans, edits, tests and evaluates an existing skill |
| `/eval-skill <name>` | Runs only test + evaluate on a skill |
| `/ship-skill <name>` | Validates and packages it to `dist/<name>.skill` |

Every run writes its artifacts to `runs/<name>/`: `brainstorm.md`, `plan.md`, `triggers.json`, `loop.txt`, `trigger-results.md`, `test-report.md`, `edge-cases.json`, `edge-report.md`, `scores.json`, `grade.md`, `eval.md`. `runs/scoreboard.md` lists every graded skill on the same rubric.

**Grades** (`templates/eval-rubric.md`, computed by `scripts/score_skill.py`): A Polished, B Solid (both ship), C Needs work, D Broken. Each skill also gets a value profile /30: usefulness, lift over plain Claude, creativity, ingenuity, breadth and ease of use. You can see why each decision was made.

## Layout

```
.claude/agents/      one subagent per stage (model set in frontmatter)
.claude/commands/    pipeline slash commands
skills/<name>/       skills being built (SKILL.md + optional scripts/, references/)
runs/<name>/         pipeline artifacts per skill
templates/           SKILL.md template + evaluation rubric
scripts/             validate_skill.py, test_triggers.py, run_edges.py, score_skill.py, package_skill.sh
```

## Using a finished skill

- **Claude Code:** copy `skills/<name>/` into `~/.claude/skills/` (personal) or a project's `.claude/skills/`.
- **Claude app:** upload `dist/<name>.skill`.

## Swapping models

Edit the `model:` line in any `.claude/agents/*.md` file (`opus`, `sonnet`, `haiku`, or `inherit`).
