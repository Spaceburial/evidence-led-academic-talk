"""Input inventory, contract discovery, and runtime probing."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

TEXT_SUFFIXES = {".md", ".txt", ".json", ".csv", ".tsv"}
SOURCE_SUFFIXES = {".pdf", ".pptx", ".ppt", ".docx", ".md", ".txt", ".csv", ".tsv", ".json"}


def write_json(path: str | Path, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, target)


def read_json(path: str | Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return default


def sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_case(case_path: str | Path) -> tuple[dict[str, Any], dict[str, Any]]:
    path = Path(case_path).resolve()
    notes: list[str] = []
    try:
        raw = path.read_text(encoding="utf-8")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("case root is not an object")
        return value, {"status": "ok", "notes": notes, "case_path": str(path)}
    except FileNotFoundError:
        return {}, {"status": "failed", "notes": [f"case file not found: {path}"], "case_path": str(path)}
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        return {}, {"status": "failed", "notes": [f"case parse failed: {type(exc).__name__}: {exc}"], "case_path": str(path)}


def discover_contract(case: dict[str, Any]) -> tuple[Any, str]:
    direct = ("output_contract", "outputContract", "contract", "contracts")
    for key in direct:
        if key in case and case[key] not in (None, ""):
            return case[key], key
    for parent in ("task", "workorder", "work_order", "spec", "specification"):
        child = case.get(parent)
        if isinstance(child, dict):
            for key in direct:
                if key in child and child[key] not in (None, ""):
                    return child[key], f"{parent}.{key}"
    return {}, "output_contract"


def contract_keys(contract: Any) -> list[str]:
    if isinstance(contract, list):
        answer: list[str] = []
        for item in contract:
            if isinstance(item, str):
                answer.append(item)
            elif isinstance(item, dict):
                name = item.get("name", item.get("key", item.get("field")))
                if isinstance(name, str):
                    answer.append(name)
        return list(dict.fromkeys(answer))
    if not isinstance(contract, dict):
        return []
    for wrapper in ("properties", "fields"):
        if isinstance(contract.get(wrapper), dict):
            return list(contract[wrapper])
        if isinstance(contract.get(wrapper), list):
            return contract_keys(contract[wrapper])
    if isinstance(contract.get("required"), list) and all(isinstance(x, str) for x in contract["required"]):
        optional = contract.get("optional") if isinstance(contract.get("optional"), list) else []
        return list(dict.fromkeys(contract["required"] + optional))
    metadata = {"type", "description", "required", "additionalProperties", "$schema", "title", "items"}
    return [key for key in contract if key not in metadata]


def input_inventory(input_root: Path) -> list[dict[str, Any]]:
    records = []
    if not input_root.exists():
        return records
    for path in sorted(input_root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        records.append({
            "path": str(path.relative_to(input_root)),
            "suffix": path.suffix.lower(),
            "bytes": stat.st_size,
            "sha256": sha256(path),
        })
    return records


def task_text(input_root: Path, case: dict[str, Any]) -> str:
    chunks: list[str] = []
    preferred = [input_root / "task.md", input_root / "TASK.md"]
    preferred += sorted(input_root.glob("*work*order*.md"))
    preferred += sorted(input_root.glob("*work*order*.json"))
    seen: set[Path] = set()
    for path in preferred:
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        try:
            chunks.append(f"\n--- {path.name} ---\n" + path.read_text(encoding="utf-8")[:120000])
        except (OSError, UnicodeError) as exc:
            chunks.append(f"\n--- {path.name}: unreadable: {exc} ---\n")
    if not chunks:
        for key in ("task", "instruction", "instructions", "prompt", "description", "workorder"):
            value = case.get(key)
            if isinstance(value, str):
                chunks.append(f"\n--- case.{key} ---\n{value[:120000]}")
            elif isinstance(value, dict):
                chunks.append(f"\n--- case.{key} ---\n" + json.dumps(value, ensure_ascii=False)[:120000])
    return "\n".join(chunks)


def find_material(input_root: Path, name: str) -> Path | None:
    candidate = Path(name)
    if candidate.is_absolute() and candidate.is_file():
        return candidate
    direct = input_root / name
    if direct.is_file():
        return direct
    matches = [p for p in input_root.rglob(Path(name).name) if p.is_file()]
    return matches[0] if matches else None


def run_probe() -> dict[str, Any]:
    packages = {}
    for name in ("pptx", "PIL", "fitz", "pypdf", "pdfplumber", "fontTools", "lxml"):
        packages[name] = bool(importlib.util.find_spec(name))
    commands = {name: shutil.which(name) for name in (
        "libreoffice", "soffice", "pdftotext", "pdftoppm", "pdfinfo", "pdffonts", "fc-list", "fc-match", "tesseract"
    )}
    fonts: list[str] = []
    if commands.get("fc-list"):
        try:
            result = subprocess.run(
                [commands["fc-list"], ":lang=zh", "family", "file"],
                capture_output=True, text=True, timeout=12, check=False,
            )
            fonts = sorted(set(line.strip() for line in result.stdout.splitlines() if line.strip()))[:40]
        except (OSError, subprocess.SubprocessError) as exc:
            fonts = [f"font discovery failed: {exc}"]
    return {
        "python": sys.version,
        "platform": platform.platform(),
        "packages": packages,
        "commands": commands,
        "cjk_fonts": fonts,
        "network_required": False,
    }


def infer_constraints(text: str) -> dict[str, Any]:
    """Conservative hints only; the agent must reconcile them with the actual contract."""
    result: dict[str, Any] = {"source": "heuristic_hint", "needs_agent_confirmation": True}
    minute_patterns = [
        r"(?i)(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b",
        r"(\d+(?:\.\d+)?)\s*分钟",
    ]
    for pattern in minute_patterns:
        match = re.search(pattern, text)
        if match:
            result["duration_seconds"] = int(round(float(match.group(1)) * 60))
            break
    slide_patterns = [
        r"(?i)(?:maximum|max|up to|exactly|no more than|limit of)\s+(\d+)\s+slides?",
        r"(?i)(\d+)\s+slides?\s+(?:maximum|max|exactly|only)",
        r"(?:最多|不超过|恰好|共|正文)\s*(\d+)\s*(?:页|张)",
        r"(\d+)\s*(?:页|张)(?:以内|上限|幻灯片)",
    ]
    for pattern in slide_patterns:
        match = re.search(pattern, text)
        if match:
            result["slide_limit"] = int(match.group(1))
            break
    lowered = text.lower()
    if any(term in lowered for term in ("defense", "defence", "viva")) or "答辩" in text:
        result["presentation_type"] = "defense"
    elif any(term in lowered for term in ("reviewer", "grant review", "evaluation panel")) or any(x in text for x in ("评审", "评委")):
        result["presentation_type"] = "review"
    elif any(term in lowered for term in ("group meeting", "lab meeting", "journal club")) or "组会" in text:
        result["presentation_type"] = "group_meeting"
    else:
        result["presentation_type"] = "unspecified"
    return result
