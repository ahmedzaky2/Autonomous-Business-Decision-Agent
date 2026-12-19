"""Version identifiers recorded on analysis snapshots and LLM operations."""

from __future__ import annotations

PROMPT_VERSIONS = {
    "document_extraction": "extract.v2.5",
    "semantic_comparison": "compare.v2.5",
    "risk_analysis": "risk.v2.5",
    "evidence_verification": "evidence.v2.5",
}

SCHEMA_VERSION = "vendor_evaluation.v1"
ANALYSIS_SCHEMA_VERSION = "analysis_snapshot.v1"


def prompt_version(purpose: str) -> str:
    return PROMPT_VERSIONS.get(purpose, "unknown")
