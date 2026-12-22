#!/usr/bin/env python3
"""Compute a skill's grade from its evidence files (rubric: templates/eval-rubric.md).

Usage: python3 scripts/score_skill.py <name>

Reads runs/<name>/: trigger-results.md, test-report.md, edge-report.md, edge-cases.json,
plan.md, loop.txt and scores.json (the evaluator's judgment inputs):
  {"probes": {"passed": 28, "total": 30}, "confusions": 1, "error_handling": 5, "economy": 3,
   "majors": ["short description", ...], "scripts_run": true,
   "value": {"usefulness": {"score": 4, "evidence": "..."}, "lift": {...}, "creativity": {...},
             "ingenuity": {...}, "breadth": {...}, "ease": {...}}}
Prints the grade and writes runs/<name>/grade.md; appends a row to runs/scoreboard.md.
Exit 0 = SHIP, 1 = ITERATE or STOP, 2 = evidence missing.
"""
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATEGORIES = ["intended", "vague-request", "empty-minimal", "malformed", "boundary",
              "format-variants", "equivalence", "lookalike", "scale", "out-of-scope"]
VALUE = [("usefulness", "Usefulness"), ("lift", "Lift over plain Claude"), ("creativity", "Creativity"),
         ("ingenuity", "Ingenuity"), ("breadth", "Breadth"), ("ease", "Ease of use")]


def die(msg):
    print(f"ERROR {msg}", file=sys.stderr)
    sys.exit(2)


def counts(path):
    """(passed, total) from the first 'N passed, M failed[, K errors]' line."""
    if not path.exists():
        die(f"missing {path}")
    m = re.search(r"(\d+) passed, (\d+) failed(?:, (\d+) errors?)?", path.read_text(encoding="utf-8"))
    if not m:
        die(f"{path} has no 'N passed, M failed' line")
    p, f, e = int(m[1]), int(m[2]), int(m[3] or 0)
    return p, p + f + e


def share(pt):
    return pt[0] / pt[1] if pt[1] else 0.0


def main():
    if len(sys.argv) != 2:
        die("usage: score_skill.py <name>")
    name = sys.argv[1]
    run = ROOT / "runs" / name
    try:
        s = json.loads((run / "scores.json").read_text(encoding="utf-8"))
        probes = (int(s["probes"]["passed"]), int(s["probes"]["total"]))
        confusions, err, econ = int(s["confusions"]), int(s["error_handling"]), int(s["economy"])
        majors, scripts_run = list(s.get("majors", [])), bool(s.get("scripts_run", True))
        value = {k: s["value"][k] for k, _ in VALUE}
        assert err in (0, 3, 5) and econ in (0, 3, 5) and probes[1] > 0
        assert all(1 <= int(v["score"]) <= 5 and v.get("evidence") for v in value.values())
    except (OSError, ValueError, KeyError, TypeError, AssertionError) as e:
        die(f"runs/{name}/scores.json is missing or malformed ({type(e).__name__} {e}); see this file's docstring")

    edge, tests, trig = counts(run / "edge-report.md"), counts(run / "test-report.md"), counts(run / "trigger-results.md")
    cases = json.loads((run / "edge-cases.json").read_text(encoding="utf-8"))
    have = {c.get("category") for c in cases}
    missing = [c for c in CATEGORIES if c not in have]
    plan = (run / "plan.md").read_text(encoding="utf-8") if (run / "plan.md").exists() else ""
    broad = bool(re.search(r"broad input:\s*yes", plan, re.I))
    need = 40 if broad else 20
    loop = (run / "loop.txt").read_text().strip() if (run / "loop.txt").exists() else "0"
    valid = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_skill.py"),
                            str(ROOT / "skills" / name)], capture_output=True).returncode == 0

    parts = [("Saved edge suite", 35 * share(edge), 35, f"{edge[0]}/{edge[1]}"),
             ("Behavior tests", 15 * share(tests), 15, f"{tests[0]}/{tests[1]}"),
             ("Trigger tests", 15 * share(trig), 15, f"{trig[0]}/{trig[1]}"),
             ("Fresh probes", 15 * share(probes), 15, f"{probes[0]}/{probes[1]}"),
             ("Clarity", max(0, 10 - 2 * confusions), 10, f"{confusions} confusions"),
             ("Error handling", err, 5, ""), ("Economy", econ, 5, "")]
    score = round(sum(p[1] for p in parts))
    gates = [("G1 validates and scripts run", valid and scripts_run),
             ("G2 all trigger tests pass", trig[0] == trig[1]),
             ("G3 no open major defect", not majors),
             ("G4 edge suite passes and is complete",
              edge[0] == edge[1] and not missing and len(cases) >= need),
             ("G5 all behavior tests pass", tests[0] == tests[1])]
    ok = dict(gates)
    g = [v for _, v in gates]
    if score >= 90 and all(g):
        grade = "A: Polished"
    elif score >= 80 and all(g[:3]):
        grade = "B: Solid"
    elif score >= 60 and g[0]:
        grade = "C: Needs work"
    else:
        grade = "D: Broken"
    verdict = "SHIP" if grade[0] in "AB" else "STOP" if loop == "3" else "ITERATE"
    vtotal = sum(int(v["score"]) for v in value.values())
    band = "exceptional" if vtotal >= 25 else "strong" if vtotal >= 19 else "ordinary" if vtotal >= 13 else "weak"

    lines = [f"# Grade: {name}", "", f"**{grade}**, {score}/100. Verdict **{verdict}**. "
             f"Value {vtotal}/30 ({band}).", "", "| Quality part | points | evidence |", "|---|---|---|"]
    lines += [f"| {n} | {p:.1f}/{m} | {e} |" for n, p, m, e in parts]
    lines += ["", "| Gate | result |", "|---|---|"]
    lines += [f"| {n} | {'pass' if v else 'FAIL'} |" for n, v in gates]
    if not ok["G4 edge suite passes and is complete"]:
        lines += ["", f"Edge suite: {len(cases)} cases (need {need}); missing categories: {', '.join(missing) or 'none'}."]
    if majors:
        lines += ["", "Open major defects:", *[f"- {m}" for m in majors]]
    lines += ["", "| Value | score | evidence |", "|---|---|---|"]
    lines += [f"| {label} | {int(value[k]['score'])}/5 | {' '.join(str(value[k]['evidence']).split())} |" for k, label in VALUE]
    (run / "grade.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    board = ROOT / "runs" / "scoreboard.md"
    if not board.exists():
        board.write_text("# Scoreboard\n\n| date | skill | grade | score | verdict | value /30 | "
                         + " | ".join(k for k, _ in VALUE) + " |\n|" + "---|" * 12 + "\n", encoding="utf-8")
    with board.open("a", encoding="utf-8") as f:
        f.write(f"| {datetime.date.today()} | {name} | {grade} | {score} | {verdict} | {vtotal} | "
                + " | ".join(str(int(value[k]["score"])) for k, _ in VALUE) + " |\n")
    print(f"{grade}, {score}/100, {verdict}; value {vtotal}/30 -> {run / 'grade.md'}")
    sys.exit(0 if verdict == "SHIP" else 1)


if __name__ == "__main__":
    main()
