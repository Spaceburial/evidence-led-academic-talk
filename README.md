# Evidence-led academic talk

Public resources for **按听众与时长组织学术汇报的 Skill** (`challenge-20870c35`). The installable Skill is in [`skill/`](skill/).

The workflow separates scientific planning from deterministic presentation mechanics. The calling agent derives audience goals, claim strength, source scope, narrative selection and Q&A from actual materials. Python scripts extract page-indexed sources, reuse real PowerPoint masters/layouts, build editable slides and notes, render the final deck, and reject incomplete evidence or review records.

## Start here

- [`skill/SKILL.md`](skill/SKILL.md): concise agent workflow, validation and failure handling.
- [`skill/README.md`](skill/README.md): dependencies, invocation, plan contract, outputs and boundaries.
- [`skill/examples/minimal.md`](skill/examples/minimal.md): explicitly synthetic interface example.
- [`skill/templates/audience_rules.json`](skill/templates/audience_rules.json): reusable audience-selection prompts.

## Local validation summary

The current text package contains 22 UTF-8 files (185,950 bytes), with no binary resources or symlinks. A fresh synthetic five-page case with a supplied PPTX template, native chart/table and three-minute limit completed its editable PPTX, real LibreOffice PDF and five PNGs. The finalized case passed all 90 implemented checks after every rendered page was opened and native notes/placeholders were reopened; the chart/table page was also opened at full size. The measured `inspect → build → review` sequence took 26.790 seconds in the development sandbox, excluding agent reading and reasoning. Additional tests covered scoped edit/unchanged-slide hashes, repeated footer idempotence, low-text source rendering and attested visual-only evidence, narration overflow, altered saved text, post-build plan edits, and mutated final-PPTX hash rejection. These are synthetic functional tests, not official case results or benchmark scores.

Negative tests covered missing `case_id`/output contract, an unavailable requested font, a stale visual-review deck hash, and the explicitly incomplete automatic fallback. ZIP permissions were checked with system `unzip`: Python entry points are 0755 and other resources 0644.

The example and validation claims do not use or disclose official fixed-case material.
