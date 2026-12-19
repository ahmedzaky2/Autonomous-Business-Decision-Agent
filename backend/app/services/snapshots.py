from __future__ import annotations

import copy
from typing import Any

from app.config import get_settings
from app.llm.versions import ANALYSIS_SCHEMA_VERSION, SCHEMA_VERSION, prompt_version
from app.schemas import EvaluationRecord, new_id, utc_now


STAGE_METHODS = {
    "extraction": ("extraction_method",),
    "comparison": ("comparison_method",),
    "risk": ("analysis_method",),
    "evidence": ("verification_method",),
}


def analysis_mode_for(kind: str) -> str:
    settings = get_settings()
    if kind == "extraction":
        return settings.extraction_mode
    if kind in {"comparison", "risk", "evidence"}:
        return settings.analysis_mode
    return "deterministic"


def provenance(
    kind: str,
    *,
    method: str,
    schema_version: str | None = None,
    started_at: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    completed_at = utc_now()
    model_dependent = method in {"llm", "deterministic_fallback"}
    return {
        "kind": kind,
        "method": method,
        "model": settings.azure_openai_model or None,
        "deployment": settings.tool_deployment_name or None,
        "prompt_version": prompt_version(
            {
                "extraction": "document_extraction",
                "comparison": "semantic_comparison",
                "risk": "risk_analysis",
                "evidence": "evidence_verification",
            }.get(kind, kind)
        ),
        "schema_version": schema_version or SCHEMA_VERSION,
        "analysis_schema_version": ANALYSIS_SCHEMA_VERSION,
        "analysis_mode": analysis_mode_for(kind if kind != "risk" else "risk"),
        "started_at": started_at or completed_at,
        "completed_at": completed_at,
        "deterministic": not model_dependent,
        "model_dependent": model_dependent,
    }


def empty_stage_results() -> dict[str, Any]:
    return {
        "extractions": {},
        "comparisons": {},
        "risks": {},
        "evidence": None,
        "scores": {},
    }


def get_stage_results(analysis: dict[str, Any] | None) -> dict[str, Any]:
    payload = dict((analysis or {}).get("stage_results") or {})
    base = empty_stage_results()
    for key, default in base.items():
        payload.setdefault(key, default if not isinstance(default, dict) else dict(default))
    return payload


def completed_extraction(record: EvaluationRecord, vendor_id: str) -> dict[str, Any] | None:
    analysis = record.analysis or {}
    staged = ((analysis.get("stage_results") or {}).get("extractions") or {}).get(vendor_id)
    if staged and staged.get("completed") and staged.get("payload") is not None:
        return copy.deepcopy(staged["payload"])
    extraction = (analysis.get("extractions") or {}).get(vendor_id)
    if extraction:
        return copy.deepcopy(extraction)
    return None


def completed_comparison(record: EvaluationRecord, vendor_id: str) -> dict[str, Any] | None:
    analysis = record.analysis or {}
    staged = ((analysis.get("stage_results") or {}).get("comparisons") or {}).get(vendor_id)
    if staged and staged.get("completed") and staged.get("payload") is not None:
        return copy.deepcopy(staged["payload"])
    comparison = (analysis.get("comparisons") or {}).get(vendor_id)
    if comparison:
        return copy.deepcopy(comparison)
    return None


def completed_risks(record: EvaluationRecord, vendor_id: str) -> list[dict[str, Any]] | None:
    analysis = record.analysis or {}
    staged = ((analysis.get("stage_results") or {}).get("risks") or {}).get(vendor_id)
    if staged and staged.get("completed"):
        return copy.deepcopy(staged.get("payload") or [])
    risks = [item for item in (analysis.get("risks") or []) if item.get("vendor_id") == vendor_id]
    if risks or vendor_id in ((analysis.get("stage_results") or {}).get("risks") or {}):
        return copy.deepcopy(risks)
    return None


def completed_evidence(record: EvaluationRecord) -> list[dict[str, Any]] | None:
    analysis = record.analysis or {}
    staged = (analysis.get("stage_results") or {}).get("evidence")
    if isinstance(staged, dict) and staged.get("completed"):
        return copy.deepcopy(staged.get("payload") or [])
    evidence = analysis.get("evidence")
    if evidence:
        return copy.deepcopy(evidence)
    return None


def persist_stage(
    analysis: dict[str, Any],
    *,
    stage: str,
    entity_id: str | None,
    payload: Any,
    provenance_payload: dict[str, Any],
) -> dict[str, Any]:
    analysis = dict(analysis or {})
    results = get_stage_results(analysis)
    snapshot = {
        "snapshot_id": new_id("snap"),
        "completed": True,
        "immutable": True,
        "payload": copy.deepcopy(payload),
        "provenance": provenance_payload,
    }
    if stage == "extraction" and entity_id:
        results["extractions"][entity_id] = snapshot
        extractions = dict(analysis.get("extractions") or {})
        extractions[entity_id] = copy.deepcopy(payload)
        analysis["extractions"] = extractions
    elif stage == "comparison" and entity_id:
        results["comparisons"][entity_id] = snapshot
        comparisons = dict(analysis.get("comparisons") or {})
        comparisons[entity_id] = copy.deepcopy(payload)
        analysis["comparisons"] = comparisons
    elif stage == "risk" and entity_id:
        results["risks"][entity_id] = snapshot
        existing = [item for item in (analysis.get("risks") or []) if item.get("vendor_id") != entity_id]
        analysis["risks"] = existing + copy.deepcopy(payload)
    elif stage == "evidence":
        results["evidence"] = snapshot
        analysis["evidence"] = copy.deepcopy(payload)
    elif stage == "score" and entity_id:
        results["scores"][entity_id] = snapshot
        scores = dict(analysis.get("scores") or {})
        scores[entity_id] = copy.deepcopy(payload)
        analysis["scores"] = scores
    analysis["stage_results"] = results
    analysis["determinism"] = determinism_map(analysis)
    return analysis


def freeze_report_snapshot(analysis: dict[str, Any]) -> dict[str, Any]:
    analysis = dict(analysis or {})
    existing = analysis.get("report_snapshot")
    if isinstance(existing, dict) and existing.get("immutable") and existing.get("complete"):
        return analysis
    results = get_stage_results(analysis)
    snapshot = {
        "snapshot_id": new_id("snap"),
        "immutable": True,
        "complete": True,
        "frozen_at": utc_now(),
        "schema_version": ANALYSIS_SCHEMA_VERSION,
        "extractions": copy.deepcopy(analysis.get("extractions") or {}),
        "comparisons": copy.deepcopy(analysis.get("comparisons") or {}),
        "risks": copy.deepcopy(analysis.get("risks") or []),
        "evidence": copy.deepcopy(analysis.get("evidence") or []),
        "stage_results": copy.deepcopy(results),
        "provenance": {
            "kind": "report",
            "analysis_schema_version": ANALYSIS_SCHEMA_VERSION,
            "schema_version": SCHEMA_VERSION,
            "frozen_at": utc_now(),
        },
    }
    analysis["report_snapshot"] = snapshot
    history = list(analysis.get("snapshot_history") or [])
    history.append({"snapshot_id": snapshot["snapshot_id"], "kind": "report", "frozen_at": snapshot["frozen_at"]})
    analysis["snapshot_history"] = history
    analysis["determinism"] = determinism_map(analysis)
    return analysis


def archive_current_analysis(analysis: dict[str, Any]) -> dict[str, Any]:
    analysis = dict(analysis or {})
    history = list(analysis.get("snapshot_history") or [])
    current = analysis.get("report_snapshot")
    if current:
        history.append(
            {
                "snapshot_id": current.get("snapshot_id"),
                "kind": "archived_report",
                "archived_at": utc_now(),
                "snapshot": copy.deepcopy(current),
            }
        )
    elif analysis.get("stage_results") or analysis.get("extractions"):
        history.append(
            {
                "snapshot_id": new_id("snap"),
                "kind": "archived_stages",
                "archived_at": utc_now(),
                "snapshot": {
                    "extractions": copy.deepcopy(analysis.get("extractions") or {}),
                    "comparisons": copy.deepcopy(analysis.get("comparisons") or {}),
                    "risks": copy.deepcopy(analysis.get("risks") or []),
                    "evidence": copy.deepcopy(analysis.get("evidence") or []),
                    "stage_results": copy.deepcopy(analysis.get("stage_results") or {}),
                    "scores": copy.deepcopy(analysis.get("scores") or {}),
                },
            }
        )
    preserved = {
        "llm_operations": list(analysis.get("llm_operations") or []),
        "llm_usage": analysis.get("llm_usage"),
        "snapshot_history": history,
        "requirement_canonicalization": analysis.get("requirement_canonicalization"),
    }
    return {key: value for key, value in preserved.items() if value not in (None, [], {})}


def scoring_snapshot(record: EvaluationRecord) -> dict[str, Any]:
    analysis = record.analysis or {}
    frozen = analysis.get("report_snapshot")
    if isinstance(frozen, dict) and frozen.get("immutable") and frozen.get("complete"):
        return {
            "snapshot_id": frozen.get("snapshot_id"),
            "extractions": copy.deepcopy(frozen.get("extractions") or {}),
            "comparisons": copy.deepcopy(frozen.get("comparisons") or {}),
            "risks": copy.deepcopy(frozen.get("risks") or []),
            "evidence": copy.deepcopy(frozen.get("evidence") or []),
        }
    return {
        "snapshot_id": None,
        "extractions": copy.deepcopy(analysis.get("extractions") or {}),
        "comparisons": copy.deepcopy(analysis.get("comparisons") or {}),
        "risks": copy.deepcopy(analysis.get("risks") or []),
        "evidence": copy.deepcopy(analysis.get("evidence") or []),
    }


def determinism_map(analysis: dict[str, Any] | None = None) -> dict[str, Any]:
    analysis = analysis or {}
    results = get_stage_results(analysis)
    extraction_methods = {
        key: ((item.get("provenance") or {}).get("method") or (item.get("payload") or {}).get("extraction_method"))
        for key, item in (results.get("extractions") or {}).items()
    }
    comparison_methods = {
        key: ((item.get("provenance") or {}).get("method") or (item.get("payload") or {}).get("comparison_method"))
        for key, item in (results.get("comparisons") or {}).items()
    }
    return {
        "deterministic": [
            "document_text_extraction",
            "source_excerpt_validation",
            "weight_normalization",
            "mandatory_requirement_evaluation",
            "vendor_scoring",
            "ranking",
            "report_assembly_from_snapshot",
        ],
        "model_dependent": [
            "llm_document_extraction",
            "semantic_comparison",
            "risk_analysis",
            "evidence_verification",
        ],
        "hybrid": [
            "extraction_with_deterministic_validation_or_fallback",
            "comparison_after_source_validation",
            "evidence_status_after_source_aggregation",
        ],
        "current_methods": {
            "extractions": extraction_methods,
            "comparisons": comparison_methods,
        },
    }
