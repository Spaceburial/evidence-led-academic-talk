"""Font discovery/substitution and conservative editable-text fit checks."""
from __future__ import annotations

import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

from .caseio import write_json

EMU_PER_POINT = 12700


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


@lru_cache(maxsize=1)
def font_inventory() -> list[dict[str, str]]:
    executable = shutil.which("fc-list")
    if not executable:
        return []
    try:
        result = subprocess.run([executable, "-f", "%{family}\t%{file}\n"], capture_output=True,
                                text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    records = []
    for line in result.stdout.splitlines():
        if "\t" not in line:
            continue
        family, path = line.rsplit("\t", 1)
        for name in family.split(","):
            records.append({"family": name.strip(), "path": path.strip()})
    return records


def resolve_font(requested: str | None) -> dict[str, Any]:
    inventory = font_inventory()
    if not requested:
        return {"requested": None, "selected": None, "path": None, "substituted": False,
                "status": "theme_inherited",
                "note": "No explicit font request; supplied theme fonts are retained. Final PDF/visual checks remain necessary."}
    normalized = _normalize(requested)
    exact = next((item for item in inventory if _normalize(item["family"]) == normalized), None)
    if exact:
        return {"requested": requested, "selected": exact["family"], "path": exact["path"],
                "substituted": False, "status": "available"}
    lowered = requested.lower()
    serif = any(word in lowered for word in ("times", "cambria", "serif", "宋", "明"))
    cjk = any(word in lowered for word in ("cjk", "hei", "song", "noto", "黑", "宋", "明"))
    if cjk:
        candidates = ["Noto Sans CJK SC", "Droid Sans Fallback", "WenQuanYi Zen Hei"]
    elif serif:
        candidates = ["Liberation Serif", "Carlito", "DejaVu Serif"]
    else:
        candidates = ["Carlito", "Liberation Sans", "Arial", "DejaVu Sans"]
    fallback = next((item for name in candidates for item in inventory if _normalize(item["family"]) == _normalize(name)), None)
    if not fallback:
        fallback = inventory[0] if inventory else None
    return {"requested": requested,
            "selected": fallback["family"] if fallback else None,
            "path": fallback["path"] if fallback else None,
            "substituted": True, "status": "substituted" if fallback else "unresolved",
            "candidate_order": candidates,
            "note": "Metric-compatible/system fallback selected and recorded; inspect glyphs and line wrapping in the final PDF."}


def _indexed_slides(presentation: Any, slides: list[Any] | None = None) -> list[tuple[int, Any]]:
    if slides is None:
        return list(enumerate(presentation.slides, 1))
    targets = {id(slide.part) for slide in slides}
    return [(index, slide) for index, slide in enumerate(presentation.slides, 1) if id(slide.part) in targets]


def apply_font(presentation: Any, family: str | None, slides: list[Any] | None = None) -> int:
    if not family:
        return 0
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    changed = 0
    for _, slide in _indexed_slides(presentation, slides):
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.name = family
                    properties = run._r.get_or_add_rPr()
                    east_asian = properties.find(qn("a:ea"))
                    if east_asian is None:
                        east_asian = OxmlElement("a:ea")
                        properties.append(east_asian)
                    east_asian.set("typeface", family)
                    changed += 1
    return changed


def _match_font_path() -> str | None:
    executable = shutil.which("fc-match")
    if executable:
        try:
            result = subprocess.run([executable, "-f", "%{file}", "sans-serif"], capture_output=True,
                                    text=True, timeout=10, check=False)
            if result.stdout.strip():
                return result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    records = font_inventory()
    return records[0]["path"] if records else None


def _tokens(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9_./%+\-]+|\s+|.", text, flags=re.DOTALL)


def _fit_shape(shape: Any, font_path: str | None) -> dict[str, Any]:
    from PIL import ImageFont
    frame = shape.text_frame
    width = max(1.0, (shape.width - frame.margin_left - frame.margin_right) / EMU_PER_POINT)
    height = max(1.0, (shape.height - frame.margin_top - frame.margin_bottom) / EMU_PER_POINT)
    title = False
    try:
        title = "title" in str(shape.placeholder_format.type).lower() and "sub" not in str(shape.placeholder_format.type).lower()
    except (AttributeError, ValueError):
        pass
    explicit = any(run.font.size is not None for paragraph in frame.paragraphs for run in paragraph.runs if run.text)
    required_height = 0.0
    maximum_width = 0.0
    for paragraph in frame.paragraphs:
        text = paragraph.text or ""
        sizes = [run.font.size.pt for run in paragraph.runs if run.text and run.font.size is not None]
        size = max(sizes) if sizes else (34.0 if title else 18.0)
        try:
            font = ImageFont.truetype(font_path, max(6, round(size))) if font_path else ImageFont.load_default()
            measure = lambda value: float(font.getlength(value))
        except Exception:
            measure = lambda value: len(value) * size * 0.55
        if frame.word_wrap:
            lines = 1
            line_width = 0.0
            for token in _tokens(text):
                token_width = measure(token)
                if line_width and line_width + token_width > width:
                    maximum_width = max(maximum_width, line_width)
                    lines += 1
                    line_width = token_width if not token.isspace() else 0.0
                else:
                    line_width += token_width
            maximum_width = max(maximum_width, line_width)
        else:
            lines = 1 + text.count("\n")
            maximum_width = max(maximum_width, measure(text))
        space_after = paragraph.space_after.pt if paragraph.space_after is not None else 0.0
        required_height += lines * size * 1.16 + space_after
    return {"shape_id": shape.shape_id, "shape_name": shape.name[:100], "explicit_font_size": explicit,
            "available_width_points": round(width, 2), "text_width_points": round(maximum_width, 2),
            "available_height_points": round(height, 2), "estimated_height_points": round(required_height, 2),
            "overflow": required_height > height * 1.08 or maximum_width > width * 1.08,
            "estimate": "Fontconfig/PIL approximation; final rendered-page inspection remains authoritative."}


def fit_text(presentation: Any, out: Path, slides: list[Any] | None = None) -> dict[str, Any]:
    font_path = _match_font_path()
    reductions = []
    records = []
    for pass_index in range(5):
        records = []
        for slide_index, slide in _indexed_slides(presentation, slides):
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape.text.strip():
                    record = _fit_shape(shape, font_path)
                    record["slide"] = slide_index
                    records.append(record)
        candidates = [record for record in records if record["overflow"] and record["explicit_font_size"]]
        if not candidates or pass_index >= 4:
            break
        candidate_ids = {(record["slide"], record["shape_id"]) for record in candidates}
        for slide_index, slide in _indexed_slides(presentation, slides):
            for shape in slide.shapes:
                if (slide_index, shape.shape_id) not in candidate_ids:
                    continue
                for paragraph in shape.text_frame.paragraphs:
                    for run in paragraph.runs:
                        if run.font.size is not None and run.font.size.pt > 7:
                            run.font.size = __import__("pptx.util", fromlist=["Pt"]).Pt(run.font.size.pt - 1)
                reductions.append({"slide": slide_index, "shape_id": shape.shape_id, "reduction_points": 1})
    unresolved = [record for record in records if record["overflow"] and record["explicit_font_size"]]
    inherited_risks = [record for record in records if record["overflow"] and not record["explicit_font_size"]]
    report = {"font_used_for_estimation": font_path, "reductions": reductions,
              "unresolved_explicit_overflow": unresolved, "inherited_font_overflow_risks": inherited_risks,
              "shapes": records,
              "note": "At most four 1-pt reductions are applied. AutoFit is never enabled. Inherited-theme risks need source-plan edits/template-aware review, not blanket font compression."}
    write_json(out / "text-fit.json", report)
    return report
