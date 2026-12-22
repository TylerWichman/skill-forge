# Skill evaluation rubric

Every skill gets two results on the same scale:

1. **Quality grade** (A–D, plus a score /100): is it correct, complete and polished? This decides SHIP.
2. **Value profile** (six ratings, 1–5 each, /30): how useful, original and clever is it? This compares skills. It never decides SHIP.

`scripts/score_skill.py <name>` does all the arithmetic and gate checks. The evaluator supplies only the judgment inputs in `runs/<name>/scores.json`. The same evidence always gives the same grade.

## Quality score (100)

| Part | Points | Source |
|---|---|---|
| Saved edge suite | 35 × share passed | `edge-report.md` (`scripts/run_edges.py`) |
| Behavior tests | 15 × share passed | `test-report.md` (tester) |
| Trigger tests | 15 × share passed | `trigger-results.md` (real sessions) |
| Fresh probes | 15 × share passed | the evaluator's new probes this round |
| Clarity | 10 − 2 per real confusion, minimum 0 | the tester's Confusions section, minus any the evaluator shows are not real |
| Error handling | 5 / 3 / 0 | 5: every bad input gives a clear message or a disclosure. 3: one crash or unclear error. 0: several, or a traceback on ordinary input |
| Economy | 5 / 3 / 0 | 5: no dead code, duplication or filler. 3: some. 0: a lot, or SKILL.md over ~500 lines with nothing moved to references/ |

Only fresh probes can vary between two scorings of an unchanged skill, and they are worth 15 points. Every fresh probe the skill fails is added to the saved edge suite, so the next round counts it there.

## Gates

- **G1:** `validate_skill.py` passes and every script in the manifest runs.
- **G2:** every trigger test passes.
- **G3:** no open major defect.
- **G4:** the saved edge suite fully passes, and it covers every category below with at least 20 cases (40 if the plan says the skill takes broad input).
- **G5:** every behavior test passes.

## Grade

| Grade | Meaning | Needs | Verdict |
|---|---|---|---|
| **A: Polished** | Complete and reliable. Nothing known wrong. | score ≥ 90 and all gates | SHIP |
| **B: Solid** | Works, no known silent errors. Some rough edges, listed. | score ≥ 80, G1–G3 | SHIP |
| **C: Needs work** | Usable with care, or has a known silent error. | score ≥ 60 and G1 | ITERATE |
| **D: Broken** | Fails basic use. | anything else | ITERATE |

On loop 3, a C or D becomes STOP. A loop of 0 (standalone re-evaluation) never stops.

## Defect severity

- **Major**: on ordinary input, the skill gives a wrong or incomplete result without saying so. Output that states something false counts as silent. Ordinary means anything on the plan's supported-inputs list, plus input a typical user of this skill could plausibly supply.
- **Moderate**: the result is wrong or missing but the skill says so, or it's silent but only on unusual input.
- **Minor**: wording, cosmetics, or rare cases with little effect.

A defect is `confirmed` only when it is reproduced by running it. Each confirmed major or moderate defect must be added as a case in `edge-cases.json`, so it fails until fixed and stays tested after. Untestable suspected majors count as major; say why.

## Edge-case categories (G4)

Every suite has at least one case in each, tagged with `category`:

| Category | What it tests |
|---|---|
| `intended` | the main job, done right, with the exact right answer known |
| `vague-request` | a loose, everyday request that should still produce the right result |
| `empty-minimal` | empty, one-item or near-empty input |
| `malformed` | broken, truncated or wrongly encoded input: a clear error or disclosure, never a silent guess |
| `boundary` | limits, thresholds, zero, negative, very large values |
| `format-variants` | the same content written the different ways real users write it |
| `equivalence` | two equivalent inputs that must give the same answer (`same_as`) |
| `lookalike` | input that resembles a trigger for wrong behavior (a name containing a keyword, a value that looks like a date) |
| `scale` | the largest input the skill claims to handle, within its time limit |
| `out-of-scope` | something the skill must refuse, hand back or disclose |

A category may be marked not applicable only with a one-line reason in the case's `why`, as a case with `"expect": [{"exit": 0}]` and `"run": "{python} -c 0"`.

## Value profile (1–5 each)

Give the highest level the skill fully meets, and quote the evidence: a file line, a test result or a probe. Levels 2 and 4 sit between the described ones.

| Criterion | 1 | 3 | 5 |
|---|---|---|---|
| **Usefulness** | rare need, trivial saving | a regular task, saves minutes | a frequent task, saves an hour or more, or prevents costly mistakes |
| **Lift over plain Claude** | Claude does as well without it | clearly more consistent or complete than unprompted Claude | does what plain Claude reliably can't (exact computation, domain checks, fixed formats) |
| **Creativity** | a generic wrapper around a common instruction | a fresh angle on a known task | a new idea or framing users wouldn't think to ask for |
| **Ingenuity** | brute force, or no real solution to the hard part | a sound, well-chosen standard technique | a non-obvious method that removes a whole class of failures |
| **Breadth** | one narrow input shape | the common variants | the wide range of real-world input, without configuration |
| **Ease of use** | needs setup or exact wording | works from normal requests after brief setup | fires on vague requests, needs no setup, output is ready to use |

Value total /30: 25+ exceptional, 19–24 strong, 13–18 ordinary, 12 or less weak.
