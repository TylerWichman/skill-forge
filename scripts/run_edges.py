#!/usr/bin/env python3
"""Run a skill's saved edge-case suite: runs/<name>/edge-cases.json -> runs/<name>/edge-report.md

Usage: python3 scripts/run_edges.py <name> [--all] [--only ID,ID] [--model haiku] [--jobs 4]

Each case is one of:
  "run":    a shell command (free). Placeholders: {python} {skill} {root} {case}. Runs in the case folder.
  "prompt": a request typed into a real headless Claude session with the skill installed (costs tokens).
Optional "files": {"name": "text"} written into the case folder first.
"expect" is a list of checks, all must hold:
  {"exit": 0}                                  command exit code (run cases)
  {"output_contains": "x"} / {"output_lacks": "x"}   stdout+stderr, or the session's final reply
  {"output_regex": "x"}
  {"file": "p", "exists": true|false}
  {"file": "p", "contains": "x"} / {"file": "p", "lacks": "x"}
  {"json": "p", "path": "a.b.0", "equals": v | "contains": "x" | "min": n | "max": n | "len": n}
  {"same_as": "ID", "file": "p"[, "path": "a.b"]}   equivalent input must give the same output
Text checks ignore case. A case passes only if every check passes.

Results are cached in runs/<name>/edge-cache.json by a hash of the skill files and the case,
so a rerun only runs cases whose skill or definition changed. --all ignores the cache.
Exit code 0 = all passed, 1 = a case failed, 2 = the suite could not be run.
"""
import argparse
import hashlib
import json
import re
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


def tree_hash(folder):
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(str(p.relative_to(folder)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def load(path):
    try:
        cases = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        die(f"cannot read {path}: {e}")
    if not isinstance(cases, list) or not cases:
        die(f"{path} must be a non-empty JSON list")
    seen = set()
    for c in cases:
        if not isinstance(c, dict) or not c.get("id") or c["id"] in seen:
            die(f"each case needs a unique id: {c}")
        seen.add(c["id"])
        if bool(c.get("run")) == bool(c.get("prompt")):
            die(f"{c['id']}: give exactly one of run or prompt")
        if not isinstance(c.get("expect"), list) or not c["expect"]:
            die(f"{c['id']}: expect must be a non-empty list of checks")
        for chk in c["expect"]:
            if chk.get("same_as") and chk["same_as"] not in {x.get("id") for x in cases}:
                die(f"{c['id']}: same_as names unknown case {chk['same_as']}")
    return cases


def q(p):
    return f'"{p}"'


def run_cmd(case, folder, skill, args):
    cmd = (case["run"].replace("{python}", q(sys.executable)).replace("{skill}", q(skill))
           .replace("{root}", q(ROOT)).replace("{case}", q(folder)))
    try:
        p = subprocess.run(cmd, shell=True, cwd=folder, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=case.get("timeout", 300))
    except subprocess.TimeoutExpired:
        return None, "", f"timed out after {case.get('timeout', 300)}s"
    return p.returncode, (p.stdout or "") + (p.stderr or ""), ""


def run_prompt(case, folder, skill, name, args):
    claude = shutil.which("claude")
    if not claude:
        return None, "", "the 'claude' CLI is not on PATH"
    shutil.copytree(skill, folder / ".claude" / "skills" / name)
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    tools = "Skill,Bash,Read,Write,Edit,Glob,Grep"
    cmd = [claude, "-p", "--model", args.model, "--output-format", "stream-json", "--verbose",
           "--no-session-persistence", "--setting-sources", "project", "--strict-mcp-config",
           "--tools", tools, "--allowedTools", tools]
    try:
        p = subprocess.run(cmd, input=case["prompt"], cwd=folder, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=case.get("timeout", 900))
    except subprocess.TimeoutExpired:
        return None, "", f"timed out after {case.get('timeout', 900)}s"
    reply, fired, done = "", False, False
    for line in p.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "assistant":
            for b in ev["message"]["content"]:
                if b.get("type") == "tool_use" and b.get("name") == "Skill":
                    fired = fired or b["input"].get("skill") == name
        elif ev.get("type") == "result":
            done, reply = not ev.get("is_error"), str(ev.get("result") or "")
    if not done:
        return None, reply, p.stderr.strip()[-300:] or "session did not finish"
    return 0, reply, "" if fired else "skill was not used"


def dig(obj, path):
    for part in [x for x in str(path).split(".") if x]:
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def read(folder, rel):
    return (folder / rel).read_text(encoding="utf-8", errors="replace")


def check(chk, code, out, folder, folders):
    """Return '' if the check holds, else why not."""
    try:
        if "exit" in chk:
            return "" if code == chk["exit"] else f"exit {code}, wanted {chk['exit']}"
        if "output_contains" in chk:
            return "" if chk["output_contains"].lower() in out.lower() else f"output lacks {chk['output_contains']!r}"
        if "output_lacks" in chk:
            return "" if chk["output_lacks"].lower() not in out.lower() else f"output has {chk['output_lacks']!r}"
        if "output_regex" in chk:
            return "" if re.search(chk["output_regex"], out, re.I | re.S) else f"output fails /{chk['output_regex']}/"
        if "same_as" in chk:
            other = folders.get(chk["same_as"])
            if other is None:
                return f"{chk['same_as']} did not run"
            a, b = read(folder, chk["file"]), read(other, chk["file"])
            if "path" in chk:
                a, b = dig(json.loads(a), chk["path"]), dig(json.loads(b), chk["path"])
            return "" if a == b else f"{chk['file']} {chk.get('path', '')} differs from {chk['same_as']}"
        if "json" in chk:
            v = dig(json.loads(read(folder, chk["json"])), chk.get("path", ""))
            if "equals" in chk and v != chk["equals"]:
                return f"{chk['json']}:{chk.get('path')} = {v!r}, wanted {chk['equals']!r}"
            if "contains" in chk and chk["contains"].lower() not in json.dumps(v).lower():
                return f"{chk['json']}:{chk.get('path')} lacks {chk['contains']!r}"
            if "min" in chk and not v >= chk["min"]:
                return f"{chk['json']}:{chk.get('path')} = {v!r} < {chk['min']}"
            if "max" in chk and not v <= chk["max"]:
                return f"{chk['json']}:{chk.get('path')} = {v!r} > {chk['max']}"
            if "len" in chk and len(v) != chk["len"]:
                return f"{chk['json']}:{chk.get('path')} has {len(v)} items, wanted {chk['len']}"
            return ""
        if "file" in chk:
            f = folder / chk["file"]
            if "exists" in chk:
                return "" if f.exists() == chk["exists"] else f"{chk['file']} exists={f.exists()}"
            text = read(folder, chk["file"]).lower()
            if "contains" in chk and chk["contains"].lower() not in text:
                return f"{chk['file']} lacks {chk['contains']!r}"
            if "lacks" in chk and chk["lacks"].lower() in text:
                return f"{chk['file']} has {chk['lacks']!r}"
            return ""
    except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
        return f"{type(e).__name__}: {e}"
    return f"unknown check {chk}"


def cell(s):
    return " ".join(str(s).split()).replace("|", "\\|")[:300]


def main():
    ap = argparse.ArgumentParser(description="Run a skill's saved edge-case suite.")
    ap.add_argument("name")
    ap.add_argument("--all", action="store_true", help="ignore the cache")
    ap.add_argument("--only", default="", help="comma-separated case ids")
    ap.add_argument("--model", default="haiku", help="model for prompt cases")
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()

    skill = ROOT / "skills" / args.name
    if not (skill / "SKILL.md").is_file():
        die(f"missing {skill / 'SKILL.md'}")
    run_dir = ROOT / "runs" / args.name
    cases = load(run_dir / "edge-cases.json")
    cache_path = run_dir / "edge-cache.json"
    cache = {} if args.all or not cache_path.exists() else json.loads(cache_path.read_text(encoding="utf-8"))
    skill_hash = tree_hash(skill)
    by_id = {c["id"]: c for c in cases}

    def key(c):
        deps = [by_id[x["same_as"]] for x in c["expect"] if x.get("same_as")]
        return hashlib.sha256((skill_hash + json.dumps([c, *deps], sort_keys=True)).encode()).hexdigest()

    only = {x for x in args.only.split(",") if x}
    todo = {c["id"] for c in cases if (not only or c["id"] in only)
            and cache.get(c["id"], {}).get("key") != key(c)}
    for cid in list(todo):  # same_as needs its partner's output in this run
        todo |= {x["same_as"] for x in by_id[cid]["expect"] if x.get("same_as")}

    with tempfile.TemporaryDirectory(prefix="skill-edges-", ignore_cleanup_errors=True) as tmp:
        folders = {}

        def go(c):
            folder = Path(tmp) / re.sub(r"[^\w.-]", "_", c["id"])
            folder.mkdir()
            for rel, text in (c.get("files") or {}).items():
                (folder / rel).parent.mkdir(parents=True, exist_ok=True)
                (folder / rel).write_text(text, encoding="utf-8", newline="")
            folders[c["id"]] = folder
            if c.get("run"):
                return run_cmd(c, folder, skill, args)
            return run_prompt(c, folder, skill, args.name, args)

        ordered = [c for c in cases if c["id"] in todo]
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            raw = dict(zip([c["id"] for c in ordered], pool.map(go, ordered)))
        for c in ordered:
            code, out, err = raw[c["id"]]
            if code is None:
                status, why = "ERROR", err
            else:
                fails = [w for w in (check(x, code, out, folders[c["id"]], folders) for x in c["expect"]) if w]
                if err:
                    fails.insert(0, err)
                status, why = ("FAIL", "; ".join(fails)) if fails else ("PASS", "")
            cache[c["id"]] = {"key": key(c), "status": status, "notes": why}

    cache = {k: v for k, v in cache.items() if k in by_id}
    cache_path.write_text(json.dumps(cache, indent=1), encoding="utf-8")

    counts, cats, rows = {"PASS": 0, "FAIL": 0, "ERROR": 0}, {}, []
    for c in cases:
        r = cache.get(c["id"], {"status": "ERROR", "notes": "not run"})
        if r.get("key") not in (None, key(c)):   # an old result: the skill or the case changed since
            r = {"status": "ERROR", "notes": "not rerun since the skill or case changed"}
        counts[r["status"]] += 1
        cat = cats.setdefault(c.get("category", "other"), [0, 0])
        cat[0] += r["status"] == "PASS"
        cat[1] += 1
        rows.append(f"| {cell(c['id'])} | {cell(c.get('category', ''))} | {'prompt' if c.get('prompt') else 'run'} | "
                    f"{r['status']}{'' if c['id'] in todo else ' (cached)'} | {cell(c.get('why', ''))} | {cell(r['notes'])} |")
    summary = f"{counts['PASS']} passed, {counts['FAIL']} failed, {counts['ERROR']} errors, {len(todo)} run now"
    (run_dir / "edge-report.md").write_text("\n".join([
        f"# Edge-case results: {args.name}", "", summary + ".", "",
        "By category: " + ", ".join(f"{k} {a}/{b}" for k, (a, b) in sorted(cats.items())), "",
        "| id | category | kind | result | what it checks | notes |", "|---|---|---|---|---|---|",
        *rows, ""]), encoding="utf-8")
    print(f"{summary} -> {run_dir / 'edge-report.md'}")
    for c in cases:
        r = cache.get(c["id"], {"status": "ERROR", "notes": "not run"})
        if r.get("key") not in (None, key(c)):
            r = {"status": "ERROR", "notes": "not rerun since the skill or case changed"}
        if r["status"] != "PASS":
            print(f"  {r['status']} {c['id']}: {r['notes']}")
    sys.exit(2 if counts["ERROR"] else 1 if counts["FAIL"] else 0)


if __name__ == "__main__":
    main()
