#!/usr/bin/env bash
# Package skills/<name>/ into dist/<name>.skill (a zip with the folder at the top level).
# Usage: bash scripts/package_skill.sh <name>
set -euo pipefail

name="${1:?usage: package_skill.sh <skill-name>}"
root="$(cd "$(dirname "$0")/.." && pwd)"

python3 "$root/scripts/validate_skill.py" "$root/skills/$name"

mkdir -p "$root/dist"
out="$root/dist/$name.skill"
rm -f "$out"
# Python's zipfile instead of the zip command, which Git Bash on Windows lacks.
python3 - "$root/skills" "$name" "$out" <<'PY'
import sys
import zipfile
from pathlib import Path

skills, name, out = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted((skills / name).rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and f.name != ".DS_Store":
            z.write(f, f.relative_to(skills).as_posix())
PY
echo "Packaged → $out"
