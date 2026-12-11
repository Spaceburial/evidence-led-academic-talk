---
name: evidence-led-academic-talk
description: Organize existing scientific material into an editable academic presentation for a specified audience, goal, duration and slide/template contract. Use for 组会, 答辩, 评审, journal clubs, evidence-backed slide reorganization, speaker notes and Q&A. Reads one case and writes slides plus verifiable source and render records; does not create research data.
---

# Evidence-led academic talk

## Workflow
1. Work on **one case only**. Read `/input/case.json`, `/input/task.md`, the actual workorder, attachments and `output_contract`. Exact filenames, JSON keys, audience, minutes, slide-count convention, required figures and edit scope override examples. Work in `/app/work`; deliver in `/app/output`.
2. Set `S` to the installed skill directory (normally `/skills/weekly-skill`), then run:
   `python "$S/run.py" inspect --case /input/case.json --out /app/output --work /app/work`.
   Read `probe.json`, `/app/work/task-context.txt`, `source_pages.txt`, `source_outline.json`, `deck-inspection.json` and the contract. Inspect original PDF pages when extraction, equations or figure details are uncertain. `plan.json` is initially an **incomplete fallback**, not an answer.
3. Replace `/app/work/plan.json` using `examples/minimal.md`. State a measurable audience goal, prior knowledge, concerns, likely questions and selection strategy. Group meeting: method/decision/risks; defense: contribution/comparison/boundaries; review: strongest discriminating evidence/limits. Task-specified order wins; do not copy the paper section order.
4. Catalog evidence before slides. Each substantive claim, number, quotation, table/chart element and spoken inference has an evidence ID with `material`, physical `page`, precise `locator`, verbatim `quote`/`anchors`, and `scope`. Copy anchors from source text; whitespace is normalized for matching. Preserve conditions, denominators, controls, uncertainty and correlation/causation distinctions. Use source-page crops or native values only—never invent a scientific figure.
5. Give every content slide one defensible `claim`, assertion-style `title`, `evidence_strength` (`strong|moderate|limited|speculative`), `sources`, and `choice` explaining why this audience needs it now. Keep necessary conditions visible. Buffers/backup pages use `backup:true` and are excluded from talk timing. Add `derived_numbers` plus `calculation` for transparent derived values.
6. Write `notes` as spoken explanation (what to inspect, why it supports the claim, what it does not establish), not a copy of bullets; add a natural `transition`. Allocate main-slide `duration_seconds` to the requested total. Rehearse complex figures and methods explicitly rather than assigning every page equal time.
7. Supply at least eight `qa` items covering mechanism, data, controls/comparison and limitations. Each has a concise bounded `answer`, valid support `slide`, `sources`, and optionally a backup slide. Record at least two substantive omissions/moves in `tradeoffs`. Fill `contract_values` for contract keys that have no safe automatic artifact mapping; never use empty/null placeholders.
8. Build and render the final PPTX:
   `python "$S/run.py" build --case /input/case.json --out /app/output --work /app/work --plan /app/work/plan.json`.
   Use the supplied starting deck/template and its real layouts (`[master_index, layout_index]` disambiguates duplicate names); edit mode preserves existing slides. Do not rebuild a supplied theme or paste whole-slide screenshots. All body text, tables, charts and notes remain editable.
9. Open **every final `page-XX.png`** (the contact sheet is a triage aid, not a substitute when small text is illegible); check clipping, overlap, tiny text, CJK/math glyphs, table headers, axes, legends, source crops and citations. Reopen PPTX notes/placeholders too. After any fix, rebuild/render and review the new pages. Then attest the inspection with `python "$S/run.py" review --case /input/case.json --out /app/output --work /app/work --plan /app/work/plan.json --review-note "pages checked; specify any limits or native-note checks"`. Use `--issues "specific unresolved issue"` instead of passing over a defect; the command supplies the current hash and runs full finalization.
10. `finalize` is idempotent after review. Inspect `result.json` and deliver the editable deck, PDF/PNGs, `outline.json`, `page-evidence.json`, `qa.json` (with resolved evidence), `tradeoffs.md`, timing/template/render/verification records, measured `execution-metrics.json` and all contract-required files.

## Validation
- `result.json` mirrors every root `output_contract` key plus original `case_id`; `parse.status` and `case_status` are independent, and no required value is blank/null.
- Every substantive slide and Q&A answer resolves to evidence; every anchor matches its source page verbatim, and every displayed or spoken scientific number, including Q&A values, is in its bound quote or an explicit calculation.
- Main-slide seconds sum to the target within 5%; slide count follows the task convention; notes provide non-duplicative guidance and transitions.
- Supplied master/layout/theme parts remain hash-identical; native shape IDs bind content to evidence; PDF and PNG counts match the final PPTX and deck SHA-256.
- Every final page is nonblank **and actually opened for visual review**. `case_status=complete` requires all checks to pass; never self-certify uninspected rendering.
- Required artifacts open, editable elements are not rasterized substitutes, uncertainty/missing information and change records state unresolved limits.

## Failure modes
| Symptom | Required action |
|---|---|
| Missing/ambiguous task field or source | Name it in `missing_information`; mark blocked rather than guessing. |
| Scanned/low-text PDF or unreadable crop | Render/OCR/inspect original; restrict claims to visible evidence and record uncertainty. |
| Unknown contract key | Supply an evidence-backed `contract_values` value or a specific missing-information object. |
| Template placeholder/layout conflict | Reinspect master/layout map, select real placeholders, preserve theme; save partial and record conflict. |
| Export/font failure | Retain editable draft and exports that exist, use isolated LibreOffice profile/font discovery, record failure; never fabricate previews. |
| Evidence, timing, Q&A or visual check fails | Revise and rerun; final status remains incomplete until resolved. |

## Budget
900 seconds and 64 model requests per case. Save `result.json` early; aim for a complete thin build by 360 s, refine science before 650 s, and reserve the final 180–200 s for rendering, page inspection and finalization. Do not install packages or call external APIs at runtime.
