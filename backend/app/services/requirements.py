from __future__ import annotations

import re
from typing import Any

from app.schemas import BusinessRequirements, EvaluationCriteria, MandatoryRequirement


def _percents(text: str) -> list[float]:
    return [float(item) for item in re.findall(r"(\d+(?:\.\d+)?)\s*%", text or "")]


def _unique_percents(text: str) -> list[float]:
    values: list[float] = []
    for item in _percents(text):
        if item not in values:
            values.append(item)
    return values


def agreed_sla_percent(requirement: MandatoryRequirement) -> float | None:
    name_percents = _unique_percents(requirement.name)
    description_percents = _unique_percents(requirement.description)
    if name_percents and description_percents:
        if name_percents == description_percents and len(name_percents) == 1:
            return name_percents[0]
        return None
    if len(name_percents) == 1:
        return name_percents[0]
    if len(description_percents) == 1:
        return description_percents[0]
    return None


def canonicalize_evaluation(criteria: EvaluationCriteria) -> tuple[EvaluationCriteria, list[str]]:
    updated = criteria.model_copy(deep=True)
    notes: list[str] = []
    for requirement in updated.mandatory_requirements:
        if requirement.rule != "min_sla_uptime":
            continue
        agreed = agreed_sla_percent(requirement)
        if agreed is None:
            continue
        if requirement.threshold is None or abs(requirement.threshold - agreed) > 1e-6:
            notes.append(
                f"Aligned mandatory threshold for '{requirement.name}' from {requirement.threshold} to {agreed} "
                "because the requirement name and description agree on that percentage."
            )
            requirement.threshold = agreed
    return updated, notes


def canonicalize_requirements(requirements: BusinessRequirements) -> tuple[BusinessRequirements, list[str]]:
    updated = requirements.model_copy(deep=True)
    evaluation, notes = canonicalize_evaluation(updated.evaluation)
    updated.evaluation = evaluation
    return updated, notes


def validate_requirement_definitions(requirements: BusinessRequirements | EvaluationCriteria) -> list[str]:
    criteria = requirements.evaluation if isinstance(requirements, BusinessRequirements) else requirements
    summary = requirements.summary if isinstance(requirements, BusinessRequirements) else ""
    issues: list[str] = []
    sla_requirement: MandatoryRequirement | None = None

    for requirement in criteria.mandatory_requirements:
        blob = f"{requirement.name} {requirement.description}"
        named_percents = _percents(blob)
        if requirement.rule == "min_sla_uptime":
            sla_requirement = requirement
            if requirement.threshold is None:
                issues.append(
                    f"Mandatory requirement '{requirement.name}' uses min_sla_uptime but has no configured threshold."
                )
            elif named_percents and any(abs(item - requirement.threshold) > 1e-6 for item in named_percents):
                issues.append(
                    f"Mandatory requirement '{requirement.name}' names {named_percents} but threshold is {requirement.threshold}."
                )
        elif named_percents and requirement.threshold is not None:
            if any(abs(item - requirement.threshold) > 1e-6 for item in named_percents):
                issues.append(
                    f"Mandatory requirement '{requirement.name}' names {named_percents} but threshold is {requirement.threshold}."
                )

    if sla_requirement and sla_requirement.threshold is not None and summary:
        summary_match = re.search(
            r"(?:availability|uptime)[^%]{0,40}?(\d+(?:\.\d+)?)\s*%",
            summary,
            re.IGNORECASE,
        )
        if summary_match:
            summary_threshold = float(summary_match.group(1))
            if abs(summary_threshold - sla_requirement.threshold) > 1e-6:
                issues.append(
                    "Requirements summary availability "
                    f"{summary_threshold}% does not match configured mandatory threshold {sla_requirement.threshold}% "
                    f"for '{sla_requirement.name}'."
                )
    return issues


def requirement_payload(requirement: MandatoryRequirement) -> dict[str, Any]:
    return requirement.model_dump()
