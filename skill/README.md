# Evidence-led academic talk

A one-case workflow for turning existing papers, research records or starting decks into an editable presentation whose narrative, timing, evidence and Q&A can be independently checked.

## What it adds

The scientific judgments remain with the calling agent; deterministic scripts handle the error-prone mechanics. The unit of organization is a **claim–evidence–audience decision**, not a paper section. A page explains why this audience needs the claim at this point, what source supports it, how strongly it can be stated, and what should be said while showing it.

The implementation provides:

- input/task/workorder inventory and conservative duration/slide-count hints;
- physical-page text extraction from PDF, PPTX, DOCX, Markdown, text and tables, with capped source-page renders for low-text/scanned PDF evidence;
- real PowerPoint master/layout/placeholder inspection and reuse of the supplied template or starting deck;
- editable placeholders, tables, native charts, source-page/image crops and native speaker notes;
- slide- and shape-level evidence IDs, source locators, scope statements and actual shape IDs;
- non-duplicative speaker guidance, transitions, main/backup timing, CJK/English speech-length estimates, backup-linked Q&A and documented omissions;
- isolated LibreOffice export, per-page PNG rendering, nonblank checks, font records and contact sheets;
- literal or explicitly visual-only source checks, element/numeric provenance, required artifacts, scoped untouched-slide hashes, and plan/final-deck/audit/render SHA-256 binding;
- reopened-PPTX comparison of actual placeholder text, layouts, native notes, source footers, shape IDs, table values and native chart/image objects against the plan;
- font discovery with recorded metric/system substitutions, plus PIL/fontconfig text-fit estimates and at most four 1-pt reductions without PowerPoint AutoFit;
- separate parse/case status and a visual-review gate. Missing information and failed checks cannot silently become `complete`.

## Requirements

Python 3.10+ and `python-pptx`; Pillow is required for image fitting and raster audits. PDF extraction uses Poppler `pdftotext` or PyMuPDF. Rendering uses LibreOffice plus `pdftoppm` (PyMuPDF is the raster fallback). `pdffonts` and `fc-list` add font diagnostics. The package never installs dependencies or calls external APIs during a case run. Missing dependencies produce an honest partial result rather than a substitute preview.

Recommended local setup for development only:

```sh
python -m pip install python-pptx Pillow pymupdf
```

## Invocation

Use actual paths if these differ in the host environment.

```sh
S=/skills/weekly-skill
python "$S/run.py" inspect --case /input/case.json --out /app/output --work /app/work
# Agent reads the sources and replaces /app/work/plan.json.
python "$S/run.py" build --case /input/case.json --out /app/output --work /app/work
# Agent opens every final page, native notes and placeholders first.
python "$S/run.py" review --case /input/case.json --out /app/output --work /app/work \
  --review-note "Opened every page and native notes; no unresolved visual issue"
# review writes /app/work/review.json and runs the full finalization gate.
# This idempotent check may optionally be rerun:
python "$S/run.py" finalize --case /input/case.json --out /app/output --work /app/work
```

`python run.py --case case.json --out output` is the partial-artifact fallback. It performs inspection, builds the explicitly flagged fallback plan and leaves `case_status=incomplete`; it is not a scientifically organized final answer. Each invocation processes one case. Use separate work/output directories for different cases.

## Plan contract

See [`examples/minimal.md`](examples/minimal.md) and [`schema/plan.schema.json`](schema/plan.schema.json). The essential records are:

- `brief`: measurable goal, presentation type, audience prior knowledge/concerns/questions, selection strategy, seconds, slide limit and count convention;
- `deck`: actual template/starting-deck path, output filename and `rebuild` or scoped `edit` mode; optional `font_family` triggers discovery and a recorded fallback, while omission preserves the theme;
- `evidence`: source material, physical page, precise locator, verbatim anchors, supported claim and scope; `visual_only` additionally requires a direct source-page review record and never fabricates an anchor;
- `slides`: unique claim/title, role, choice, sources, strength, bullets/native elements (each with bound evidence), notes, transition and seconds;
- `notes_mode` and `rehearsal`: literal `script` versus non-literal `cue` notes, plus explicit English/CJK speaking-rate assumptions for speech-length estimation;
- `qa`: anticipated challenge, bounded answer, support slide, evidence and resolvable `backup_slide` for prepared backup questions;
- `tradeoffs`: omitted/moved content, evidence-based reason and destination;
- `contract_values`: explicit values for result fields that cannot be inferred safely from artifact paths;
- `uncertainty` and `change_log`: unresolved limits and material changes.

For source figures, an element can specify `{"type":"image","material":"paper.pdf","page":3,"crop":[0.1,0.2,0.8,0.7]}`. Normalized crops are fractions of the page; values outside 0–1 are PDF points when PyMuPDF is available. Aspect ratio is preserved. Tables and charts use source-backed values in the plan and remain editable.

## Audience adaptation

`templates/audience_rules.json` provides reusable selection prompts rather than fixed page templates. A cross-disciplinary group meeting may need an example to establish terminology; a specialist meeting needs the decision bottleneck and decisive control; a defense needs the contribution compared at matched conditions and its boundary; an evidence review needs the strongest discriminating comparison, sample scope and alternatives. These are planning defaults only. Explicit task instructions and the supplied research take precedence.

## Main outputs

`deck.pptx`, `deck.pdf`, `page-XX.png`, `contact-sheet.png`, `outline.json`, `pages.json`, `page-evidence.json`, `audience.json`, `qa.json`, `tradeoffs.md`, `speaker_script.md`, `timing.json`, `layout_map.json`, `template-integrity.json`, `font-record.json`, `text-fit.json`, `render-record.json`, `visual-review.json`, `plan-audit.json`, `rehearsal.json`, `deck-audit.json`, `execution-log.json`, `execution-metrics.json`, `probe.json` and `result.json`. Workorder filenames override these defaults through the plan. Page mappings retain each audience-specific `choice`, strength, track, native shape IDs and full evidence objects; Q&A entries resolve support/backup-slide titles and complete source records. `deck-audit.json` reports actual saved text/notes/shape/table/native-chart comparisons, while `rehearsal.json` separates allocated seconds from language-rate-based speech-length estimates. Execution metrics are measured script wall time only and exclude agent reading/reasoning time.

`result.json` preserves the original `output_contract`, mirrors every declared root key, and also has `case_id`, independent `parse.status`/`case_status`, artifact paths, evidence, verification, change log, missing information and uncertainty. A successful technical render does not override failed scientific or evidence checks.

## Visual review gate

After the last build, open all final PNGs and native notes/placeholders. Then invoke `run.py review` with a short factual `--review-note`; use one or more `--issues` values when a defect remains. The command writes the per-page record, supplies the current hash and runs finalization. A passing review still requires `status:"pass"`, `all_pages_opened:true`, every page marked `inspected:true`, and the current `deck_sha256`; the command is an attestation of work already performed, not a substitute for looking. If the deck changes, rebuild/render and repeat the review. Pixel variance only detects blank output; it does not certify legibility or scientific correctness. `review.template.json` remains available for hosts that prefer to author `work/review.json` directly.

## Scope and limits

This skill organizes existing scientific material. It does not invent experimental values, manufacture missing figures, upgrade causal strength, or infer hidden contract semantics from field names. Automatic PDF extraction can lose reading order, equations and graphical meaning; inspect source renders where needed. LibreOffice rendering can differ from PowerPoint. Timing combines an explicit allocation with a deterministic notes-length estimate under stated language rates; neither is a measured rehearsal. OCR output, point-space figure estimates and scans require explicit uncertainty. Scoped edit mode preserves unedited existing slides but complex SmartArt, animations and third-party embedded objects may require native Office inspection.

The included example is synthetic and demonstrates interface mechanics only. It is not a formal test case or prepared benchmark answer.
