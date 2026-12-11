"""Honest output-contract mirroring and final completeness gate."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .caseio import contract_keys, discover_contract, read_json, sha256, write_json
from .evidence import evidence_items

FILE_PATTERN = re.compile(r"(?<![\w/.-])([\w][\w .-]*\.(?:pptx|pdf|png|json|md|csv|txt))(?![\w/.-])", re.IGNORECASE)


def required_artifacts(contract: Any, plan: dict[str, Any]) -> list[str]:
    names = []
    def visit(value: Any) -> None:
        if isinstance(value, dict):
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
        elif isinstance(value, str):
            for match in FILE_PATTERN.finditer(value):
                names.append(Path(match.group(1)).name)
    visit(contract)
    brief = plan.get("brief", {}) if isinstance(plan, dict) else {}
    explicit = brief.get("required_artifacts", plan.get("required_artifacts", []) if isinstance(plan, dict) else [])
    if isinstance(explicit, list):
        names.extend(Path(str(name)).name for name in explicit)
    return list(dict.fromkeys(names))


def artifact_record(out: Path, deck_name: str = "deck.pptx") -> dict[str, Any]:
    pngs = sorted(path.name for path in out.glob("page-*.png"))
    exports = []
    for name in [Path(deck_name).with_suffix(".pdf").name, *pngs, "contact-sheet.png"]:
        if (out / name).is_file():
            exports.append(name)
    return {
        "editable_source": Path(deck_name).name if (out / Path(deck_name).name).is_file() else None,
        "exports": exports,
        "preview": "page-01.png" if "page-01.png" in pngs else (exports[0] if exports else None),
        "outline": "outline.json" if (out / "outline.json").is_file() else None,
        "evidence_map": "page-evidence.json" if (out / "page-evidence.json").is_file() else None,
    }


def default_contract_value(key: str, declaration: Any, plan: dict[str, Any], out: Path,
                           artifacts: dict[str, Any], timing: dict[str, Any]) -> Any:
    normalized = key.lower().replace("-", "_")
    supplied_values = plan.get("contract_values", {}) if isinstance(plan.get("contract_values"), dict) else {}
    if key in supplied_values:
        return supplied_values[key]
    if isinstance(declaration, str) and FILE_PATTERN.fullmatch(declaration.strip()):
        return Path(declaration.strip()).name if (out / Path(declaration.strip()).name).is_file() else None
    data = {
        "presentation": artifacts.get("editable_source"), "deck": artifacts.get("editable_source"),
        "deck_path": artifacts.get("editable_source"), "pptx": artifacts.get("editable_source"),
        "editable_presentation": artifacts.get("editable_source"), "editable_source": artifacts.get("editable_source"),
        "presentation_file": artifacts.get("editable_source"), "slides_file": artifacts.get("editable_source"),
        "pdf": next((name for name in artifacts.get("exports", []) if name.endswith(".pdf")), None),
        "preview": artifacts.get("preview"), "artifacts": artifacts, "artifact": artifacts,
        "outline": "outline.json", "pages": "pages.json", "evidence_map": "page-evidence.json",
        "page_evidence": "page-evidence.json", "evidence_mapping": "page-evidence.json",
        "qa_file": "qa.json", "qa_path": "qa.json", "tradeoffs": "tradeoffs.md",
        "speaker_notes": "speaker_script.md", "speaker_script": "speaker_script.md",
        "audience": "audience.json", "timing": timing, "time_budget": timing,
        "evidence": evidence_items(plan), "qa": plan.get("qa", []),
        "sources": evidence_items(plan), "uncertainty": plan.get("uncertainty", []),
        "deliverables": [name for name in [artifacts.get("editable_source"), *artifacts.get("exports", [])] if name],
        "files": [name for name in [artifacts.get("editable_source"), *artifacts.get("exports", [])] if name],
        "output_contract": plan.get("_original_contract"),
        "visual_review": "visual-review.json",
        "case_id": plan.get("_case_id"), "parse": {"status": "populated_by_final_result"},
        "case_status": "populated_by_final_result", "status": "populated_by_final_result",
        "verification": "populated_by_final_result", "change_log": "populated_by_final_result",
        "missing_information": "populated_by_final_result",
    }
    return data.get(normalized)


def declaration_for(contract: Any, key: str) -> Any:
    if isinstance(contract, dict):
        if key in contract:
            return contract[key]
        for wrapper in ("properties", "fields"):
            if isinstance(contract.get(wrapper), dict):
                return contract[wrapper].get(key)
    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, dict) and key in {item.get("name"), item.get("key"), item.get("field")}:
                return item
    return None


def visual_review_check(work: Path, out: Path, png_count: int, deck_name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    review = read_json(work / "review.json", None)
    if review is None:
        review = read_json(out / "visual-review.json", None)
    if not isinstance(review, dict):
        review = {}
    pages = review.get("pages", []) if isinstance(review.get("pages"), list) else []
    inspected = []
    for item in pages:
        if isinstance(item, dict) and item.get("inspected") is True:
            try:
                inspected.append(int(item.get("page")))
            except (TypeError, ValueError):
                pass
    expected = list(range(1, png_count + 1))
    deck = out / Path(deck_name).name
    current_hash = sha256(deck) if deck.is_file() else None
    hash_ok = bool(current_hash and review.get("deck_sha256") == current_hash)
    passed = (review.get("status") == "pass" and review.get("all_pages_opened") is True
              and sorted(set(inspected)) == expected and png_count > 0 and hash_ok)
    detail = {"status": review.get("status", "missing"), "all_pages_opened": review.get("all_pages_opened", False),
              "expected_pages": expected, "inspected_pages": sorted(set(inspected)),
              "reviewer": review.get("reviewer", "unspecified"),
              "deck_sha256_matches": hash_ok, "current_deck_sha256": current_hash,
              "note": "Pass requires opening every final PNG after the last content edit; nonblank pixel checks are insufficient."}
    check = {"check": "render.agent_visual_review_every_page", "result": "pass" if passed else "fail", "detail": detail}
    return check, review


def compose_result(case: dict[str, Any], parse: dict[str, Any], plan: dict[str, Any], out: Path, work: Path,
                   checks: list[dict[str, Any]], deck_name: str = "deck.pptx", early: bool = False) -> dict[str, Any]:
    contract, contract_source = discover_contract(case)
    plan = dict(plan)
    plan["_original_contract"] = contract
    plan["_case_id"] = case.get("case_id", case.get("id", "missing_information"))
    artifacts = artifact_record(out, deck_name)
    timing = read_json(out / "timing.json", {})
    missing: list[dict[str, Any]] = []
    mirrored: dict[str, Any] = {}
    for key in contract_keys(contract):
        value = default_contract_value(key, declaration_for(contract, key), plan, out, artifacts, timing)
        if value is None or value == "":
            reason = f"No evidence-backed value supplied for output_contract field '{key}'."
            value = {"missing_information": {"field": key, "reason": reason}}
            missing.append({"field": key, "reason": reason})
        mirrored[key] = value
    names = required_artifacts(contract, plan)
    absent = [name for name in names if not (out / name).is_file()]
    checks = list(checks)
    checks.append({"check": "contract.required_artifacts_exist", "result": "pass" if not absent else "fail",
                   "detail": {"required": names, "missing": absent}})
    keys = contract_keys(contract)
    if not keys:
        missing.append({"field": "output_contract", "reason": "case.output_contract is missing, empty or has no discoverable root fields."})
    if not case.get("case_id", case.get("id")):
        missing.append({"field": "case_id", "reason": "The original case identifier is missing; refusing to invent one."})
    checks.append({"check": "contract.root_keys_mirrored", "result": "pass" if keys and not missing else "fail",
                   "detail": {"contract_source": contract_source, "keys": keys, "missing": missing}})
    render_record = read_json(out / "render-record.json", {})
    visual_check, visual_review = visual_review_check(work, out, len(render_record.get("pngs", [])), deck_name)
    checks.append(visual_check)
    if visual_review:
        write_json(out / "visual-review.json", visual_review)
    deck_audit = read_json(out / "deck-audit.json", {})
    rehearsal = read_json(out / "rehearsal.json", {})
    if not early:
        audited_deck = out / Path(deck_name).name
        current_audit_hash = sha256(audited_deck) if audited_deck.is_file() else None
        audit_hash_ok = bool(current_audit_hash and deck_audit.get("deck_sha256") == current_audit_hash)
        checks.append({"check": "deck.audit_matches_current_pptx", "result": "pass" if audit_hash_ok else "fail",
                       "detail": {"audited_sha256": deck_audit.get("deck_sha256"), "current_sha256": current_audit_hash,
                                  "note": "Re-run build after PPTX edits so slot, notes, shape and element checks refer to the same artifact."}})
    for filename, key in (("deck-audit.json", "deck_audit"), ("rehearsal.json", "rehearsal_estimate"),
                          ("execution-metrics.json", "execution_metrics_file")):
        if (out / filename).is_file():
            artifacts[key] = filename
    if early:
        checks.append({"check": "workflow.scientific_plan_reviewed", "result": "fail",
                       "detail": "Early scaffold only; author evidence-backed plan.json, build, render and visually review."})
    unique_checks = []
    seen = set()
    for check in checks:
        identity = (check.get("check"), str(check.get("detail")))
        if identity not in seen:
            unique_checks.append(check)
            seen.add(identity)
    checks = unique_checks
    unresolved = [check for check in checks if check.get("result") == "fail"]
    if parse.get("status") == "failed" or missing:
        case_status = "blocked"
    elif unresolved or early:
        case_status = "incomplete"
    else:
        case_status = "complete"
    uncertainties = list(plan.get("uncertainty", [])) if isinstance(plan.get("uncertainty"), list) else []
    source_index = read_json(work / "source_index.json", {})
    for warning in source_index.get("warnings", []):
        uncertainties.append({"type": "source_extraction", **warning})
    if render_record.get("export", {}).get("result") == "fail":
        uncertainties.append({"type": "rendering", "issue": render_record.get("export", {}).get("detail")})
    change_log = list(plan.get("change_log", [])) if isinstance(plan.get("change_log"), list) else []
    change_log.extend(read_json(out / "changes.json", []) if isinstance(read_json(out / "changes.json", []), list) else [])
    result = dict(mirrored)
    parse_status = parse.get("status", "failed")
    parse_notes = list(parse.get("notes", []))
    if (not keys or not case.get("case_id", case.get("id"))) and parse_status == "ok":
        parse_status = "partial"
        parse_notes.append("Required case metadata is absent although the JSON document was readable.")
    result.update({
        "case_id": case.get("case_id", case.get("id", "missing_information")),
        "parse": {"status": parse_status, "notes": parse_notes},
        "case_status": case_status,
        "artifact": artifacts,
        "evidence": evidence_items(plan),
        "verification": checks,
        "change_log": change_log,
        "missing_information": missing,
        "uncertainty": uncertainties,
        "contract_source": contract_source,
        "output_contract_original": contract,
        "audit_trail": {
            "final_deck_reopened": deck_audit.get("status") == "ok",
            "deck_audit_sha256": deck_audit.get("deck_sha256"),
            "rehearsal_notes_mode": rehearsal.get("notes_mode"),
            "rehearsal_estimate_scope": rehearsal.get("scope"),
            "estimated_main_speech_seconds": rehearsal.get("estimated_main_speech_seconds"),
        },
        "summary": {
            "checks_passed": sum(check.get("result") == "pass" for check in checks),
            "checks_failed": len(unresolved),
            "failed_checks": [check.get("check") for check in unresolved],
            "complete_requires": "All substantive visual/scientific checks pass; no optimistic completion based on file existence alone.",
        },
    })
    if "status" in keys:
        result["status"] = case_status
    write_json(out / "result.json", result)
    return result


def early_result(case: dict[str, Any], parse: dict[str, Any], out: Path, work: Path,
                 reason: str, checks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    brief = {}
    plan = {"brief": brief, "evidence": [], "slides": [], "qa": [],
            "uncertainty": [{"type": "workflow", "issue": reason}],
            "contract_values": {}}
    initial = list(checks or [])
    initial.append({"check": "workflow early scaffold", "result": "fail", "detail": reason})
    result = compose_result(case, parse, plan, out, work, initial, early=True)
    blocking_input_fields = {"output_contract", "case_id"}
    input_blocked = any(item.get("field") in blocking_input_fields for item in result.get("missing_information", []))
    result["case_status"] = "blocked" if (parse.get("status") == "failed" or input_blocked) else "incomplete"
    if "status" in contract_keys(discover_contract(case)[0]):
        result["status"] = result["case_status"]
    write_json(out / "result.json", result)
    return result
