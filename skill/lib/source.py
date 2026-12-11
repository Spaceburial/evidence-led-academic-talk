"""Source extraction with physical-page provenance; no scientific paraphrasing."""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from .caseio import write_json


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u00ad", "")).strip()


def _pdf_with_pdftotext(path: Path, input_root: Path) -> list[dict[str, Any]]:
    executable = shutil.which("pdftotext")
    if not executable:
        return []
    try:
        result = subprocess.run(
            [executable, "-layout", "-enc", "UTF-8", str(path), "-"],
            capture_output=True, timeout=90, check=False,
        )
        if result.returncode != 0:
            return []
        text = result.stdout.decode("utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return []
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    relative = str(path.relative_to(input_root)) if path.is_relative_to(input_root) else str(path)
    return [{
        "material": relative,
        "page": index,
        "text": page.strip(),
        "normalized_text": normalize_text(page),
        "char_count": len(normalize_text(page)),
        "extractor": "pdftotext -layout",
    } for index, page in enumerate(pages, 1)]


def _pdf_with_fitz(path: Path, input_root: Path) -> list[dict[str, Any]]:
    try:
        import fitz
    except ImportError:
        return []
    relative = str(path.relative_to(input_root)) if path.is_relative_to(input_root) else str(path)
    pages = []
    try:
        with fitz.open(path) as document:
            for index, page in enumerate(document, 1):
                text = page.get_text("text")
                pages.append({
                    "material": relative, "page": index, "text": text.strip(),
                    "normalized_text": normalize_text(text), "char_count": len(normalize_text(text)),
                    "extractor": "pymupdf",
                })
    except Exception:
        return []
    return pages


def extract_pdf(path: Path, input_root: Path) -> list[dict[str, Any]]:
    pages = _pdf_with_pdftotext(path, input_root)
    if not pages or sum(page["char_count"] for page in pages) < 40:
        pages = _pdf_with_fitz(path, input_root) or pages
    return pages


def extract_pptx(path: Path, input_root: Path) -> list[dict[str, Any]]:
    relative = str(path.relative_to(input_root)) if path.is_relative_to(input_root) else str(path)
    pages = []
    try:
        from pptx import Presentation
        presentation = Presentation(str(path))
        for index, slide in enumerate(presentation.slides, 1):
            chunks = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text.strip():
                    chunks.append(shape.text.strip())
                if getattr(shape, "has_table", False):
                    for row in shape.table.rows:
                        chunks.append(" | ".join(cell.text for cell in row.cells))
            try:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    chunks.append("[Existing notes] " + notes)
            except (AttributeError, ValueError):
                pass
            text = "\n".join(chunks)
            pages.append({
                "material": relative, "page": index, "text": text,
                "normalized_text": normalize_text(text), "char_count": len(normalize_text(text)),
                "extractor": "python-pptx",
            })
    except Exception as exc:
        return [{"material": relative, "page": 1, "text": "", "normalized_text": "", "char_count": 0,
                 "extractor": f"python-pptx failed: {type(exc).__name__}: {exc}"}]
    return pages


def extract_docx(path: Path, input_root: Path) -> list[dict[str, Any]]:
    relative = str(path.relative_to(input_root)) if path.is_relative_to(input_root) else str(path)
    try:
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
        namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paragraphs = []
        for paragraph in root.findall(".//w:p", namespace):
            text = "".join(node.text or "" for node in paragraph.findall(".//w:t", namespace)).strip()
            if text:
                paragraphs.append(text)
        text = "\n".join(paragraphs)
    except Exception as exc:
        text = f"DOCX extraction failed: {type(exc).__name__}: {exc}"
    return [{"material": relative, "page": 1, "text": text, "normalized_text": normalize_text(text),
             "char_count": len(normalize_text(text)), "extractor": "OOXML XML (page breaks not inferred)"}]


def extract_text_like(path: Path, input_root: Path) -> list[dict[str, Any]]:
    relative = str(path.relative_to(input_root)) if path.is_relative_to(input_root) else str(path)
    try:
        if path.suffix.lower() in {".csv", ".tsv"}:
            delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.reader(stream, delimiter=delimiter))
            text = "\n".join(f"row {index}: " + " | ".join(row) for index, row in enumerate(rows, 1))
        else:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        text = f"Text extraction failed: {exc}"
    # Files without physical pages retain one locator page and explicit row/line numbers in the text.
    return [{"material": relative, "page": 1, "text": text, "normalized_text": normalize_text(text),
             "char_count": len(normalize_text(text)), "extractor": "UTF-8 text; page=1 is a logical locator"}]


def source_outline(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records = []
    caption = re.compile(r"(?i)^\s*((?:fig(?:ure)?|table)\s*[S]?\d+[\.:]?|(?:图|表)\s*[S]?\d+[\.:]?)")
    heading = re.compile(r"(?i)^\s*(abstract|introduction|methods?|methodology|results?|discussion|conclusions?|limitations?|references)\s*$")
    for page in pages:
        for line_number, line in enumerate(page["text"].splitlines(), 1):
            stripped = line.strip()
            if caption.match(stripped) or heading.match(stripped):
                records.append({"material": page["material"], "page": page["page"],
                                "line": line_number, "text": stripped[:500]})
    return records


def _render_low_text_pdf_pages(input_root: Path, work: Path, pages: list[dict[str, Any]], limit: int = 6) -> list[dict[str, Any]]:
    executable = shutil.which("pdftoppm")
    records = []
    if not executable:
        write_json(work / "source-visual-index.json", {"status": "unavailable", "reason": "pdftoppm not found", "rendered_pages": []})
        return records
    visual_dir = work / "source-visual"
    visual_dir.mkdir(parents=True, exist_ok=True)
    candidates = [page for page in pages if page.get("char_count", 0) < 40 and str(page.get("material", "")).lower().endswith(".pdf")]
    # Preserve source order and physical page numbers; cap work both for time and review attention.
    seen = set()
    unique = []
    for page in candidates:
        key = (page["material"], int(page["page"]))
        if key not in seen:
            seen.add(key)
            unique.append(page)
    for index, page in enumerate(unique[:limit], 1):
        material = input_root / page["material"]
        if not material.is_file():
            continue
        stem = visual_dir / f"source-{index:03d}-page-{int(page['page']):03d}"
        try:
            result = subprocess.run([executable, "-f", str(page["page"]), "-l", str(page["page"]),
                                     "-singlefile", "-scale-to", "1400", "-png", str(material), str(stem)],
                                    capture_output=True, timeout=45, check=False, env={**os.environ, "DISPLAY": "", "SAL_USE_VCLPLUGIN": "svp"})
            target = stem.with_suffix(".png")
            if result.returncode == 0 and target.is_file() and target.stat().st_size > 1000:
                records.append({"material": page["material"], "page": page["page"], "render": str(target),
                                "method": "pdftoppm single physical page; scale-to 1400",
                                "note": "Image is for direct visual inspection, not OCR or a substitute for a verbatim claim."})
        except (OSError, subprocess.SubprocessError):
            continue
    write_json(work / "source-visual-index.json", {"limit": limit, "eligible_low_text_pages": len(unique),
                                                   "rendered_pages": records,
                                                   "remaining_require_targeted_review": max(0, len(unique) - limit)})
    return records


def extract_sources(input_root: Path, work: Path) -> dict[str, Any]:
    pages: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    supported = {".pdf", ".pptx", ".docx", ".md", ".txt", ".csv", ".tsv"}
    paths = [path for path in sorted(input_root.rglob("*")) if path.is_file() and not path.is_symlink()]
    for path in paths:
        suffix = path.suffix.lower()
        if path.name.lower() in {"task.md", "case.json", "resources.yaml", "resources.yml"}:
            skipped.append({"path": str(path.relative_to(input_root)), "reason": "instruction/metadata, not scientific source"})
            continue
        if suffix not in supported:
            if suffix in {".json", ".yaml", ".yml"}:
                # Workorders and small structured data can still be material; task metadata is excluded above.
                if suffix == ".json":
                    pages.extend(extract_text_like(path, input_root))
                else:
                    skipped.append({"path": str(path.relative_to(input_root)), "reason": "configuration metadata"})
            else:
                skipped.append({"path": str(path.relative_to(input_root)), "reason": "unsupported source type"})
            continue
        if suffix == ".pdf":
            extracted = extract_pdf(path, input_root)
        elif suffix == ".pptx":
            extracted = extract_pptx(path, input_root)
        elif suffix == ".docx":
            extracted = extract_docx(path, input_root)
        else:
            extracted = extract_text_like(path, input_root)
        pages.extend(extracted)
        if not extracted or sum(item["char_count"] for item in extracted) < 40:
            warnings.append({"material": str(path.relative_to(input_root)),
                             "issue": "No usable text layer; inspect rendered pages/OCR before making claims."})
    visual_records = _render_low_text_pdf_pages(input_root, work, pages)
    # Keep duplicate basenames distinguishable by their input-relative material paths.
    write_json(work / "source_pages.json", pages)
    text_chunks = []
    for item in pages:
        text_chunks.append(f"\n===== MATERIAL: {item['material']} | PHYSICAL PAGE: {item['page']} =====\n{item['text']}\n")
    (work / "source_pages.txt").write_text("".join(text_chunks), encoding="utf-8")
    outline = source_outline(pages)
    write_json(work / "source_outline.json", outline)
    summary = {
        "page_count": len(pages),
        "materials": sorted(set(item["material"] for item in pages)),
        "characters": sum(item["char_count"] for item in pages),
        "warnings": warnings,
        "source_visuals": visual_records,
        "source_visual_index": str(work / "source-visual-index.json"),
        "skipped": skipped,
        "note": "Physical PDF/deck pages start at 1. Non-paginated text uses page=1 plus row/line locators.",
    }
    write_json(work / "source_index.json", summary)
    return {"pages": pages, "summary": summary, "outline": outline}
