# Minimal invocation — synthetic example only

This example demonstrates the interface, not a formal case or a scientific result. [`synthetic_plan.json`](synthetic_plan.json) contains five slides (one untimed backup), five evidence records, a native chart/table and eight Q&A items. Its `synthetic.pdf` source is intentionally not shipped as a binary. To execute the example, create a two-page PDF whose text contains each quoted sentence on the declared page, or replace the material/page/anchors with those from your own source.

## Input shape

A directory should contain at least:

```text
input/
  case.json          # includes case_id and output_contract
  task.md            # actual audience, duration, slide and template requirements
  source.pdf         # example only; use actual supplied materials
  template.pptx      # optional but must be used when supplied
```

An illustrative case contract (not a universal schema):

```json
{
  "case_id": "synthetic-interface-example",
  "output_contract": {
    "presentation": {"type": "string", "description": "Editable PPTX path"},
    "evidence_map": {"type": "string", "description": "Page evidence path"},
    "timing": {"type": "object"},
    "uncertainty": {"type": "array"}
  }
}
```

The implementation recognizes standard artifact keys, but there is no universal hidden-case vocabulary. Reconcile every actual key. Put non-obvious, evidence-backed values in `plan.contract_values`; otherwise the final result contains a specific missing-information object and cannot be complete.

## Calls

```sh
python run.py inspect --case /path/to/input/case.json --out /path/to/output --work /path/to/work
cp examples/synthetic_plan.json /path/to/work/plan.json   # synthetic demonstration only
python run.py build --case /path/to/input/case.json --out /path/to/output --work /path/to/work
# Open every PNG and native notes first, then attest the actual inspection.
python run.py review --case /path/to/input/case.json --out /path/to/output --work /path/to/work \
  --review-note "Opened every final page and native notes; no unresolved issue"
# Optional idempotent recheck:
python run.py finalize --case /path/to/input/case.json --out /path/to/output --work /path/to/work
```

For real work, do not copy the synthetic plan. Replace the automatically created fallback plan with case-specific science. `build` writes an editable draft even when scientific checks fail, but keeps the case incomplete.

## Key planning fields

Each slide uses the supplied layout by name, global layout index, or `[master_index, layout_index]`. `slots` address semantic names (`title`, `subtitle`, `body`) or a placeholder `idx` encoded as a string. `slot_sources` can bind a particular placeholder; `elements[].sources` binds a table, chart, text box or source image. Native notes automatically include timing, spoken guidance, transition and source locators. `notes_mode:"script"` enables page-level speech-length checks using `rehearsal:{words_per_minute:130,cjk_per_minute:240}`; `notes_mode:"cue"` explicitly marks non-literal prompts instead. Read `rehearsal.json` and `deck-audit.json` after every build and correct any failure before reviewing the render.

An element with `box:{x,y,w,h}` uses inches. A PDF image supports a normalized page crop, for example:

```json
{
  "type": "image",
  "material": "source.pdf",
  "page": 3,
  "crop": [0.08, 0.18, 0.92, 0.66],
  "box": {"x": 6.8, "y": 1.4, "w": 5.9, "h": 4.8},
  "sources": ["E3"]
}
```

A native editable table uses `{"type":"table","rows":[["Group","Mean"],["A","12.4"],["Control","8.1"]],"sources":["E3"]}`. Those values are from the synthetic example and must never be transferred to a real case. Note rates and layout boxes are interface settings, not scientific evidence.

For a scanned/figure-only source that cannot supply a verbatim text anchor, first open the original or `work/source-visual` page. A visual-only item uses `"visual_only":true`, a precise `locator`, `claim` and `scope`, plus `"visual_review":{"reviewed":true,"method":"opened <actual source render>; compared <specific visual region>"}`. This route does not bypass numeric provenance: estimated readings need `derived_numbers` and a stated visual-estimation calculation, otherwise remain qualitative.

## Illustrative output (not an execution result)

A five-slide run that passes all checks would produce `deck.pptx`, `deck.pdf`, `page-01.png` through `page-05.png`, `outline.json`, `page-evidence.json`, `qa.json`, `tradeoffs.md`, `timing.json`, audit/render records and `result.json`. Main-track time in the synthetic plan is 180 seconds; the backup page is excluded. This is a description of expected files, not evidence that the example was run or that any benchmark score was obtained.
