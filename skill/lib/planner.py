"""Conservative, explicitly incomplete fallback plan for partial-artifact saving."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from .caseio import infer_constraints, write_json


def fallback_plan(case_text: str, pages: list[dict[str, Any]], input_root: Path) -> dict[str, Any]:
    hints = infer_constraints(case_text)
    usable = [page for page in pages if page.get("normalized_text")]
    count = min(hints.get("slide_limit", 8), max(1, len(usable)), 12)
    target = float(hints.get("duration_seconds", 0))
    seconds = round(target / count, 2) if target and count else 0
    evidence = []
    slides = []
    roles = ["title", "problem", "method", "result", "result", "limitations", "conclusion", "backup"]
    for index in range(count):
        source = usable[index % len(usable)] if usable else {"material": "missing", "page": 0, "normalized_text": ""}
        excerpt = source["normalized_text"][:360]
        identifier = f"F{index + 1}"
        evidence.append({
            "id": identifier, "material": source["material"], "page": source["page"],
            "locator": "automatic fallback excerpt; replace with exact section/figure/table and panel",
            "quote": excerpt, "claim": excerpt,
            "scope": "Unreviewed extraction only; scientific interpretation is not established.",
        })
        role = roles[index] if index < len(roles) else "content"
        slides.append({
            "page": index + 1, "role": role,
            "title": "Source excerpt requiring scientific review",
            "claim": excerpt or "Missing source text requires resolution before presentation.",
            "evidence_strength": "limited", "sources": [identifier], "bullets": [],
            "duration_seconds": 0 if role == "backup" else seconds,
            "notes": "This is an emergency scaffold. Explain the source only after checking its full context, conditions and figure labels; replace this fallback plan before delivery.",
            "transition": "The next excerpt must be checked before drawing a conclusion.",
            "backup": role == "backup",
        })
    qa = []
    for index in range(8):
        slide = slides[index % len(slides)] if slides else {"page": 1, "sources": []}
        qa.append({
            "question": ["What is the exact comparison and denominator?", "Which controls support the interpretation?",
                         "What uncertainty remains?", "Does the source support causation or only association?",
                         "What is the sample scope?", "Which figure panel supports the claim?",
                         "What conflicting evidence exists?", "What cannot be concluded from this material?"][index],
            "answer": "Not established by the fallback extraction; answer only after reviewing the bound source page and adjacent context.",
            "slide": slide["page"], "sources": slide.get("sources", []),
        })
    template = next((str(path.relative_to(input_root)) for path in sorted(input_root.rglob("*.pptx"))), None)
    audience = hints.get("presentation_type", "unspecified")
    return {
        "schema_version": "evidence-talk-plan/v1",
        "_instructions": "FALLBACK ONLY. Replace scientific text, selection and Q&A after reading source_pages.txt; do not mark complete while fallback=true.",
        "fallback": True,
        "notes_mode": "script",
        "rehearsal": {"words_per_minute": 130, "cjk_per_minute": 240},
        "brief": {
            "goal": "Emergency partial scaffold; final report goal must be derived from the actual workorder.",
            "presentation_type": audience,
            "audience_profile": {"prior_knowledge": "Not established from task; agent must inspect workorder.",
                                 "concerns": "Fallback has not performed scientific selection.",
                                 "likely_questions": "Replace with audience-specific challenges."},
            "selection_strategy": "No scientific selection performed in fallback; preserve source text and uncertainty.",
            "duration_seconds": target, "slide_limit": hints.get("slide_limit", count),
            "slide_count_convention": "all_slides", "exact_slide_count": False,
            "required_artifacts": [],
        },
        "deck": {"template": template, "filename": "deck.pptx", "mode": "rebuild"},
        "evidence": evidence, "slides": slides, "qa": qa,
        "tradeoffs": [
            {"omitted": "Unreviewed scientific synthesis", "reason": "Automatic extraction cannot determine a defensible unique claim or audience-specific narrative.", "destination": "required agent revision"},
            {"omitted": "Detailed answer to anticipated questions", "reason": "Full figure/table context has not been evaluated.", "destination": "qa.json after agent review"},
        ],
        "contract_values": {},
        "uncertainty": [{"type": "fallback", "issue": "Scientific content plan has not been authored or checked by the harness agent."}],
        "change_log": [{"file": "plan.json", "change": "created conservative fallback", "reason": "save an honest partial artifact before analysis"}],
    }


def write_plan_scaffold(path: Path, case_text: str, pages: list[dict[str, Any]], input_root: Path) -> dict[str, Any]:
    plan = fallback_plan(case_text, pages, input_root)
    write_json(path, plan)
    return plan
