#!/usr/bin/env python3
"""Submission-package hygiene check; does not certify scientific correctness."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ALLOWED = {".md", ".json", ".csv", ".txt", ".py", ".sh"}


def main() -> int:
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent
    failures = []
    files = [path for path in root.rglob("*") if path.is_file() or path.is_symlink()]
    files = [path for path in files if ".git" not in path.parts]
    if not (root / "SKILL.md").is_file():
        failures.append("top-level SKILL.md is missing")
    if len(files) > 50:
        failures.append(f"file count {len(files)} > 50")
    total = 0
    for path in files:
        relative = path.relative_to(root)
        if path.is_symlink():
            failures.append(f"symlink: {relative}")
            continue
        if path.suffix.lower() not in ALLOWED:
            failures.append(f"disallowed extension: {relative}")
        data = path.read_bytes()
        total += len(data)
        if len(data) > 500_000:
            failures.append(f"single file >500KB: {relative}")
        if data.startswith(b"\xef\xbb\xbf"):
            failures.append(f"UTF-8 BOM: {relative}")
        if b"\r" in data:
            failures.append(f"CR/CRLF: {relative}")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            failures.append(f"not UTF-8: {relative}")
    if total > 2_000_000:
        failures.append(f"total bytes {total} > 2MB")
    github = root / "GITHUB_URL.txt"
    if not github.is_file() or not github.read_text(encoding="utf-8").splitlines()[0].startswith("https://github.com/"):
        failures.append("GITHUB_URL.txt first line must be a public GitHub URL")
    skill = (root / "SKILL.md").read_text(encoding="utf-8") if (root / "SKILL.md").is_file() else ""
    if len(skill.splitlines()) > 60:
        failures.append(f"SKILL.md has {len(skill.splitlines())} lines > 60")
    if not skill.startswith("---\n") or "\nname:" not in skill or "\ndescription:" not in skill:
        failures.append("invalid or missing name/description frontmatter")
    else:
        try:
            import yaml
            end = skill.find("\n---", 4)
            metadata = yaml.safe_load(skill[4:end])
            if not isinstance(metadata, dict) or not metadata.get("name") or not metadata.get("description"):
                failures.append("YAML frontmatter did not parse to name/description")
        except ImportError:
            pass
        except Exception as exc:
            failures.append(f"YAML frontmatter: {exc}")
    report = {"root": str(root), "file_count": len(files), "total_bytes": total,
              "skill_lines": len(skill.splitlines()), "failures": failures, "passed": not failures}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
