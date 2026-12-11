#!/usr/bin/env python3
"""One-case, no-network presentation workflow: inspect → plan → build/render → review/finalize."""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Allow invocation from any working directory after installation under /skills/weekly-skill.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.caseio import (discover_contract, infer_constraints, input_inventory, load_case, read_json,
                        run_probe, sha256, task_text, write_json)
from lib.deck import build_presentation, inspect_presentation
from lib.evidence import audit_plan
from lib.planner import write_plan_scaffold
from lib.render import render_deck
from lib.result import compose_result, early_result
from lib.source import extract_sources


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="auto", choices=("auto", "inspect", "build", "render", "review", "finalize", "check"))
    parser.add_argument("--case", required=True, help="The original case.json for one case")
    parser.add_argument("--out", required=True, help="Final deliverable directory for this one case")
    parser.add_argument("--work", help="Intermediate directory; default is sibling of output")
    parser.add_argument("--plan", help="Evidence-backed plan.json; default is <work>/plan.json")
    parser.add_argument("--no-render", action="store_true", help="Save editable draft without final rendering (always incomplete)")
    parser.add_argument("--review-note", help="Short factual record of the visual inspection already performed")
    parser.add_argument("--issues", action="append", default=[], help="Unresolved visual issue; repeat for each; forces fail")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    case_path = Path(args.case).resolve()
    input_root = case_path.parent
    out = Path(args.out).resolve()
    work = Path(args.work).resolve() if args.work else out.parent / "work"
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    plan_path = Path(args.plan).resolve() if args.plan else work / "plan.json"
    case, parse = load_case(case_path)
    contract, contract_source = discover_contract(case)
    started_at = datetime.now(timezone.utc)
    started_clock = time.perf_counter()
    invoked_command = args.command

    def finish_run(case_status: str) -> None:
        records = read_json(out / "execution-log.json", [])
        if not isinstance(records, list):
            records = []
        records.append({
            "command": invoked_command, "case_id": case.get("case_id", case.get("id")),
            "started_at": started_at.isoformat(),
            "duration_seconds": round(time.perf_counter() - started_clock, 3),
            "case_status": case_status,
        })
        write_json(out / "execution-log.json", records)
        by_command = {}
        for item in records:
            by_command[item["command"]] = by_command.get(item["command"], 0) + 1
        metrics = {
            "script_invocations": len(records),
            "by_command": by_command,
            "total_script_wall_seconds": round(sum(float(item.get("duration_seconds", 0)) for item in records), 3),
            "case_status_after_last_command": case_status,
            "scope": "Measured script wall time only; excludes harness-agent reading, reasoning and review time. Not a benchmark score.",
        }
        write_json(out / "execution-metrics.json", metrics)
        current_result = read_json(out / "result.json", {})
        if isinstance(current_result, dict) and current_result:
            current_result["execution_metrics"] = metrics
            write_json(out / "result.json", current_result)

    early_result(case, parse, out, work, "Input inspection has started; scientific planning is not yet complete.")

    def inspect_inputs() -> tuple[list[dict[str, Any]], str]:
        write_json(out / "probe.json", run_probe())
        write_json(out / "input-inventory.json", input_inventory(input_root))
        write_json(work / "original-output-contract.json", contract)
        text = task_text(input_root, case)
        (work / "task-context.txt").write_text(text, encoding="utf-8")
        write_json(work / "constraint-hints.json", infer_constraints(text))
        extracted = extract_sources(input_root, work)
        inspections = []
        for path in sorted(input_root.rglob("*.pptx")):
            inspections.append(inspect_presentation(path))
        write_json(work / "deck-inspection.json", inspections)
        if inspections:
            write_json(out / "layout_map.json", {"presentations": inspections})
        if not plan_path.exists():
            write_plan_scaffold(plan_path, text, extracted["pages"], input_root)
        parse_notes = list(parse.get("notes", []))
        if not text.strip():
            parse_notes.append("task.md/workorder text not found; constraints require explicit confirmation")
            if parse["status"] == "ok":
                parse["status"] = "partial"
        if not extracted["pages"]:
            parse_notes.append("no supported scientific source material found")
            parse["status"] = "partial"
        parse["notes"] = parse_notes
        source_checks = [{"check": "source.readable_materials",
                          "result": "pass" if extracted["summary"]["characters"] >= 40 else "fail",
                          "detail": extracted["summary"]}]
        early_result(case, parse, out, work,
                     "Sources extracted. Replace fallback plan with evidence-backed narrative, then build and visually review.",
                     source_checks)
        return extracted["pages"], text

    pages = read_json(work / "source_pages.json", [])
    text = ""
    if args.command in {"auto", "inspect"}:
        pages, text = inspect_inputs()
        if args.command == "inspect":
            result = read_json(out / "result.json", {})
            finish_run(result.get("case_status", "incomplete"))
            print(json.dumps({"command": "inspect", "case_status": result.get("case_status"),
                              "source_pages": len(pages), "plan": str(plan_path), "out": str(out)}, ensure_ascii=False))
            return 0
    else:
        context_path = work / "task-context.txt"
        text = context_path.read_text(encoding="utf-8") if context_path.exists() else task_text(input_root, case)
        if not (out / "probe.json").exists():
            write_json(out / "probe.json", run_probe())
        if not pages:
            extracted = extract_sources(input_root, work)
            pages = extracted["pages"]

    plan = read_json(plan_path, None)
    if not isinstance(plan, dict):
        result = early_result(case, parse, out, work, f"Missing or invalid scientific plan: {plan_path}")
        finish_run(result["case_status"])
        print(json.dumps({"case_status": result["case_status"], "missing_plan": str(plan_path)}, ensure_ascii=False))
        return 0

    if args.command == "review":
        deck_name = (plan.get("deck", {}) or {}).get("filename", "deck.pptx")
        deck = out / Path(deck_name).name
        rendered = read_json(out / "render-record.json", {})
        png_names = rendered.get("pngs", [])
        current_deck_hash = sha256(deck) if deck.is_file() else None
        if not png_names or not current_deck_hash or current_deck_hash != rendered.get("deck_sha256"):
            result = early_result(case, parse, out, work,
                                  "Visual review requires every PNG and a render whose deck_sha256 matches the current PPTX; build/re-render first.")
            finish_run(result["case_status"])
            print(json.dumps({"command": "review", "case_status": result["case_status"],
                              "reason": "missing PNGs or stale final-deck render"}, ensure_ascii=False))
            return 0
        review = {
            "reviewer": "harness_agent",
            "status": "fail" if args.issues else "pass",
            "all_pages_opened": True,
            "deck_sha256": current_deck_hash,
            "attestation": "The invoking agent reports opening every final rendered page before running the review command.",
            "method": args.review_note or "Opened every final page image and checked clipping, overlap, glyphs, figures, legends, citations, page numbers and native notes.",
            "pages": [{"page": index, "inspected": True, "issues": []} for index in range(1, len(png_names) + 1)],
            "unresolved_issues": args.issues,
        }
        write_json(work / "review.json", review)
        # Reuse the full finalization gate immediately; a separate finalize call remains idempotent.
        args.command = "finalize"

    build_record = read_json(out / "build-record.json", {})
    if args.command in {"auto", "build"}:
        plan_audit = audit_plan(plan, pages, out)
        checks = list(plan_audit["checks"])
        if plan.get("fallback") is True:
            checks.append({"check": "workflow.fallback_replaced", "result": "fail",
                           "detail": "This deck is an automatic partial scaffold, not a scientifically organized final presentation."})
        built = build_presentation(plan, input_root, out, work)
        checks.extend(built.get("checks", []))
        deck_path = built.get("deck_path")
        render_record: dict[str, Any] = {"checks": []}
        if deck_path and not args.no_render:
            render_record = render_deck(deck_path, out, work)
            checks.extend(render_record["checks"])
        elif args.no_render:
            checks.append({"check": "render.final_exports", "result": "fail", "detail": "--no-render leaves an incomplete editable draft"})
        build_record = {
            "status": built.get("status"), "deck": deck_path.name if deck_path else None,
            "deck_sha256": sha256(deck_path) if deck_path else None,
            "plan_sha256": sha256(plan_path), "slide_count": built.get("slide_count", 0),
            "warnings": built.get("warnings", []), "checks": built.get("checks", []),
            "template_integrity": built.get("template_integrity"),
        }
        write_json(out / "build-record.json", build_record)
        result = compose_result(case, parse, plan, out, work, checks,
                                deck_name=build_record["deck"] or "deck.pptx", early=plan.get("fallback") is True)
        finish_run(result["case_status"])
        print(json.dumps({"command": "build", "case_status": result["case_status"],
                          "failed_checks": result["summary"]["failed_checks"],
                          "deck": result["artifact"]["editable_source"], "preview": result["artifact"]["preview"]}, ensure_ascii=False))
        return 0

    if args.command == "render":
        deck_name = (plan.get("deck", {}) or {}).get("filename", "deck.pptx")
        deck = out / Path(deck_name).name
        if not deck.is_file():
            result = early_result(case, parse, out, work, f"Editable deck not found: {deck}")
        else:
            rendered = render_deck(deck, out, work)
            checks = list(read_json(out / "plan-audit.json", {}).get("checks", [])) + rendered["checks"]
            checks.extend(read_json(out / "build-record.json", {}).get("checks", []))
            plan_matches = sha256(plan_path) == build_record.get("plan_sha256")
            checks.append({"check": "plan.matches_built_deck", "result": "pass" if plan_matches else "fail",
                           "detail": {"current_plan_sha256": sha256(plan_path), "built_plan_sha256": build_record.get("plan_sha256"),
                                      "note": "Re-run build after any plan edit before rendering/finalizing."}})
            result = compose_result(case, parse, plan, out, work, checks, deck_name=deck.name)
        finish_run(result["case_status"])
        print(json.dumps({"command": "render", "case_status": result["case_status"],
                          "failed_checks": result["summary"]["failed_checks"]}, ensure_ascii=False))
        return 0

    if args.command in {"finalize", "check"}:
        deck_name = build_record.get("deck") or (plan.get("deck", {}) or {}).get("filename", "deck.pptx")
        deck = out / Path(deck_name).name
        plan_audit = audit_plan(plan, pages, out)
        checks = list(plan_audit["checks"])
        if plan.get("fallback") is True:
            checks.append({"check": "workflow.fallback_replaced", "result": "fail", "detail": "fallback plan remains"})
        checks.extend(build_record.get("checks", []))
        plan_matches = sha256(plan_path) == build_record.get("plan_sha256")
        checks.append({"check": "plan.matches_built_deck", "result": "pass" if plan_matches else "fail",
                       "detail": {"current_plan_sha256": sha256(plan_path), "built_plan_sha256": build_record.get("plan_sha256"),
                                  "note": "Re-run build after any plan edit before finalization."}})
        rendered = read_json(out / "render-record.json", {})
        checks.extend(rendered.get("checks", []))
        hash_ok = bool(deck.is_file() and rendered.get("deck_sha256") and rendered["deck_sha256"] == sha256(deck))
        checks.append({"check": "render.matches_current_editable_deck", "result": "pass" if hash_ok else "fail",
                       "detail": {"current_sha256": sha256(deck) if deck.is_file() else None,
                                  "rendered_sha256": rendered.get("deck_sha256"),
                                  "note": "Re-render after any PPTX content or layout edit."}})
        result = compose_result(case, parse, plan, out, work, checks, deck_name=Path(deck_name).name,
                                early=plan.get("fallback") is True)
        finish_run(result["case_status"])
        print(json.dumps({"command": invoked_command if invoked_command == "review" else args.command, "case_status": result["case_status"],
                          "check_summary": result["summary"]}, ensure_ascii=False))
        return 0
    finish_run("incomplete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
