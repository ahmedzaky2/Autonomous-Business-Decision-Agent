from __future__ import annotations

import json
from typing import Any, Type

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from app.services.analysis import generate_report_from_analysis, score_one_vendor
from app.services.evidence import parse_claims_payload
from app.store import store
from app.tasks.models import TaskDefinition
from app.tasks.services import (
    analyze_task_risks,
    compare_against_requirements,
    extract_document_information,
    generate_structured_report,
    get_task_context,
    load_definition,
    search_documents,
    verify_task_evidence,
)
from app.tasks.store import execution_store
from app.tools.crew_tools import build_tools as build_vendor_tools
from app.tools.runtime import execute_tool


class ExecutionInput(BaseModel):
    execution_id: str = Field(..., description="Task execution ID")


class DocumentInput(BaseModel):
    document_id: str = Field(..., description="Document ID")


class SearchInput(BaseModel):
    query: str = Field(..., description="Search query")


class CompareInput(BaseModel):
    document_id: str | None = Field(default=None, description="Optional document ID")


class VerifyInput(BaseModel):
    claims_json: str = Field(default="[]", description="JSON list of claims")


def _execution(execution_id: str):
    record = execution_store.get(execution_id)
    if record is None:
        raise ValueError(f"Execution {execution_id} was not found.")
    return record


def _require_tool(definition: TaskDefinition, name: str) -> None:
    if name not in definition.available_tools:
        raise ValueError(f"Tool {name} is not available for task {definition.task_id}.")


class GetTaskContextTool(BaseTool):
    name: str = "get_task_context"
    description: str = "Retrieve the task objective, schemas, documents, allowed tools, and previous stage results."
    args_schema: Type[BaseModel] = ExecutionInput
    execution_id: str = ""

    def _run(self, execution_id: str) -> str:
        execution_id = execution_id or self.execution_id
        result = execute_tool(execution_id, self.name, {"execution_id": execution_id}, lambda: get_task_context(_execution(execution_id)))
        return json.dumps(result, default=str)


class ExtractDocumentInformationTool(BaseTool):
    name: str = "extract_document_information"
    description: str = "Extract structured facts from one uploaded document using the task extraction schema."
    args_schema: Type[BaseModel] = DocumentInput
    execution_id: str = ""

    def _run(self, document_id: str) -> str:
        execution_id = self.execution_id
        result = execute_tool(
            execution_id,
            self.name,
            {"document_id": document_id},
            lambda: extract_document_information(_execution(execution_id), document_id),
        )
        return json.dumps(result, default=str)


class SearchDocumentsTool(BaseTool):
    name: str = "search_documents"
    description: str = "Search uploaded document text and return matching page excerpts."
    args_schema: Type[BaseModel] = SearchInput
    execution_id: str = ""

    def _run(self, query: str) -> str:
        execution_id = self.execution_id
        result = execute_tool(
            execution_id,
            self.name,
            {"query": query[:200]},
            lambda: search_documents(_execution(execution_id), query),
        )
        return json.dumps(result, default=str)


class CompareAgainstRequirementsTool(BaseTool):
    name: str = "compare_against_requirements"
    description: str = "Compare extracted facts against the task requirements or review checklist."
    args_schema: Type[BaseModel] = CompareInput
    execution_id: str = ""

    def _run(self, document_id: str | None = None) -> str:
        execution_id = self.execution_id
        result = execute_tool(
            execution_id,
            self.name,
            {"document_id": document_id},
            lambda: compare_against_requirements(_execution(execution_id), document_id),
        )
        return json.dumps(result, default=str)


class AnalyzeRisksTool(BaseTool):
    name: str = "analyze_risks"
    description: str = "Identify missing, conflicting, or ambiguous information and related risks."
    args_schema: Type[BaseModel] = ExecutionInput
    execution_id: str = ""

    def _run(self, execution_id: str) -> str:
        execution_id = execution_id or self.execution_id
        result = execute_tool(execution_id, self.name, {"execution_id": execution_id}, lambda: analyze_task_risks(_execution(execution_id)))
        return json.dumps(result, default=str)


class VerifyEvidenceTool(BaseTool):
    name: str = "verify_evidence"
    description: str = "Verify claims against uploaded documents. Python validates excerpts and document ownership."
    args_schema: Type[BaseModel] = VerifyInput
    execution_id: str = ""

    def _run(self, claims_json: str = "[]") -> str:
        execution_id = self.execution_id
        claims = parse_claims_payload(claims_json)
        result = execute_tool(
            execution_id,
            self.name,
            {"claims_json": claims_json[:300]},
            lambda: verify_task_evidence(_execution(execution_id), claims or None),
        )
        return json.dumps(result, default=str)


class GenerateStructuredReportTool(BaseTool):
    name: str = "generate_structured_report"
    description: str = "Assemble and validate the structured task output from frozen analysis snapshots."
    args_schema: Type[BaseModel] = ExecutionInput
    execution_id: str = ""

    def _run(self, execution_id: str) -> str:
        execution_id = execution_id or self.execution_id
        result = execute_tool(
            execution_id,
            self.name,
            {"execution_id": execution_id},
            lambda: generate_structured_report(_execution(execution_id)),
        )
        return json.dumps(result, default=str)


class EvaluateMandatoryVendorRequirementsTool(BaseTool):
    name: str = "evaluate_mandatory_vendor_requirements"
    description: str = "Evaluate vendor mandatory requirements using deterministic rules. Does not invent eligibility."
    args_schema: Type[BaseModel] = ExecutionInput
    evaluation_id: str = ""

    def _run(self, execution_id: str) -> str:
        evaluation_id = self.evaluation_id or execution_id
        record = store.get(evaluation_id)
        if record is None:
            raise ValueError("Vendor evaluation was not found.")

        def _inner():
            results = []
            for vendor in record.vendors:
                score = score_one_vendor(store.get(evaluation_id) or record, vendor.vendor_id)
                results.append(
                    {
                        "vendor_id": vendor.vendor_id,
                        "mandatory_failures": score.get("mandatory_failures"),
                        "mandatory_compliant": score.get("mandatory_compliant"),
                        "rank_eligible": score.get("rank_eligible"),
                    }
                )
            return results

        result = execute_tool(evaluation_id, self.name, {"evaluation_id": evaluation_id}, _inner)
        return json.dumps(result, default=str)


class RankVendorsTool(BaseTool):
    name: str = "rank_vendors"
    description: str = "Rank vendors from deterministic scores. Mandatory failures remain ineligible for award."
    args_schema: Type[BaseModel] = ExecutionInput
    evaluation_id: str = ""

    def _run(self, execution_id: str) -> str:
        evaluation_id = self.evaluation_id or execution_id
        record = store.get(evaluation_id)
        if record is None:
            raise ValueError("Vendor evaluation was not found.")
        report = generate_report_from_analysis(record)
        result = execute_tool(
            evaluation_id,
            self.name,
            {"evaluation_id": evaluation_id},
            lambda: {
                "ranking": report.get("ranking"),
                "recommended_vendor_name": report.get("recommended_vendor_name"),
            },
        )
        return json.dumps(result, default=str)


GENERIC_TOOL_BUILDERS = {
    "get_task_context": GetTaskContextTool,
    "extract_document_information": ExtractDocumentInformationTool,
    "search_documents": SearchDocumentsTool,
    "compare_against_requirements": CompareAgainstRequirementsTool,
    "analyze_risks": AnalyzeRisksTool,
    "verify_evidence": VerifyEvidenceTool,
    "generate_structured_report": GenerateStructuredReportTool,
}


def build_tools_for_task(definition: TaskDefinition, *, execution_id: str, evaluation_id: str | None = None) -> list[BaseTool]:
    if definition.domain == "vendor_evaluation":
        tools = build_vendor_tools(evaluation_id or execution_id)
        extra_mandatory = EvaluateMandatoryVendorRequirementsTool()
        extra_mandatory.evaluation_id = evaluation_id or execution_id
        extra_rank = RankVendorsTool()
        extra_rank.evaluation_id = evaluation_id or execution_id
        allowed = set(definition.available_tools)
        selected = [tool for tool in tools if tool.name in allowed]
        if "evaluate_mandatory_vendor_requirements" in allowed:
            selected.append(extra_mandatory)
        if "rank_vendors" in allowed:
            selected.append(extra_rank)
        return selected

    built: list[BaseTool] = []
    for name in definition.available_tools:
        builder = GENERIC_TOOL_BUILDERS.get(name)
        if builder is None:
            continue
        tool = builder()
        tool.execution_id = execution_id
        built.append(tool)
    return built
