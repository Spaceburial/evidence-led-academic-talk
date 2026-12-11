"""Transparent speech-length estimates for slide notes; not a measured rehearsal."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .caseio import write_json

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
WORD = re.compile(r"[A-Za-z]+(?:[-'][A-Za-z]+)*|\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def speech_units(text: str) -> dict[str, int]:
    cjk = len(CJK.findall(text))
    without_cjk = CJK.sub(" ", text)
    words = len(WORD.findall(without_cjk))
    return {"cjk_characters": cjk, "word_or_number_tokens": words}


def rehearsal_audit(plan: dict[str, Any], out: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    settings = plan.get("rehearsal", {}) if isinstance(plan.get("rehearsal"), dict) else {}
    words_per_minute = float(settings.get("words_per_minute", 130))
    cjk_per_minute = float(settings.get("cjk_per_minute", 240))
    if words_per_minute <= 0 or cjk_per_minute <= 0:
        raise ValueError("rehearsal speaking rates must be positive")
    mode = str(plan.get("notes_mode", "script")).lower()
    applicable = mode in {"script", "verbatim", "full_script", "逐字稿"}
    records = []
    failures = []
    for index, slide in enumerate(plan.get("slides", []), 1):
        backup = bool(slide.get("backup") or slide.get("role") == "backup" or slide.get("track") == "backup")
        text = str(slide.get("notes", "")) + ("\n" + str(slide["transition"]) if slide.get("transition") else "")
        units = speech_units(text)
        seconds = (units["cjk_characters"] / cjk_per_minute + units["word_or_number_tokens"] / words_per_minute) * 60
        allocated = float(slide.get("duration_seconds", 0) or 0)
        remaining = allocated - seconds
        within = remaining >= -max(1.0, allocated * 0.05)
        record = {"page": slide.get("page", index), "title": slide.get("title"), "track": "backup" if backup else "main",
                  **units, "allocated_seconds": allocated, "estimated_speech_seconds": round(seconds, 2),
                  "remaining_seconds": round(remaining, 2), "within_allocation": within,
                  "estimation_applicable": applicable and not backup}
        records.append(record)
        if applicable and not backup and not within:
            failures.append(record)
    main_records = [item for item in records if item["track"] == "main"]
    report = {
        "notes_mode": mode,
        "estimation_applicable": applicable,
        "rates": {"words_per_minute": words_per_minute, "cjk_per_minute": cjk_per_minute},
        "planned_main_seconds": sum(item["allocated_seconds"] for item in main_records),
        "estimated_main_speech_seconds": round(sum(item["estimated_speech_seconds"] for item in main_records), 2),
        "pages": records,
        "outside_allocation": failures,
        "scope": "Deterministic speech-length estimate from plan notes and transition only. It excludes native-source citations, pauses, audience questions and actual delivery variation; it is not a measured rehearsal. Backup pages are excluded. For cue/keyword notes, set notes_mode=cue and use notes as prompts rather than a literal script.",
    }
    write_json(out / "rehearsal.json", report)
    if not applicable:
        result = "not_applicable"
        detail = "notes_mode is not a literal script; explicit duration and mandatory visual review still apply"
    else:
        result = "fail" if failures else "pass"
        detail = failures or f"All main-slide notes fit allocations within 5%; estimated speech {report['estimated_main_speech_seconds']}s / planned {report['planned_main_seconds']}s"
    return [{"check": "rehearsal.notes_fit_page_allocations", "result": result, "detail": detail}], report
