#!/usr/bin/env python3
"""Trigger-test a skill by running each prompt in a fresh headless Claude session.

Usage: python3 scripts/test_triggers.py <name> [--model haiku] [--jobs 4] [--timeout 120]

Reads runs/<name>/triggers.json: [{"id": "T1", "prompt": "...", "should_trigger": true}, ...]
Writes runs/<name>/trigger-results.md.

The session sees only the prompt, never the expected answer. Only the Skill tool
is available, so a prompt can't change files or run commands.
Exit code 0 = all passed, 1 = a trigger test failed, 2 = tests could not be run.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def die(msg):
    print(f"ERROR {msg}", file=sys.stderr)
    sys.exit(2)


def load_cases(path):
    try:
        cases = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        die(f"cannot read {path}: {e}")
    if not isinstance(cases, list) or not cases:
        die(f"{path} must be a non-empty JSON list")
    for c in cases:
        if not (isinstance(c, dict) and c.get("id") and isinstance(c.get("prompt"), str)
                and c["prompt"].strip() and isinstance(c.get("should_trigger"), bool)):
            die(f"each case needs id, prompt and a true/false should_trigger: {c}")
    return cases


def run_case(claude, name, prompt, cwd, args):
    """Return (fired, error). fired is None when the session didn't complete."""
    cmd = [claude, "-p", "--model", args.model, "--output-format", "stream-json",
           "--verbose", "--no-session-persistence", "--setting-sources", "project",
           "--strict-mcp-config", "--tools", "Skill", "--allowedTools", "Skill"]
    try:
        proc = subprocess.run(cmd, input=prompt, cwd=cwd, capture_output=True,
                              text=True, encoding="utf-8", timeout=args.timeout)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {args.timeout}s"
    except OSError as e:
        return None, str(e)

    available = fired = finished = False
    error = ""
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            available = name in event.get("skills", [])
        elif kind == "assistant":
            for block in event["message"]["content"]:
                if block.get("type") == "tool_use" and block.get("name") == "Skill":
                    fired = fired or block["input"].get("skill") == name
        elif kind == "result":
            finished = not event.get("is_error")
            error = str(event.get("result") or event.get("subtype"))
    if not finished:
        return None, error or proc.stderr.strip() or f"claude exited {proc.returncode}"
    if not available:
        return None, "skill was not loaded into the session"
    return fired, ""


def main():
    ap = argparse.ArgumentParser(description="Trigger-test a skill in real sessions.")
    ap.add_argument("name")
    ap.add_argument("--model", default="haiku")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args()

    skill = ROOT / "skills" / args.name
    if not (skill / "SKILL.md").is_file():
        die(f"missing {skill / 'SKILL.md'}")
    run_dir = ROOT / "runs" / args.name
    cases = load_cases(run_dir / "triggers.json")
    claude = shutil.which("claude")
    if not claude:
        die("the 'claude' CLI is not on PATH")

    with tempfile.TemporaryDirectory(prefix="skill-triggers-", ignore_cleanup_errors=True) as tmp:
        shutil.copytree(skill, Path(tmp) / ".claude" / "skills" / args.name)
        # Own git root, so skills from an enclosing repo aren't picked up.
        subprocess.run(["git", "init", "-q", tmp], check=True)
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            results = list(pool.map(
                lambda c: run_case(claude, args.name, c["prompt"], tmp, args), cases))

    rows, counts = [], {"PASS": 0, "FAIL": 0, "ERROR": 0}
    for case, (fired, error) in zip(cases, results):
        if fired is None:
            status = "ERROR"
        else:
            status = "PASS" if fired == case["should_trigger"] else "FAIL"
        counts[status] += 1
        cells = [case["id"], case["prompt"],
                 "fire" if case["should_trigger"] else "not fire",
                 "-" if fired is None else "fired" if fired else "did not fire",
                 status, error]
        rows.append("| " + " | ".join(
            " ".join(str(c).split()).replace("|", "\\|") for c in cells) + " |")

    summary = f"{counts['PASS']} passed, {counts['FAIL']} failed, {counts['ERROR']} errors"
    out = run_dir / "trigger-results.md"
    out.write_text("\n".join([
        f"# Trigger results: {args.name}", "", f"Model: {args.model}. {summary}.", "",
        "| id | prompt | expected | actual | result | notes |",
        "|---|---|---|---|---|---|", *rows, ""]), encoding="utf-8")
    print(f"{summary} -> {out}")
    sys.exit(2 if counts["ERROR"] else 1 if counts["FAIL"] else 0)


if __name__ == "__main__":
    main()
