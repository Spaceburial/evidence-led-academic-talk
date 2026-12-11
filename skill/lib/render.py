"""Render the final PPTX itself, rasterize every page, and record honest failures."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .caseio import sha256, write_json


def _pdf_page_count(path: Path) -> int:
    try:
        import fitz
        with fitz.open(path) as document:
            return len(document)
    except ImportError:
        pass
    except Exception:
        return 0
    executable = shutil.which("pdfinfo")
    if executable:
        try:
            result = subprocess.run([executable, str(path)], capture_output=True, text=True, timeout=20, check=False)
            match = re.search(r"^Pages:\s+(\d+)", result.stdout, re.MULTILINE)
            return int(match.group(1)) if match else 0
        except (OSError, subprocess.SubprocessError):
            return 0
    return 0


def export_pdf(deck: Path, out: Path, work: Path) -> tuple[Path | None, dict[str, Any]]:
    executable = shutil.which("libreoffice") or shutil.which("soffice")
    expected = out / (deck.stem + ".pdf")
    if not executable:
        return None, {"renderer": "missing", "result": "fail",
                      "detail": "LibreOffice/soffice unavailable; editable PPTX retained, no fabricated preview"}
    profile = Path(tempfile.mkdtemp(prefix="q8-lo-profile-", dir=work))
    environment = dict(os.environ)
    environment.pop("DISPLAY", None)
    environment.update({"HOME": str(profile), "SAL_USE_VCLPLUGIN": "svp"})
    command = [executable, f"-env:UserInstallation={profile.resolve().as_uri()}", "--headless", "--nologo",
               "--nodefault", "--nofirststartwizard", "--convert-to", "pdf", "--outdir", str(out), str(deck)]
    try:
        if expected.exists():
            expected.unlink()
        result = subprocess.run(command, capture_output=True, text=True, timeout=150, check=False, env=environment)
        detail = (result.stdout + "\n" + result.stderr).strip()[-2500:]
        if result.returncode == 0 and expected.is_file() and expected.stat().st_size > 1000:
            return expected, {"renderer": "libreoffice", "result": "pass", "command_returncode": result.returncode,
                              "detail": detail, "isolated_profile": True}
        return None, {"renderer": "libreoffice", "result": "fail", "command_returncode": result.returncode,
                      "detail": detail or "PDF was not created"}
    except subprocess.TimeoutExpired:
        return None, {"renderer": "libreoffice", "result": "fail", "detail": "conversion timed out after 150 s"}
    except OSError as exc:
        return None, {"renderer": "libreoffice", "result": "fail", "detail": str(exc)}


def rasterize(pdf: Path, out: Path) -> tuple[list[Path], dict[str, Any]]:
    for old in out.glob("page-*.png"):
        old.unlink()
    executable = shutil.which("pdftoppm")
    record: dict[str, Any]
    try:
        if executable:
            prefix = out / "raster"
            result = subprocess.run([executable, "-r", "110", "-png", str(pdf), str(prefix)],
                                    capture_output=True, text=True, timeout=150, check=False)
            images = sorted(out.glob("raster-*.png"), key=lambda p: int(re.search(r"(\d+)$", p.stem).group(1)))
            if result.returncode != 0 or not images:
                return [], {"rasterizer": "pdftoppm", "result": "fail", "detail": (result.stdout + result.stderr)[-2000:]}
            record = {"rasterizer": "pdftoppm", "result": "pass", "dpi": 110}
        else:
            import fitz
            images = []
            with fitz.open(pdf) as document:
                for index, page in enumerate(document, 1):
                    image = out / f"raster-{index}.png"
                    page.get_pixmap(matrix=fitz.Matrix(110 / 72, 110 / 72), alpha=False).save(image)
                    images.append(image)
            record = {"rasterizer": "pymupdf", "result": "pass", "dpi": 110}
        renamed = []
        for index, image in enumerate(images, 1):
            target = out / f"page-{index:02d}.png"
            if target.exists():
                target.unlink()
            image.rename(target)
            renamed.append(target)
        return renamed, record
    except (OSError, subprocess.SubprocessError, ImportError, ValueError) as exc:
        return [], {"rasterizer": "failed", "result": "fail", "detail": f"{type(exc).__name__}: {exc}"}


def _image_audit(images: list[Path]) -> list[dict[str, Any]]:
    from PIL import Image, ImageStat
    records = []
    for image_path in images:
        with Image.open(image_path) as image:
            gray = image.convert("L")
            stat = ImageStat.Stat(gray)
            extrema = gray.getextrema()
            record = {"file": image_path.name, "bytes": image_path.stat().st_size,
                      "width": image.width, "height": image.height,
                      "grayscale_stddev": round(stat.stddev[0], 3), "extrema": extrema,
                      "nonblank": image_path.stat().st_size >= 1000 and stat.stddev[0] > 2 and extrema[0] < 248}
            records.append(record)
    return records


def contact_sheet(images: list[Path], out: Path) -> Path | None:
    if not images:
        return None
    from PIL import Image, ImageDraw
    columns = 3 if len(images) > 4 else 2
    thumb_width = 480
    margin = 24
    label_height = 28
    thumbs = []
    for path in images:
        with Image.open(path) as image:
            ratio = thumb_width / image.width
            thumb = image.convert("RGB").resize((thumb_width, max(1, int(image.height * ratio))))
            thumbs.append((path.name, thumb.copy()))
    cell_height = max(image.height for _, image in thumbs) + label_height
    rows = (len(thumbs) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * (thumb_width + margin) + margin,
                              rows * (cell_height + margin) + margin), "#e5e7eb")
    draw = ImageDraw.Draw(sheet)
    for index, (name, image) in enumerate(thumbs):
        x = margin + (index % columns) * (thumb_width + margin)
        y = margin + (index // columns) * (cell_height + margin)
        sheet.paste(image, (x, y + label_height))
        draw.text((x + 4, y + 5), name, fill="#111827")
    target = out / "contact-sheet.png"
    sheet.save(target)
    return target


def font_record(pdf: Path | None) -> dict[str, Any]:
    executable = shutil.which("pdffonts")
    if not pdf or not executable:
        return {"result": "not_checked", "detail": "PDF or pdffonts unavailable"}
    try:
        result = subprocess.run([executable, str(pdf)], capture_output=True, text=True, timeout=25, check=False)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        return {"result": "pass" if result.returncode == 0 else "fail", "raw": lines[:80],
                "note": "Inspect substitutions and embedding; presence of a font name alone does not validate glyph rendering."}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"result": "fail", "detail": str(exc)}


def render_deck(deck: Path, out: Path, work: Path) -> dict[str, Any]:
    pdf, export_record = export_pdf(deck, out, work)
    images: list[Path] = []
    raster_record: dict[str, Any] = {"result": "not_run", "detail": "PDF unavailable"}
    if pdf:
        images, raster_record = rasterize(pdf, out)
    try:
        from pptx import Presentation
        pptx_pages = len(Presentation(str(deck)).slides)
    except Exception:
        pptx_pages = 0
    pdf_pages = _pdf_page_count(pdf) if pdf else 0
    image_records = _image_audit(images) if images else []
    sheet = contact_sheet(images, out) if images else None
    checks = [
        {"check": "render.real_pdf_from_final_pptx", "result": "pass" if pdf else "fail", "detail": export_record},
        {"check": "render.page_count_matches", "result": "pass" if pptx_pages and pptx_pages == pdf_pages == len(images) else "fail",
         "detail": {"pptx": pptx_pages, "pdf": pdf_pages, "png": len(images)}},
        {"check": "render.all_pages_nonblank", "result": "pass" if images and all(item["nonblank"] for item in image_records) else "fail",
         "detail": image_records},
    ]
    record = {
        "deck": deck.name, "deck_sha256": sha256(deck), "pdf": pdf.name if pdf else None, "pngs": [path.name for path in images],
        "contact_sheet": sheet.name if sheet else None, "export": export_record, "raster": raster_record,
        "pptx_pages": pptx_pages, "pdf_pages": pdf_pages, "image_audit": image_records,
        "fonts": font_record(pdf), "checks": checks,
        "visual_review_required": True,
        "visual_review_note": "Nonblank pixels do not establish scientific correctness, legibility, or absence of clipping; inspect every final PNG.",
    }
    write_json(out / "render-record.json", record)
    write_json(out / "review.template.json", {
        "reviewer": "harness_agent", "status": "fail", "all_pages_opened": False,
        "deck_sha256": record["deck_sha256"],
        "instructions": "Open every final page PNG. Set inspected=true only after checking clipping, overlaps, CJK/math glyphs, figures, legends, citations and notes. If anything changed, rebuild/re-render and update this hash.",
        "pages": [{"page": index, "inspected": False, "issues": []} for index in range(1, len(images) + 1)],
    })
    return record
