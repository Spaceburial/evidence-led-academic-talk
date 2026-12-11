---
name: evidence-led-academic-talk
description: Organize existing scientific material into an editable academic presentation for a specified audience, goal, duration and slide/template contract. Use for 组会, 答辩, 评审, journal clubs, evidence-backed slide reorganization, speaker notes and Q&A. Reads one case and writes slides plus verifiable source and render records; does not create research data.
---

# Evidence-led academic talk

## Workflow
1. Work on **one case only**. Read `/input/case.json`, `/input/task.md`, the actual workorder, attachments and `output_contract`. Exact filenames, JSON keys, audience, minutes, slide-count convention, required figures and edit scope override examples. Work in `/app/work`; deliver in `/app/output`.
2. Set `S` to the installed skill directory (normally `/skills/weekly-skill`), then run:
   `python "$S/run.py" inspect --case /input/case.json --out /app/output --work /app/work`.
   Read `probe.json`, `/app/work/task-context.txt`, `source_pages.txt`, `source_outline.json`, `source-visual-index.json`, `deck-inspection.json` and the contract. Open original/source-rendered pages when extraction, equations or figure details are uncertain. `plan.json` is initially an **incomplete fallback**, not an answer.
3. Replace `/app/work/plan.json` using `examples/minimal.md`. State a measurable audience goal, prior knowledge, concerns, likely questions and selection strategy. Group meeting: method/decision/risks; defense: contribution/comparison/boundaries; review: strongest discriminating evidence/limits. Task-specified order wins; do not copy the paper section order.
4. Catalog evidence before slides. Each substantive claim, number, quotation, table/chart element and spoken inference has an evidence ID with `material`, physical `page`, precise `locator`, verbatim `quote`/`anchors`, and `scope`. Copy anchors from source text; preserve conditions, denominators, controls, uncertainty and correlation/causation distinctions. For genuinely visual/scanned evidence only, open its page and set `visual_only:true`, plus `visual_review:{reviewed:true,method:"opened <actual source render>; region checked"}`. Keep the claim qualitative unless numeric reads are defensible; visual estimates must also be listed in `derived_numbers` with the estimation method—never invent a quote or figure.
5. Give every content slide one defensible `claim`, assertion-style `title`, `evidence_strength` (`strong|moderate|limited|speculative`), `sources`, and `choice` explaining why this audience needs it now. Keep necessary conditions visible. Buffers/backup pages use `backup:true` and are excluded from talk timing. Add `derived_numbers` plus `calculation` for transparent derived values.
6. Write `notes` as spoken explanation (what to inspect, why it supports the claim, what it does not establish), not a copy of bullets; add a natural `transition`. Use `notes_mode:"script"` for literal narration and `rehearsal:{words_per_minute:130,cjk_per_minute:240}` (adjust only with a stated reason); use `notes_mode:"cue"` only when notes are prompts rather than a full script. Allocate main-slide seconds to the target and make notes fit each page; give complex figures/methods more time and reading room rather than equal allocations.
7. Supply at least eight `qa` items covering mechanism, data, controls/comparison and limitations. Each has a concise bounded `answer`, valid support `slide`, evidence `sources`; link `backup_slide` for at least two questions when two or more backup pages exist. Every scientific element/slot maps to evidence also listed in slide `sources`. Record at least two omissions/moves with `omitted`, evidence-based `reason`, `destination` and valid source IDs. Fill `contract_values` for unmappable contract keys; never use empty/null placeholders.
8. Build and render the final PPTX:
   `python "$S/run.py" build --case /input/case.json --out /app/output --work /app/work --plan /app/work/plan.json`.
   Use the supplied starting deck/template and real layouts (`[master_index, layout_index]` disambiguates duplicate names). For an edit/adapt task, set `deck.mode:"edit"` and `existing_slide` on each intended target; explicitly added pages are allowed, but untouched slide XML/relationships/notes must remain unchanged. Do not decode annotations, rebuild the theme or paste whole-slide screenshots. Read `rehearsal.json`, `deck-audit.json`, `template-integrity.json` and failed checks; correct content/timing and rebuild if anything differs. All body text, native tables/charts and notes remain editable.
9. Open **every final `page-XX.png`** (the contact sheet is a triage aid, not a substitute when small text is illegible); check clipping, overlap, tiny text, CJK/math glyphs, table headers, axes, legends, source crops and citations. Reopen PPTX notes/placeholders too. After any fix, rebuild/render and review the new pages. Then attest the inspection with `python "$S/run.py" review --case /input/case.json --out /app/output --work /app/work --plan /app/work/plan.json --review-note "pages checked; specify any limits or native-note checks"`. Use `--issues "specific unresolved issue"` instead of passing over a defect; the command supplies the current hash and runs full finalization.
10. `finalize` is idempotent after review. Inspect `result.json` and deliver the editable deck, PDF/PNGs, `outline.json`, `page-evidence.json`, resolved `qa.json`, `tradeoffs.md`, `rehearsal.json`, `deck-audit.json`, timing/template/render/verification records, measured `execution-metrics.json` and all contract-required files. Rebuild after plan/PPTX changes: stale plan, deck and render/audit hashes cannot pass.

## Validation
- `result.json` mirrors every root `output_contract` key plus original `case_id`; `parse.status` and `case_status` are independent, and no required value is blank/null.
- Every substantive slide and Q&A answer resolves to evidence; every anchor matches its source page verbatim, and every displayed or spoken scientific number, including Q&A values, is in its bound quote or an explicit calculation.
- Main-slide seconds sum within 5%; literal narration fits each allocation under stated language-rate estimates (or is explicitly cue mode); slide count follows the task convention and backup Q&A links resolve.
- Supplied master/layout/theme and scoped untouched slides remain hash-identical. Reopened PPTX slots/notes/layouts/table values/native charts/images match the plan and actual shape IDs; PDF/PNG/audit/plan hashes and counts bind the same final artifact.
- Every final page is nonblank **and actually opened for visual review**. `case_status=complete` requires all checks to pass; never self-certify uninspected rendering.
- Required artifacts open, editable elements are not rasterized substitutes, uncertainty/missing information and change records state unresolved limits.

## Failure modes
| Symptom | Required action |
|---|---|
| Missing/ambiguous task field or source | Name it in `missing_information`; mark blocked rather than guessing. |
| Scanned/low-text PDF or unreadable crop | Open supplied `source-visual` render/original; use attested `visual_only` evidence or OCR, restrict claims to visible content, and record uncertainty—do not fabricate anchors. |
| Unknown contract key | Supply an evidence-backed `contract_values` value or a specific missing-information object. |
| Template placeholder/layout conflict | Reinspect master/layout map, select real placeholders, preserve theme; save partial and record conflict. |
| Export/font failure | Retain editable draft and exports that exist, use isolated LibreOffice profile/font discovery, record failure; never fabricate previews. |
| Evidence, timing, Q&A or visual check fails | Revise and rerun; final status remains incomplete until resolved. |

## Budget
900 seconds and 64 model requests per case. Save `result.json` early; aim for a complete thin build by 360 s, refine science before 650 s, and reserve the final 180–200 s for rendering, page inspection and finalization. Do not install packages or call external APIs at runtime.
