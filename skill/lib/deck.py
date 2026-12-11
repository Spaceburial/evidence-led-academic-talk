"""Template-native editable slide assembly and explicit shape/evidence mapping."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from .caseio import find_material, write_json
from .audit_deck import audit_saved_deck
from .evidence import evidence_by_id
from .fonts import apply_font, fit_text, resolve_font

EMU = 914400


def _inches(box: dict[str, Any], default: tuple[float, float, float, float]) -> tuple[Any, Any, Any, Any]:
    from pptx.util import Inches
    values = [box.get(key, value) for key, value in zip(("x", "y", "w", "h"), default)]
    return tuple(Inches(float(value)) for value in values)


def _zip_hashes(path: Path, prefixes: tuple[str, ...]) -> dict[str, str]:
    hashes = {}
    try:
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.startswith(prefixes) and not name.endswith("/"):
                    hashes[name] = hashlib.sha256(archive.read(name)).hexdigest()
    except (OSError, zipfile.BadZipFile):
        pass
    return hashes


def _selected_part_hashes(path: Path | None, names: set[str]) -> dict[str, str]:
    if path is None or not names:
        return {}
    hashes = {}
    with zipfile.ZipFile(path) as archive:
        available = set(archive.namelist())
        for name in sorted(names & available):
            hashes[name] = hashlib.sha256(archive.read(name)).hexdigest()
    return hashes


def _relationship_part(part_name: str) -> str:
    path = Path(part_name)
    return str(path.parent / "_rels" / (path.name + ".rels"))


def inspect_presentation(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        from pptx import Presentation
        presentation = Presentation(str(source))
    except Exception as exc:
        return {"file": str(source), "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
    masters = []
    for master_index, master in enumerate(presentation.slide_masters):
        layouts = []
        for layout_index, layout in enumerate(master.slide_layouts):
            placeholders = [{
                "idx": shape.placeholder_format.idx,
                "name": shape.name,
                "type": str(shape.placeholder_format.type),
                "box_inches": [round(shape.left / EMU, 3), round(shape.top / EMU, 3),
                               round(shape.width / EMU, 3), round(shape.height / EMU, 3)],
            } for shape in layout.placeholders]
            layouts.append({"layout_index": layout_index, "name": layout.name,
                            "part": str(layout.part.partname), "placeholders": placeholders})
        masters.append({"master_index": master_index, "part": str(master.part.partname), "layouts": layouts})
    slides = []
    for index, slide in enumerate(presentation.slides, 1):
        slides.append({
            "slide": index,
            "layout": slide.slide_layout.name,
            "layout_part": str(slide.slide_layout.part.partname),
            "shapes": [{"shape_id": shape.shape_id, "name": shape.name,
                        "type": str(shape.shape_type),
                        "text": shape.text[:240] if hasattr(shape, "text") else "",
                        "box_inches": [round(shape.left / EMU, 3), round(shape.top / EMU, 3),
                                       round(shape.width / EMU, 3), round(shape.height / EMU, 3)]}
                       for shape in slide.shapes],
        })
    return {
        "file": str(source), "status": "ok", "slide_width_inches": presentation.slide_width / EMU,
        "slide_height_inches": presentation.slide_height / EMU, "slide_count": len(presentation.slides),
        "masters": masters, "slides": slides,
        "part_hashes": _zip_hashes(source, ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")),
    }


def _layout_candidates(presentation: Any):
    for master_index, master in enumerate(presentation.slide_masters):
        for layout_index, layout in enumerate(master.slide_layouts):
            yield master_index, layout_index, layout


def choose_layout(presentation: Any, slide_plan: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    requested = slide_plan.get("layout", slide_plan.get("layout_name"))
    candidates = list(_layout_candidates(presentation))
    if isinstance(requested, list) and len(requested) == 2:
        master_index, layout_index = map(int, requested)
        return presentation.slide_masters[master_index].slide_layouts[layout_index], {
            "requested": requested, "selection": "master/layout index"}
    if isinstance(requested, int):
        return presentation.slide_layouts[requested], {"requested": requested, "selection": "global layout index"}
    if isinstance(requested, str) and requested.strip():
        exact = [entry for entry in candidates if entry[2].name == requested]
        partial = [entry for entry in candidates if requested.lower() in entry[2].name.lower()]
        matches = exact or partial
        if matches:
            master_index, layout_index, layout = matches[0]
            return layout, {"requested": requested, "selection": "layout name", "ambiguous_matches": len(matches)}
    role = str(slide_plan.get("role", "content")).lower()
    terms = (["title slide", "标题幻灯片"] if role == "title" else
             ["section header", "节标题"] if role in {"section", "divider"} else
             ["title and content", "标题和内容", "content"])
    for term in terms:
        matches = [entry for entry in candidates if term in entry[2].name.lower()]
        if matches:
            master_index, layout_index, layout = matches[0]
            return layout, {"requested": None, "selection": f"role fallback: {term}"}
    if candidates:
        master_index, layout_index, layout = candidates[min(1, len(candidates) - 1)]
        return layout, {"requested": requested, "selection": "positional fallback"}
    return presentation.slide_layouts[0], {"requested": requested, "selection": "default layout"}


def _placeholder_score(shape: Any, semantic: str) -> int:
    try:
        kind = str(shape.placeholder_format.type).lower()
    except (AttributeError, ValueError):
        return -1
    name = shape.name.lower()
    score = 0
    if semantic == "title":
        if "title" in kind and "sub" not in kind: score += 5
        if "title" in name and "sub" not in name: score += 3
    elif semantic == "subtitle":
        if "subtitle" in kind or "subtitle" in name: score += 6
    elif semantic in {"body", "content"}:
        if any(word in kind for word in ("body", "object")): score += 5
        if any(word in name for word in ("body", "content", "text", "正文", "内容")): score += 3
        if "title" in kind: score -= 10
    return score


def fill_slots(slide: Any, slide_plan: dict[str, Any], font_size: int = 18) -> tuple[list[dict[str, Any]], list[str]]:
    slots = dict(slide_plan.get("slots", {}))
    slots.setdefault("title", slide_plan.get("title", slide_plan.get("claim", "")))
    if "body" not in slots and slide_plan.get("bullets"):
        slots["body"] = slide_plan["bullets"]
    records, warnings = [], []
    used = set()
    for semantic, content in slots.items():
        target = None
        if str(semantic).isdigit():
            target = next((shape for shape in slide.placeholders if shape.placeholder_format.idx == int(semantic)), None)
        else:
            ranked = sorted((( _placeholder_score(shape, semantic), shape) for shape in slide.placeholders),
                            key=lambda pair: pair[0], reverse=True)
            if ranked and ranked[0][0] > 0:
                target = ranked[0][1]
        if target is None:
            warnings.append(f"placeholder not found for slot {semantic}; no fallback text inserted")
            continue
        used.add(target.shape_id)
        if not target.has_text_frame:
            warnings.append(f"slot {semantic} placeholder idx={target.placeholder_format.idx} is not textual")
            continue
        frame = target.text_frame
        frame.clear()
        frame.word_wrap = True
        values = content if isinstance(content, list) else [content]
        for index, value in enumerate(values):
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.text = str(value)
            if semantic == "body":
                paragraph.level = 0
                paragraph.space_after = 8
                for run in paragraph.runs:
                    run.font.size = __import__("pptx.util", fromlist=["Pt"]).Pt(font_size)
        records.append({"slot": semantic, "shape_id": target.shape_id,
                        "placeholder_idx": target.placeholder_format.idx, "shape_name": target.name})
    return records, warnings


def _pdf_image(material: Path, page: int, crop: list[float] | None, target: Path) -> dict[str, Any]:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        import fitz
        with fitz.open(material) as document:
            pdf_page = document[page - 1]
            clip = None
            if crop and len(crop) == 4:
                if all(0 <= float(value) <= 1 for value in crop):
                    rect = pdf_page.rect
                    clip = fitz.Rect(rect.x0 + crop[0] * rect.width, rect.y0 + crop[1] * rect.height,
                                     rect.x0 + crop[2] * rect.width, rect.y0 + crop[3] * rect.height)
                else:
                    clip = fitz.Rect(*map(float, crop))
            pixmap = pdf_page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=clip, alpha=False)
            pixmap.save(target)
        return {"renderer": "pymupdf", "page": page, "crop": crop, "output": target.name}
    except ImportError:
        pass
    executable = shutil.which("pdftoppm")
    if not executable:
        raise RuntimeError("PDF image extraction requires pymupdf or pdftoppm")
    prefix = target.with_suffix("")
    subprocess.run([executable, "-f", str(page), "-l", str(page), "-r", "170", "-png", "-singlefile",
                    str(material), str(prefix)], check=True, capture_output=True, timeout=90)
    if crop and len(crop) == 4:
        from PIL import Image
        with Image.open(target) as image:
            width, height = image.size
            if all(0 <= float(value) <= 1 for value in crop):
                pixels = [crop[0] * width, crop[1] * height, crop[2] * width, crop[3] * height]
            else:
                # A point-space crop without pymupdf is rejected rather than silently mis-scaled.
                raise RuntimeError("point-space crop requires pymupdf; use normalized [0..1] crop")
            image.crop(tuple(map(int, pixels))).save(target)
    return {"renderer": "pdftoppm", "page": page, "crop": crop, "output": target.name}


def add_picture_contain(slide: Any, image_path: Path, box: dict[str, Any], default: tuple[float, float, float, float]):
    from PIL import Image
    from pptx.util import Inches
    x, y, w, h = [float(box.get(key, value)) for key, value in zip(("x", "y", "w", "h"), default)]
    with Image.open(image_path) as image:
        width, height = image.size
    scale = min(w / width, h / height)
    draw_width, draw_height = width * scale, height * scale
    left, top = x + (w - draw_width) / 2, y + (h - draw_height) / 2
    return slide.shapes.add_picture(str(image_path), Inches(left), Inches(top), Inches(draw_width), Inches(draw_height))


def add_element(slide: Any, element: dict[str, Any], input_root: Path, assets: Path, index: int,
                default_box: tuple[float, float, float, float]) -> tuple[Any, dict[str, Any]]:
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt
    kind = element.get("type", "text")
    box = element.get("box", {})
    provenance: dict[str, Any] = {"type": kind, "sources": element.get("sources", [])}
    if kind == "image":
        if element.get("path"):
            image = find_material(input_root, element["path"])
            if image is None:
                raise FileNotFoundError(element["path"])
            extraction = {"renderer": "source image"}
        else:
            material_name = element.get("material")
            material = find_material(input_root, str(material_name))
            if material is None:
                raise FileNotFoundError(str(material_name))
            image = assets / f"source-{index}.png"
            extraction = _pdf_image(material, int(element["page"]), element.get("crop"), image)
        shape = add_picture_contain(slide, image, box, default_box)
        provenance.update(extraction)
    elif kind == "table":
        rows = element.get("rows", [])
        if not rows or not isinstance(rows[0], list):
            raise ValueError("table element requires rows: [[...], ...]")
        x, y, w, h = _inches(box, default_box)
        shape = slide.shapes.add_table(len(rows), max(len(row) for row in rows), x, y, w, h)
        for row_index, row in enumerate(rows):
            for column_index, value in enumerate(row):
                cell = shape.table.cell(row_index, column_index)
                cell.text = str(value)
                for paragraph in cell.text_frame.paragraphs:
                    for run in paragraph.runs:
                        run.font.size = Pt(13 if row_index else 14)
                        run.font.bold = row_index == 0
        provenance["rows"] = len(rows)
    elif kind == "chart":
        from pptx.chart.data import CategoryChartData
        from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
        chart_data = CategoryChartData()
        chart_data.categories = [str(value) for value in element.get("categories", [])]
        for series in element.get("series", []):
            chart_data.add_series(str(series.get("name", "series")), series.get("values", []))
        chart_kind = {"bar": XL_CHART_TYPE.BAR_CLUSTERED, "line": XL_CHART_TYPE.LINE_MARKERS,
                      "column": XL_CHART_TYPE.COLUMN_CLUSTERED}.get(element.get("chart", "column"),
                                                                    XL_CHART_TYPE.COLUMN_CLUSTERED)
        x, y, w, h = _inches(box, default_box)
        shape = slide.shapes.add_chart(chart_kind, x, y, w, h, chart_data)
        shape.chart.has_legend = len(element.get("series", [])) > 1
        if shape.chart.has_legend:
            shape.chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        shape.chart.has_title = bool(element.get("label"))
        if shape.chart.has_title:
            shape.chart.chart_title.text_frame.text = str(element["label"])
        provenance["native_chart"] = True
    else:
        x, y, w, h = _inches(box, default_box)
        shape = slide.shapes.add_textbox(x, y, w, h)
        frame = shape.text_frame
        frame.clear()
        frame.word_wrap = True
        frame.text = str(element.get("text", ""))
        for paragraph in frame.paragraphs:
            for run in paragraph.runs:
                run.font.size = Pt(float(element.get("font_size", 16)))
                run.font.color.rgb = RGBColor(31, 41, 55)
        provenance["editable_text"] = True
    provenance["shape_id"] = shape.shape_id
    provenance["shape_name"] = shape.name
    provenance["box_inches"] = [round(shape.left / EMU, 3), round(shape.top / EMU, 3),
                                round(shape.width / EMU, 3), round(shape.height / EMU, 3)]
    return shape, provenance


def _source_footer(slide_plan: dict[str, Any], catalog: dict[str, dict[str, Any]]) -> str:
    parts = []
    for source in slide_plan.get("sources", []):
        item = catalog.get(str(source), {})
        material = Path(str(item.get("material", "source"))).name
        parts.append(f"[{source}] {material} p.{item.get('page', '?')} {item.get('locator', '')}".strip())
    if len(parts) > 2:
        parts = parts[:2] + [f"+{len(parts) - 2} more evidence records in notes/page-evidence.json"]
    strength = slide_plan.get("evidence_strength", slide_plan.get("strength", ""))
    prefix = f"Evidence strength: {strength} | " if strength else ""
    return prefix + "  ".join(parts)


FOOTER_NAME = "EvidenceLedgerSourceFooter"
PAGE_NUMBER_NAME = "EvidenceLedgerPageNumber"


def remove_generated_footers(slide: Any) -> None:
    for shape in list(slide.shapes):
        if shape.name in {FOOTER_NAME, PAGE_NUMBER_NAME}:
            shape.element.getparent().remove(shape.element)


def add_footer(slide: Any, text: str, presentation: Any, page: int) -> tuple[Any, Any]:
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt
    remove_generated_footers(slide)
    width = presentation.slide_width / EMU
    height = presentation.slide_height / EMU
    shape = slide.shapes.add_textbox(Inches(0.45), Inches(height - 0.36), Inches(width - 1.05), Inches(0.23))
    shape.name = FOOTER_NAME
    frame = shape.text_frame
    frame.clear()
    frame.text = text[:190] + ("…" if len(text) > 190 else "")
    for paragraph in frame.paragraphs:
        for run in paragraph.runs:
            run.font.size = Pt(8.5)
            run.font.color.rgb = RGBColor(75, 85, 99)
    number = slide.shapes.add_textbox(Inches(width - 0.52), Inches(height - 0.37), Inches(0.3), Inches(0.24))
    number.name = PAGE_NUMBER_NAME
    number.text_frame.text = str(page)
    for paragraph in number.text_frame.paragraphs:
        for run in paragraph.runs:
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(75, 85, 99)
    return shape, number


def set_notes(slide: Any, slide_plan: dict[str, Any], catalog: dict[str, dict[str, Any]]) -> str:
    source_lines = []
    for identifier in slide_plan.get("sources", []):
        item = catalog.get(str(identifier), {})
        source_lines.append(f"[{identifier}] {item.get('material')} p.{item.get('page')} — {item.get('locator', '')}; "
                            f"scope: {item.get('scope', 'see source')}")
    is_backup = slide_plan.get("backup") or slide_plan.get("role") == "backup" or slide_plan.get("track") == "backup"
    duration = "backup; excluded" if is_backup else f"{slide_plan.get('duration_seconds', 0)} seconds"
    notes = [f"TIMING: {duration}", "", str(slide_plan.get("notes", "")).strip()]
    if slide_plan.get("transition"):
        notes += ["", "TRANSITION: " + str(slide_plan["transition"]).strip()]
    notes += ["", "SOURCES:", *source_lines]
    text = "\n".join(notes).strip()
    slide.notes_slide.notes_text_frame.text = text
    return text


def remove_all_slides(presentation: Any) -> None:
    slide_ids = presentation.slides._sldIdLst
    for slide_id in list(slide_ids):
        presentation.part.drop_rel(slide_id.rId)
        slide_ids.remove(slide_id)


def build_presentation(plan: dict[str, Any], input_root: Path, out: Path, work: Path) -> dict[str, Any]:
    try:
        from pptx import Presentation
        from pptx.util import Inches
    except ImportError as exc:
        return {"status": "failed", "checks": [{"check": "dependency.python-pptx", "result": "fail",
                "detail": "python-pptx is required for editable PPTX; no network installation attempted"}]}
    out.mkdir(parents=True, exist_ok=True)
    assets = work / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    deck_plan = plan.get("deck", {}) if isinstance(plan.get("deck"), dict) else {}
    template_name = deck_plan.get("template", plan.get("template"))
    template = find_material(input_root, str(template_name)) if template_name else None
    if template is None:
        candidates = sorted(input_root.rglob("*.pptx"))
        template = candidates[0] if candidates else None
    base = template or None
    presentation = Presentation(str(base)) if base else Presentation()
    before_hashes = _zip_hashes(base, ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")) if base else {}
    mode = deck_plan.get("mode", "rebuild")
    original_slide_parts = {}
    if base and mode == "edit":
        for original_slide in presentation.slides:
            slide_part = str(original_slide.part.partname).lstrip("/")
            names = {slide_part, _relationship_part(slide_part)}
            if original_slide.has_notes_slide:
                notes_part = str(original_slide.notes_slide.part.partname).lstrip("/")
                names.update({notes_part, _relationship_part(notes_part)})
            original_slide_parts[slide_part] = sorted(names)
        before_slide_hashes = _selected_part_hashes(base, {name for names in original_slide_parts.values() for name in names})
    else:
        before_slide_hashes = {}
    if not base:
        presentation.slide_width = Inches(13.333333)
        presentation.slide_height = Inches(7.5)
    layout_inspection = inspect_presentation(base) if base else inspect_presentation_from_object(presentation)
    write_json(out / "layout_map.json", layout_inspection)
    if mode != "edit":
        remove_all_slides(presentation)
    catalog = evidence_by_id(plan)
    mappings = []
    outlines = []
    pages = []
    script = ["# Speaker script\n"]
    changes = []
    warnings = []
    touched_slides = []
    slides_plan = plan.get("slides", []) if isinstance(plan.get("slides"), list) else []
    for index, slide_plan in enumerate(slides_plan, 1):
        page = int(slide_plan.get("page", index))
        existing = None
        if mode == "edit" and slide_plan.get("existing_slide"):
            existing = presentation.slides[int(slide_plan["existing_slide"]) - 1]
            slide = existing
            layout = slide.slide_layout
            selection = {"selection": "existing slide retained", "existing_slide": int(slide_plan["existing_slide"])}
        else:
            layout, selection = choose_layout(presentation, slide_plan)
            slide = presentation.slides.add_slide(layout)
        touched_slides.append(slide)
        slot_shapes, slot_warnings = fill_slots(slide, slide_plan, int(deck_plan.get("body_font_size", 18)))
        warnings.extend(f"slide {page}: {warning}" for warning in slot_warnings)
        shape_bindings = [{"page": page, "slot": item["slot"], "shape_id": item["shape_id"],
                           "placeholder_idx": item["placeholder_idx"],
                           "sources": slide_plan.get("slot_sources", {}).get(item["slot"], slide_plan.get("sources", []))}
                          for item in slot_shapes]
        elements = []
        for element_index, element in enumerate(slide_plan.get("elements", []), 1):
            try:
                shape, record = add_element(slide, element, input_root, assets, f"{page}-{element_index}",
                                            (6.8, 1.55, 5.85, 4.9))
                elements.append(record)
                shape_bindings.append({"page": page, **record})
            except Exception as exc:
                warnings.append(f"slide {page} element {element_index} failed: {type(exc).__name__}: {exc}")
                changes.append({"file": "deck.pptx", "change": f"omitted slide {page} element {element_index}",
                                "reason": f"rendering error: {exc}"})
        footer, page_number = add_footer(slide, _source_footer(slide_plan, catalog), presentation, page)
        footer_record = {"page": page, "type": "source_footer", "shape_id": footer.shape_id,
                         "page_number_shape_id": page_number.shape_id,
                         "sources": slide_plan.get("sources", [])}
        shape_bindings.append(footer_record)
        notes = set_notes(slide, slide_plan, catalog)
        duration = slide_plan.get("duration_seconds", 0)
        outline = {key: slide_plan.get(key) for key in
                   ("page", "role", "title", "claim", "choice", "evidence_strength", "sources", "notes", "transition", "duration_seconds")}
        outline["evidence_strength"] = slide_plan.get("evidence_strength", slide_plan.get("strength"))
        outline["backup"] = bool(slide_plan.get("backup") or slide_plan.get("role") == "backup" or slide_plan.get("track") == "backup")
        outline["track"] = "backup" if outline["backup"] else "main"
        outline["evidence"] = [catalog[source] for source in slide_plan.get("sources", []) if source in catalog]
        outlines.append(outline)
        mappings.append({"page": page, "role": outline["role"], "title": outline["title"],
                         "claim": slide_plan.get("claim", slide_plan.get("title")),
                         "choice": slide_plan.get("choice"), "evidence_strength": outline["evidence_strength"],
                         "track": outline["track"], "duration_seconds": duration,
                         "sources": slide_plan.get("sources", []), "evidence": outline["evidence"],
                         "layout": layout.name, "layout_part": str(layout.part.partname),
                         "layout_selection": selection, "slots": slot_shapes, "shapes": shape_bindings,
                         "notes_characters": len(notes)})
        pages.append({"page": page, "layout": layout.name, "slots": slide_plan.get("slots", {
            "title": slide_plan.get("title", ""), "body": slide_plan.get("bullets", [])}),
            "elements": elements, "sources": slide_plan.get("sources", [])})
        script.extend([f"\n## Page {page} — {slide_plan.get('title', '')}\n",
                       f"**Time:** {duration if not outline['backup'] else 'backup (not timed)'} s\n",
                       str(slide_plan.get("notes", "")) + "\n",
                       (f"**Transition:** {slide_plan['transition']}\n" if slide_plan.get("transition") else ""),
                       "**Sources:** " + "; ".join(f"[{source}] {catalog.get(source, {}).get('material')} p.{catalog.get(source, {}).get('page')}"
                                                    for source in slide_plan.get("sources", [])) + "\n"])
    font_record = resolve_font(deck_plan.get("font_family"))
    runs_changed = apply_font(presentation, font_record.get("selected"), touched_slides)
    font_record["text_runs_configured"] = runs_changed
    write_json(out / "font-record.json", font_record)
    fit_report = fit_text(presentation, out, touched_slides)
    if fit_report["reductions"]:
        changes.append({"file": "deck.pptx", "change": f"reduced explicit font sizes in {len(fit_report['reductions'])} shape-steps by at most 4 pt",
                        "reason": "estimated text overflow; see text-fit.json and final visual review"})
    filename = deck_plan.get("filename", "deck.pptx")
    if not filename.lower().endswith(".pptx"):
        filename += ".pptx"
    deck_path = out / Path(filename).name
    presentation.save(str(deck_path))
    after_hashes = _zip_hashes(deck_path, ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/"))
    original_part_names = list(original_slide_parts)
    edited_parts = {original_part_names[int(item["existing_slide"]) - 1] for item in slides_plan
                    if mode == "edit" and item.get("existing_slide") and 0 < int(item["existing_slide"]) <= len(original_part_names)}
    untouched_parts = set(original_slide_parts) - edited_parts
    untouched_names = {name for part in untouched_parts for name in original_slide_parts[part]}
    after_slide_hashes = _selected_part_hashes(deck_path, untouched_names)
    untouched_differences = sorted(name for name in untouched_names
                                   if after_slide_hashes.get(name) != before_slide_hashes.get(name))
    scoped_edit_passed = not untouched_differences if mode == "edit" else None
    integrity = {
        "base_template": str(base) if base else None,
        "mode": mode,
        "part_count_before": len(before_hashes), "part_count_after": len(after_hashes),
        "unchanged_parts": sorted(name for name in before_hashes if after_hashes.get(name) == before_hashes[name]),
        "changed_or_missing_original_parts": sorted(name for name in before_hashes
                                                    if after_hashes.get(name) != before_hashes[name]),
        "additional_parts": sorted(name for name in after_hashes if name not in before_hashes),
        "passed": bool(before_hashes) and all(after_hashes.get(name) == value for name, value in before_hashes.items()) if base else None,
        "edited_slide_parts": sorted(edited_parts), "untouched_slide_parts": sorted(untouched_parts),
        "untouched_parts_checked": sorted(untouched_names),
        "changed_or_missing_untouched_parts": untouched_differences,
        "scoped_edit_passed": scoped_edit_passed,
    }
    write_json(out / "outline.json", outlines)
    write_json(out / "pages.json", pages)
    write_json(out / "page-evidence.json", mappings)
    write_json(out / "layout-map-applied.json", mappings)
    write_json(out / "template-integrity.json", integrity)
    outline_pages = {int(item["page"]): item for item in outlines}
    qa_export = []
    for item in plan.get("qa", []):
        if not isinstance(item, dict):
            continue
        enriched = dict(item)
        try:
            support_page = int(item.get("slide", item.get("support_slide")))
        except (TypeError, ValueError):
            support_page = 0
        support = outline_pages.get(support_page, {})
        enriched["support_slide_title"] = support.get("title")
        enriched["support_track"] = support.get("track")
        enriched["evidence"] = [catalog[source] for source in item.get("sources", []) if source in catalog]
        if item.get("backup_slide"):
            try:
                backup_page = int(item["backup_slide"])
            except (TypeError, ValueError):
                backup_page = 0
            enriched["backup_slide_title"] = outline_pages.get(backup_page, {}).get("title")
            enriched["backup_slide_track"] = outline_pages.get(backup_page, {}).get("track")
        qa_export.append(enriched)
    write_json(out / "qa.json", qa_export)
    write_json(out / "changes.json", changes)
    (out / "speaker_script.md").write_text("\n".join(script), encoding="utf-8")
    tradeoff_lines = ["# Selection and tradeoffs", "",
                      "Main-track pages and timings are driven by the stated audience, goal and time limit. Backup pages are excluded from talk timing.", ""]
    for item in plan.get("tradeoffs", []):
        references = item.get("sources", [])
        if not isinstance(references, list):
            references = [references] if references else []
        resolved = [f"[{source}] {catalog.get(source, {}).get('material', 'unknown')} p.{catalog.get(source, {}).get('page', '?')} — {catalog.get(source, {}).get('locator', 'locator required')}"
                    for source in references]
        tradeoff_lines.extend([f"## Omitted or moved: {item.get('omitted', 'unspecified')}",
                               f"- **Reason:** {item.get('reason', '')}",
                               f"- **Destination:** {item.get('destination', 'not presented')}",
                               f"- **Evidence:** {' ; '.join(resolved) if resolved else item.get('evidence', 'no evidence assigned; see uncertainty')}", ""])
    (out / "tradeoffs.md").write_text("\n".join(tradeoff_lines), encoding="utf-8")
    brief = plan.get("brief", {})
    write_json(out / "audience.json", {
        "goal": brief.get("goal"), "presentation_type": brief.get("presentation_type"),
        "audience_profile": brief.get("audience_profile"), "selection_strategy": brief.get("selection_strategy"),
        "duration_seconds": brief.get("duration_seconds"), "slide_limit": brief.get("slide_limit"),
        "slide_count_convention": brief.get("slide_count_convention", "all_slides"),
        "page_choices": [{"page": item["page"], "title": item["title"], "choice": item.get("choice"),
                          "role": item.get("role"), "track": item.get("track")} for item in outlines],
    })
    deck_audit = audit_saved_deck(plan, deck_path, out)
    checks = list(deck_audit.get("checks", []))
    checks.extend([{"check": "artifact.editable_pptx", "result": "pass" if deck_path.stat().st_size > 10000 else "fail",
               "detail": f"{deck_path.name}: {deck_path.stat().st_size} bytes"},
              {"check": "template.master_layout_theme_unchanged",
               "result": ("pass" if integrity["passed"] else "fail") if base else "not_applicable",
               "detail": integrity["changed_or_missing_original_parts"] or
                         {"original_parts": "unchanged", "additional_parts": integrity["additional_parts"],
                          "note": "A notes master/theme may be added when native speaker notes are created; supplied parts remain unchanged."}},
              {"check": "deck.untouched_slide_parts",
               "result": ("pass" if scoped_edit_passed else "fail") if mode == "edit" else "not_applicable",
               "detail": {"edited_slide_parts": sorted(edited_parts), "untouched_slide_parts": sorted(untouched_parts),
                          "differences": untouched_differences,
                          "scope": "In edit/adapt mode, untouched original slide XML, slide relationships and existing notes parts must remain byte-identical."}},
              {"check": "deck.shape_level_evidence", "result": "pass" if mappings and not any(w.startswith("slide") for w in warnings) else "fail",
               "detail": warnings or f"{len(mappings)} slides mapped to native shape ids"},
              {"check": "deck.native_notes", "result": "pass" if all(item["notes_characters"] > 30 for item in mappings) else "fail",
               "detail": "native notes include spoken guidance, transition, timing and sources"},
              {"check": "font.request_resolved",
               "result": "not_applicable" if font_record["status"] == "theme_inherited" else ("fail" if font_record["status"] == "unresolved" else "pass"),
               "detail": font_record},
              {"check": "deck.estimated_text_fit",
               "result": "fail" if fit_report["unresolved_explicit_overflow"] else "pass",
               "detail": {"unresolved": fit_report["unresolved_explicit_overflow"],
                          "inherited_theme_risks_requiring_visual_review": fit_report["inherited_font_overflow_risks"],
                          "reduction_steps": len(fit_report["reductions"]), "auto_fit_enabled": False}}])
    return {"status": "ok", "deck_path": deck_path, "checks": checks, "warnings": warnings,
            "template_integrity": integrity, "slide_count": len(mappings)}


def inspect_presentation_from_object(presentation: Any) -> dict[str, Any]:
    masters = []
    for master_index, master in enumerate(presentation.slide_masters):
        layouts = []
        for layout_index, layout in enumerate(master.slide_layouts):
            layouts.append({"layout_index": layout_index, "name": layout.name, "part": str(layout.part.partname),
                            "placeholders": [{"idx": shape.placeholder_format.idx, "name": shape.name,
                                              "type": str(shape.placeholder_format.type)}
                                             for shape in layout.placeholders]})
        masters.append({"master_index": master_index, "layouts": layouts})
    return {"file": None, "status": "ok", "slide_count": len(presentation.slides), "masters": masters,
            "part_hashes": {}, "note": "No supplied PPTX; built-in default master is an explicit fallback."}
