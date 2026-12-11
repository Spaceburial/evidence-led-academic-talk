"""Claim/evidence, timing, Q&A, and narrative audits."""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .caseio import write_json
from .source import normalize_text
from .rehearsal import rehearsal_audit

STRENGTHS = {"strong", "moderate", "limited", "speculative"}
ORGANIZATIONAL_ROLES = {"title", "agenda", "section", "divider", "qa_overview"}
NUMBER = re.compile(r"(?<![A-Za-z])[-+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?")


def evidence_items(plan: dict[str, Any]) -> list[dict[str, Any]]:
    raw = plan.get("evidence", [])
    if isinstance(raw, dict):
        items = []
        for key, value in raw.items():
            if isinstance(value, dict):
                item = dict(value)
                item.setdefault("id", key)
                items.append(item)
        return items
    return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []


def evidence_by_id(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(item.get("id")): item for item in evidence_items(plan) if item.get("id")}


def evidence_anchors(item: dict[str, Any]) -> list[str]:
    anchors = item.get("anchors", [])
    if isinstance(anchors, str):
        anchors = [anchors]
    if item.get("quote"):
        anchors = list(anchors) + [item["quote"]]
    return [str(anchor) for anchor in anchors if str(anchor).strip()]


def _page_for(item: dict[str, Any], pages: list[dict[str, Any]]) -> dict[str, Any] | None:
    material = str(item.get("material", ""))
    candidates = [page for page in pages if page["material"] == material]
    if not candidates:
        candidates = [page for page in pages if Path(page["material"]).name == Path(material).name]
    try:
        number = int(item.get("page"))
    except (TypeError, ValueError):
        return None
    return next((page for page in candidates if int(page["page"]) == number), None)


def check_evidence(plan: dict[str, Any], pages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    checks = []
    checked_quotes: dict[str, list[str]] = {}
    items = evidence_items(plan)
    identifiers = set()
    for index, item in enumerate(items, 1):
        identifier = str(item.get("id", f"missing-{index}"))
        if identifier in identifiers:
            checks.append({"check": f"evidence[{identifier}].unique_id", "result": "fail", "detail": "duplicate evidence id"})
        identifiers.add(identifier)
        page = _page_for(item, pages)
        if page is None:
            checks.append({"check": f"evidence[{identifier}].page", "result": "fail",
                           "detail": f"material/page not found: {item.get('material')} p.{item.get('page')}"})
            continue
        anchors = evidence_anchors(item)
        if item.get("visual_only") is True:
            review = item.get("visual_review", {})
            visual_ok = (isinstance(review, dict) and review.get("reviewed") is True
                         and str(review.get("method", "")).strip() and str(item.get("locator", "")).strip()
                         and str(item.get("claim", "")).strip())
            checked_quotes[identifier] = []
            checks.append({"check": f"evidence[{identifier}].direct_visual_attestation",
                           "result": "pass" if visual_ok else "fail",
                           "detail": {"page": f"{page['material']} p.{page['page']}", "locator": item.get("locator"),
                                      "visual_review": review,
                                      "scope": "No text-layer quote is asserted. Any estimated numbers must be listed in slide derived_numbers with a visual-estimation calculation."}})
            if not anchors:
                for field in ("claim", "locator"):
                    checks.append({"check": f"evidence[{identifier}].{field}",
                                   "result": "pass" if str(item.get(field, "")).strip() else "fail",
                                   "detail": str(item.get(field, ""))[:300] or "required field is empty"})
                continue
        if not anchors:
            checks.append({"check": f"evidence[{identifier}].anchors", "result": "fail", "detail": "empty quote/anchors"})
            continue
        normalized_page = page["normalized_text"]
        found = []
        missing = []
        for anchor in anchors:
            if normalize_text(anchor) in normalized_page and normalize_text(anchor):
                found.append(anchor)
            else:
                missing.append(anchor)
        checked_quotes[identifier] = found
        checks.append({
            "check": f"evidence[{identifier}].verbatim_anchor",
            "result": "pass" if found and not missing else "fail",
            "detail": f"{len(found)}/{len(anchors)} anchors matched {page['material']} p.{page['page']}"
                      + (f"; missing={missing}" if missing else ""),
        })
        for field in ("claim", "locator"):
            checks.append({"check": f"evidence[{identifier}].{field}",
                           "result": "pass" if str(item.get(field, "")).strip() else "fail",
                           "detail": str(item.get(field, ""))[:300] or "required field is empty"})
    if not items:
        checks.append({"check": "evidence.minimum", "result": "fail", "detail": "no evidence records"})
    return checks, checked_quotes


def _source_union(sources: list[str], checked_quotes: dict[str, list[str]]) -> str:
    return " ".join(quote for source in sources for quote in checked_quotes.get(source, []))


def _normalized_number(value: str) -> str:
    return value.replace(",", "").lstrip("+").strip()


def check_slides(plan: dict[str, Any], checked_quotes: dict[str, list[str]]) -> list[dict[str, Any]]:
    checks = []
    valid_sources = set(checked_quotes) | set(evidence_by_id(plan))
    slides = plan.get("slides", []) if isinstance(plan.get("slides"), list) else []
    for index, slide in enumerate(slides, 1):
        page = slide.get("page", index)
        role = str(slide.get("role", "content")).lower()
        sources = [str(value) for value in slide.get("sources", [])]
        if role not in ORGANIZATIONAL_ROLES:
            checks.append({"check": f"slide[{page}].sources", "result": "pass" if sources else "fail",
                           "detail": ", ".join(sources) or "substantive slide has no evidence ids"})
            for source in sources:
                if source not in valid_sources:
                    checks.append({"check": f"slide[{page}].source_exists", "result": "fail", "detail": source})
        for element_index, element in enumerate(slide.get("elements", []), 1):
            if not isinstance(element, dict) or element.get("decorative") is True:
                continue
            element_sources = [str(value) for value in element.get("sources", [])]
            bound = bool(element_sources) and all(source in valid_sources and source in sources for source in element_sources)
            checks.append({"check": f"slide[{page}].element[{element_index}].evidence_binding",
                           "result": "pass" if bound else "fail",
                           "detail": {"type": element.get("type"), "sources": element_sources,
                                      "requirement": "Every scientific element needs evidence IDs also present in slide.sources, so notes/footer/shape mappings resolve the same provenance. Decorative-only elements may set decorative=true."}})
        for slot, slot_sources in (slide.get("slot_sources", {}) or {}).items():
            values = [str(value) for value in slot_sources]
            bound = bool(values) and all(source in valid_sources and source in sources for source in values)
            checks.append({"check": f"slide[{page}].slot[{slot}].evidence_binding", "result": "pass" if bound else "fail",
                           "detail": values or "slot_sources entries must resolve to slide.sources"})
        strength = str(slide.get("evidence_strength", slide.get("strength", ""))).lower()
        if role not in ORGANIZATIONAL_ROLES:
            checks.append({"check": f"slide[{page}].evidence_strength", "result": "pass" if strength in STRENGTHS else "fail",
                           "detail": strength or "must be strong|moderate|limited|speculative"})
        claim = str(slide.get("claim", slide.get("title", ""))).strip()
        title = str(slide.get("title", "")).strip()
        checks.append({"check": f"slide[{page}].single_claim", "result": "pass" if claim and title else "fail",
                       "detail": "claim and display title must both be nonempty"})
        if role not in ORGANIZATIONAL_ROLES:
            checks.append({"check": f"slide[{page}].audience_choice", "result": "pass" if str(slide.get("choice", "")).strip() else "fail",
                           "detail": str(slide.get("choice", ""))[:400] or "explain why this audience needs this page at this point"})
        bullets = slide.get("bullets", slide.get("slots", {}).get("body", []))
        if isinstance(bullets, str):
            bullets = [bullets]
        scientific_chunks = [claim, title] + [str(x) for x in bullets] + [str(slide.get("notes", ""))]
        for element in slide.get("elements", []):
            if not isinstance(element, dict):
                continue
            if element.get("type") in {"text", "callout"}:
                scientific_chunks.append(str(element.get("text", "")))
            if element.get("type") == "table":
                for row in element.get("rows", []):
                    scientific_chunks.extend(str(value) for value in row)
            if element.get("type") == "chart":
                for series in element.get("series", []):
                    scientific_chunks.extend(str(value) for value in series.get("values", []))
        source_text = normalize_text(_source_union(sources, checked_quotes)).replace(",", "")
        derived = {str(value) for value in slide.get("derived_numbers", [])}
        if slide.get("calculation"):
            source_text += " " + str(slide["calculation"])
        unmatched = []
        for chunk in scientific_chunks:
            for number in NUMBER.findall(chunk):
                normalized = _normalized_number(number)
                if normalized in derived:
                    continue
                # Timing labels and slide numbers are not part of these scientific text chunks.
                if normalized not in source_text:
                    unmatched.append({"text": chunk[:180], "number": number})
        if role not in ORGANIZATIONAL_ROLES:
            checks.append({"check": f"slide[{page}].numbers_traceable", "result": "pass" if not unmatched else "fail",
                           "detail": unmatched or "displayed/spoken numeric claims found in bound evidence/calculation"})
        notes = str(slide.get("notes", "")).strip()
        checks.append({"check": f"slide[{page}].speaker_notes", "result": "pass" if len(notes) >= 20 else "fail",
                       "detail": f"notes characters={len(notes)}; notes must explain and guide, not duplicate bullets"})
        normalized_notes = normalize_text(notes)
        repeated = [str(bullet) for bullet in bullets if len(normalize_text(str(bullet))) >= 12
                    and normalize_text(str(bullet)) in normalized_notes]
        checks.append({"check": f"slide[{page}].notes_not_duplicate", "result": "pass" if not repeated else "fail",
                       "detail": repeated or "no full bullet copied into spoken notes"})
        try:
            duration = float(slide.get("duration_seconds", 0))
        except (TypeError, ValueError):
            duration = -1
        is_backup = bool(slide.get("backup", False)) or role == "backup" or slide.get("track") == "backup"
        checks.append({"check": f"slide[{page}].duration", "result": "pass" if (is_backup or duration > 0) else "fail",
                       "detail": "backup slide excluded from talk timing" if is_backup else f"duration_seconds={duration}"})
    if not slides:
        checks.append({"check": "slides.minimum", "result": "fail", "detail": "no slides in plan"})
    return checks


def check_timing_and_qa(plan: dict[str, Any], checked_quotes: dict[str, list[str]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    slides = plan.get("slides", []) if isinstance(plan.get("slides"), list) else []
    main = [slide for slide in slides if not (slide.get("backup") or slide.get("role") == "backup" or slide.get("track") == "backup")]
    backup = [slide for slide in slides if slide not in main]
    planned_seconds = sum(float(slide.get("duration_seconds", 0) or 0) for slide in main)
    brief = plan.get("brief", {})
    target = brief.get("duration_seconds", brief.get("target_seconds"))
    try:
        target_seconds = float(target)
    except (TypeError, ValueError):
        target_seconds = 0
    difference = abs(planned_seconds - target_seconds)
    tolerance = max(1.0, target_seconds * 0.05) if target_seconds else 0
    checks = [{"check": "timing.target", "result": "pass" if target_seconds > 0 else "fail",
               "detail": f"target_seconds={target_seconds or 'missing'}; reconcile with task prose"},
              {"check": "timing.sum_main", "result": "pass" if target_seconds and difference <= tolerance else "fail",
               "detail": f"main={planned_seconds:g}s target={target_seconds:g}s difference={difference:g}s tolerance={tolerance:g}s; backup excluded"}]
    limit = brief.get("slide_limit", brief.get("expected_slide_count"))
    try:
        slide_limit = int(limit)
    except (TypeError, ValueError):
        slide_limit = 0
    if slide_limit:
        convention = brief.get("slide_count_convention", "all_slides")
        counted = len(main) if convention == "main_only" else len(slides)
        exact = bool(brief.get("exact_slide_count", False))
        passed = counted == slide_limit if exact else counted <= slide_limit
        checks.append({"check": "slides.limit", "result": "pass" if passed else "fail",
                       "detail": f"counted={counted}, limit={slide_limit}, convention={convention}, exact={exact}"})
    else:
        checks.append({"check": "slides.limit", "result": "fail", "detail": "brief.slide_limit missing or unreadable"})
    qa = plan.get("qa", []) if isinstance(plan.get("qa"), list) else []
    checks.append({"check": "qa.minimum", "result": "pass" if len(qa) >= 8 else "fail", "detail": f"questions={len(qa)}; minimum=8"})
    slide_numbers = {int(slide.get("page", index)) for index, slide in enumerate(slides, 1)}
    evidence_ids = set(evidence_by_id(plan))
    for index, item in enumerate(qa, 1):
        if not isinstance(item, dict):
            checks.append({"check": f"qa[{index}].shape", "result": "fail", "detail": "not an object"})
            continue
        required = all(str(item.get(field, "")).strip() for field in ("question", "answer"))
        support = item.get("slide", item.get("support_slide"))
        sources = item.get("sources", [])
        try:
            support_ok = int(support) in slide_numbers
        except (TypeError, ValueError):
            support_ok = False
        sources_ok = isinstance(sources, list) and sources and all(source in evidence_ids for source in sources)
        source_text = normalize_text(_source_union(sources, checked_quotes)).replace(",", "") if sources_ok else ""
        derived = {str(value) for value in item.get("derived_numbers", [])}
        if item.get("calculation"):
            source_text += " " + str(item["calculation"])
        unmatched = [number for chunk in (str(item.get("question", "")), str(item.get("answer", "")))
                     for number in NUMBER.findall(chunk)
                     if _normalized_number(number) not in derived and _normalized_number(number) not in source_text]
        checks.append({"check": f"qa[{index}].traceable_answer", "result": "pass" if required and support_ok and sources_ok and not unmatched else "fail",
                       "detail": {"support_slide": support, "slide_valid": support_ok, "sources": sources,
                                  "question_answer_nonempty": bool(required), "unmatched_numbers": unmatched}})
    backup_pages = {int(slide.get("page", index)) for index, slide in enumerate(slides, 1) if slide in backup}
    linked_backup_qa = []
    for item in qa:
        if not isinstance(item, dict):
            continue
        try:
            backup_page = int(item.get("backup_slide"))
        except (TypeError, ValueError):
            continue
        if backup_page in backup_pages:
            linked_backup_qa.append(backup_page)
    backup_qa_ok = len(linked_backup_qa) >= min(2, len(backup_pages))
    checks.append({"check": "qa.backup_questions_linked", "result": "pass" if backup_qa_ok else "fail",
                   "detail": {"linked_backup_pages": linked_backup_qa,
                              "requirement": "Prepare at least two backup-linked questions when two or more backup pages exist; each link must point to an actual backup track page."}})
    tradeoffs = plan.get("tradeoffs", []) if isinstance(plan.get("tradeoffs"), list) else []
    tradeoff_ok = (len(tradeoffs) >= 2 and all(isinstance(item, dict) and item.get("omitted") and item.get("reason")
                                               and item.get("destination") for item in tradeoffs)
                   and sum(bool(item.get("sources")) for item in tradeoffs if isinstance(item, dict)) >= 2
                   and all(source in evidence_ids for item in tradeoffs if isinstance(item, dict)
                           for source in item.get("sources", [])))
    checks.append({"check": "narrative.tradeoffs", "result": "pass" if tradeoff_ok else "fail",
                   "detail": f"tradeoffs={len(tradeoffs)}; each needs omitted + reason + destination, at least two need valid evidence IDs"})
    audience = brief.get("audience_profile", {})
    audience_ok = isinstance(audience, dict) and all(audience.get(field) for field in ("prior_knowledge", "concerns", "likely_questions"))
    checks.append({"check": "narrative.audience_profile", "result": "pass" if audience_ok else "fail",
                   "detail": "prior_knowledge, concerns and likely_questions are required"})
    goal_ok = bool(str(brief.get("goal", "")).strip() and str(brief.get("selection_strategy", "")).strip())
    checks.append({"check": "narrative.goal_and_selection", "result": "pass" if goal_ok else "fail",
                   "detail": {"goal": brief.get("goal"), "selection_strategy": brief.get("selection_strategy")}})
    cumulative = 0.0
    timing_pages = []
    for index, slide in enumerate(slides, 1):
        is_backup = slide in backup
        seconds = float(slide.get("duration_seconds", 0) or 0)
        if not is_backup:
            cumulative += seconds
        timing_pages.append({"page": slide.get("page", index), "title": slide.get("title"),
                             "role": slide.get("role", "content"), "seconds": seconds,
                             "cumulative_main_seconds": None if is_backup else cumulative,
                             "track": "backup" if is_backup else "main"})
    timing = {
        "target_seconds": target_seconds or None,
        "planned_main_seconds": planned_seconds,
        "difference_seconds": planned_seconds - target_seconds if target_seconds else None,
        "tolerance_seconds": tolerance,
        "main_slide_count": len(main),
        "backup_slide_count": len(backup),
        "per_slide": timing_pages,
        "basis": "Explicit rehearsal allocation; backup/Q&A slides excluded. rehearsal.json separately estimates literal-script length using stated language rates and is not a measured rehearsal.",
    }
    return checks, timing


def audit_plan(plan: dict[str, Any], pages: list[dict[str, Any]], out: Path) -> dict[str, Any]:
    evidence_checks, checked_quotes = check_evidence(plan, pages)
    slide_checks = check_slides(plan, checked_quotes)
    other_checks, timing = check_timing_and_qa(plan, checked_quotes)
    rehearsal_checks, _ = rehearsal_audit(plan, out)
    checks = evidence_checks + slide_checks + other_checks + rehearsal_checks
    report = {
        "checks": checks,
        "summary": {"pass": sum(item["result"] == "pass" for item in checks),
                    "fail": sum(item["result"] == "fail" for item in checks)},
        "timing": timing,
    }
    write_json(out / "plan-audit.json", report)
    write_json(out / "timing.json", timing)
    return report
