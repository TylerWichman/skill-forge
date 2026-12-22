#!/usr/bin/env python3
"""Validate a skill folder: frontmatter, naming, size, and referenced files.

Usage: python3 scripts/validate_skill.py skills/<name>
Exit code 0 = valid, 1 = errors found.
"""
import re
import sys
from pathlib import Path

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def parse_frontmatter(text):
    if not text.startswith("---\n"):
        return None, "SKILL.md must start with '---' frontmatter"
    end = text.find("\n---", 4)
    if end == -1:
        return None, "frontmatter is not closed with '---'"
    fields = {}
    for line in text[4:end].splitlines():
        if ":" in line and not line.startswith(" "):
            key, _, val = line.partition(":")
            fields[key.strip()] = val.strip().strip('"').strip("'")
    return fields, None


def validate(skill_dir: Path):
    errors, warnings = [], []
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return [f"missing {skill_md}"], warnings

    text = skill_md.read_text(encoding="utf-8")
    fm, err = parse_frontmatter(text)
    if err:
        return [err], warnings

    name = fm.get("name", "")
    desc = fm.get("description", "")
    if not name:
        errors.append("frontmatter missing 'name'")
    elif not NAME_RE.match(name) or len(name) > 64:
        errors.append(f"name '{name}' must be kebab-case, <=64 chars")
    elif "claude" in name or "anthropic" in name:
        errors.append("name must not contain 'claude' or 'anthropic'")
    elif name != skill_dir.name:
        errors.append(f"name '{name}' must match folder '{skill_dir.name}'")

    if not desc:
        errors.append("frontmatter missing 'description'")
    elif len(desc) > 1024:
        errors.append(f"description is {len(desc)} chars (max 1024)")
    elif "<" in desc or ">" in desc:
        errors.append("description must not contain angle brackets")
    elif desc.startswith("One or two sentences"):
        errors.append("description is still the template placeholder")

    lines = text.count("\n")
    if lines > 500:
        warnings.append(f"SKILL.md is {lines} lines; move detail into references/")

    for ref in set(re.findall(r"`((?:scripts|references|assets)/[^`\s]+)`", text)):
        if not (skill_dir / ref).exists():
            errors.append(f"SKILL.md references missing file: {ref}")

    return errors, warnings


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    skill_dir = Path(sys.argv[1]).resolve()
    errors, warnings = validate(skill_dir)
    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"ERROR {e}")
    if errors:
        sys.exit(1)
    print(f"OK    {skill_dir.name} is valid")


if __name__ == "__main__":
    main()
