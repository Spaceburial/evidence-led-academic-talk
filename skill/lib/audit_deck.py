"""Reopen a saved PPTX and compare actual editable content with the presentation plan."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .caseio import read_json, sha256, write_json
from .source import normalize_text


def _shape_map(slide: Any) -> dict[int, Any]:
    return {int(shape.shape_id): shape for shape in slide.shapes}


def audit_saved_deck(plan: dict[str, Any], deck_path: Path, out: Path) -> dict[str, Any]:
    try:
        from pptx import Presentation
        presentation = Presentation(str(deck_path))
    except Exception as exc:
        report = {"status": "failed", "deck_sha256": sha256(deck_path) if deck_path.is_file() else None,
                  "error": f"{type(exc).__name__}: {exc}",
                  "checks": [{"check": "deck.saved_pptx_reopens", "result": "fail", "detail": str(exc)}]}
        write_json(out / "deck-audit.json", report)
        return report
    mappings = read_json(out / "page-evidence.json", [])
    mapping_by_page = {int(item["page"]): item for item in mappings if isinstance(item, dict) and item.get("page") is not None}
    slides_plan = plan.get("slides", []) if isinstance(plan.get("slides"), list) else []
    deck_mode = (plan.get("deck", {}) or {}).get("mode", "rebuild")
    count_ok = (len(presentation.slides) == len(slides_plan) if deck_mode == "rebuild"
                else len(presentation.slides) >= max([int(item.get("existing_slide", 1)) for item in slides_plan] or [0]))
    checks = [{"check": "deck.saved_pptx_reopens", "result": "pass", "detail": f"{deck_path.name}: {len(presentation.slides)} slides reopened"},
               {"check": "deck.actual_slide_count", "result": "pass" if count_ok else "fail",
                "detail": {"actual": len(presentation.slides), "planned": len(slides_plan), "mode": deck_mode}}]
    records = []
    layout_errors, slot_errors, notes_errors, element_errors = [], [], [], []
    for index, slide_plan in enumerate(slides_plan, 1):
        page = int(slide_plan.get("page", index))
        slide = presentation.slides[int(slide_plan.get("existing_slide", index)) - 1]
        shapes = _shape_map(slide)
        mapping = mapping_by_page.get(page, {})
        actual_layout = slide.slide_layout.name
        if mapping.get("layout") != actual_layout:
            layout_errors.append({"page": page, "expected": mapping.get("layout"), "actual": actual_layout})
        record = {"page": page, "layout": actual_layout, "shape_count": len(slide.shapes),
                  "layout_matches": not any(item["page"] == page for item in layout_errors),
                  "slots": [], "notes": {}, "elements": []}
        expected_slots = dict(slide_plan.get("slots", {}))
        expected_slots.setdefault("title", slide_plan.get("title", slide_plan.get("claim", "")))
        if "body" not in expected_slots and slide_plan.get("bullets"):
            expected_slots["body"] = slide_plan["bullets"]
        for slot_record in mapping.get("slots", []):
            semantic = slot_record.get("slot")
            expected = expected_slots.get(semantic, "")
            expected_values = [str(value) for value in (expected if isinstance(expected, list) else [expected])]
            shape = shapes.get(int(slot_record.get("shape_id", -1)))
            if shape is None or not getattr(shape, "has_text_frame", False):
                actual_values = []
            else:
                actual_values = [paragraph.text for paragraph in shape.text_frame.paragraphs]
            expected_normalized = [normalize_text(value) for value in expected_values if normalize_text(value)]
            actual_normalized = [normalize_text(value) for value in actual_values if normalize_text(value)]
            match = expected_normalized == actual_normalized
            if not match:
                slot_errors.append({"page": page, "slot": semantic, "shape_id": slot_record.get("shape_id"),
                                    "expected": expected_normalized, "actual": actual_normalized})
            record["slots"].append({"slot": semantic, "shape_id": slot_record.get("shape_id"),
                                    "placeholder_idx": slot_record.get("placeholder_idx"),
                                    "matches": match, "expected": expected_normalized, "actual": actual_normalized})
        actual_notes = ""
        notes_error = None
        try:
            actual_notes = slide.notes_slide.notes_text_frame.text
        except Exception as exc:
            notes_error = f"{type(exc).__name__}: {exc}"
        normalized_notes = normalize_text(actual_notes)
        missing_notes_parts = []
        for field in ("notes", "transition"):
            expected_text = normalize_text(str(slide_plan.get(field, "")))
            if expected_text and expected_text not in normalized_notes:
                missing_notes_parts.append(field)
        for source in slide_plan.get("sources", []):
            if f"[{source}]" not in actual_notes:
                missing_notes_parts.append(f"source:{source}")
        is_backup = mapping.get("track") == "backup"
        duration = slide_plan.get("duration_seconds", 0)
        if is_backup and "backup; excluded" not in actual_notes:
            missing_notes_parts.append("backup timing")
        if not is_backup and f"{duration} seconds" not in actual_notes:
            missing_notes_parts.append("duration")
        if notes_error or missing_notes_parts:
            notes_errors.append({"page": page, "error": notes_error, "missing": missing_notes_parts})
        record["notes"] = {"characters": len(actual_notes), "matches": not notes_error and not missing_notes_parts,
                           "missing": missing_notes_parts, "error": notes_error}
        for element in mapping.get("shapes", []):
            if element.get("slot") or element.get("type") == "source_footer":
                continue
            shape_id = int(element.get("shape_id", -1))
            shape = shapes.get(shape_id)
            kind = element.get("type")
            error = None
            if shape is None:
                error = "saved shape id missing"
            elif kind == "table":
                if not getattr(shape, "has_table", False):
                    error = "shape is not an editable table"
                else:
                    expected_element = next((candidate for candidate in slide_plan.get("elements", [])
                                             if candidate.get("type") == "table" and
                                             int(candidate.get("_shape_id", shape_id)) == shape_id), None)
                    # Positional fallback preserves native table value comparison without changing the plan schema.
                    table_candidates = [candidate for candidate in slide_plan.get("elements", []) if candidate.get("type") == "table"]
                    element_index = [item for item in mapping.get("shapes", []) if item.get("type") == "table"].index(element)
                    expected_element = table_candidates[element_index] if element_index < len(table_candidates) else expected_element
                    if expected_element:
                        expected_rows = [[normalize_text(str(value)) for value in row] for row in expected_element.get("rows", [])]
                        actual_rows = [[normalize_text(cell.text) for cell in row.cells] for row in shape.table.rows]
                        if expected_rows != actual_rows:
                            error = {"table_values_differ": True, "expected": expected_rows, "actual": actual_rows}
            elif kind == "chart" and not getattr(shape, "has_chart", False):
                error = "shape is not a native editable chart"
            elif kind == "image" and not (hasattr(shape, "image") or int(shape.shape_type) == 13):
                error = "shape is not a picture"
            elif kind in {"text", "callout"} and not getattr(shape, "has_text_frame", False):
                error = "shape is not editable text"
            if error:
                element_errors.append({"page": page, "shape_id": shape_id, "type": kind, "error": error})
            record["elements"].append({"shape_id": shape_id, "type": kind, "matches": not bool(error), "error": error})
        footer_records = [item for item in mapping.get("shapes", []) if item.get("type") == "source_footer"]
        footer_ids = [int(item["shape_id"]) for item in footer_records]
        footer_ok = all(shape_id in shapes for shape_id in footer_ids) and bool(footer_ids)
        for footer in footer_records:
            number_shape = shapes.get(int(footer.get("page_number_shape_id", -1)))
            if number_shape is None or not getattr(number_shape, "has_text_frame", False) or number_shape.text_frame.text.strip() != str(page):
                footer_ok = False
        if not footer_ok:
            element_errors.append({"page": page, "type": "source_footer", "error": "actual source-footer or page-number shape id/text missing"})
        record["source_footer_present"] = footer_ok
        records.append(record)
    for name, errors in (("layout", layout_errors), ("slot_text", slot_errors), ("native_notes", notes_errors), ("elements", element_errors)):
        checks.append({"check": f"deck.actual_{name}_roundtrip", "result": "pass" if not errors else "fail", "detail": errors or "all planned pages match saved editable content"})
    report = {"status": "ok", "deck": deck_path.name, "deck_sha256": sha256(deck_path), "checks": checks, "slides": records,
              "summary": {"layout_errors": len(layout_errors), "slot_errors": len(slot_errors),
                          "notes_errors": len(notes_errors), "element_errors": len(element_errors)}}
    write_json(out / "deck-audit.json", report)
    return report
