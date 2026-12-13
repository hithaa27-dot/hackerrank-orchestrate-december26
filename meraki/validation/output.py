"""Submission CSV serialization and schema validation."""

from __future__ import annotations

import csv
import json
import math
import os
import tempfile
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from meraki.agent import CampaignDecision, orchestrate_request
from meraki.decision import AllocationQuote, Placement


OUTPUT_COLUMNS = (
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
)

_METRIC_STATUSES = {
    "confirmed",
    "pending",
    "unavailable",
    "partial_window",
    "projected",
}
_METRIC_REQUIRED_FIELDS = {"ad_variant_id", "scope", "primary", "secondary"}
_METRIC_OPTIONAL_FIELDS = {"spend_usd", "qualifying_outcomes"}
_CREATIVE_REQUIRED_FIELDS = {"ad_variant_id", "element", "proposed_change"}
_CREATIVE_OPTIONAL_FIELDS = {"reference", "reason", "source_id"}
_ANALYZED_COMPARISON_FIELDS = {
    "status",
    "comparison_id",
    "arms",
    "varied",
    "held_fixed",
    "finding",
}
_PROPOSED_COMPARISON_FIELDS = {
    "status",
    "comparison_id",
    "arms",
    "varied",
    "held_fixed",
    "decision_rule",
}
_PROPOSED_COMPARISON_OPTIONAL_FIELDS = {
    "estimated_cost_usd",
    "available_for_test_usd",
    "fits_budget",
    "fits_deadline",
    "sample_size",
    "timing",
    "forecast",
}
_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_REQUEST_SOURCE_PREFIX = "dataset/marketing_requests.csv::case_id="


class OutputValidationError(ValueError):
    """Raised when a submission row or CSV violates the published contract."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = tuple(errors)
        super().__init__("Output validation failed: " + "; ".join(self.errors))


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        result = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be a finite number")
    return result


def _number(value: object) -> int | float | None:
    if value is None:
        return None
    parsed = _decimal(value, "JSON number")
    if parsed == parsed.to_integral_value():
        return int(parsed)
    number = float(parsed)
    if not math.isfinite(number):
        raise ValueError("JSON number is outside the finite float range")
    return number


def _money_text(value: Decimal) -> str:
    normalized = value.normalize()
    return format(normalized, "f") if normalized else "0"


def _json_text(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON numeric constant: {value}")


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _load_json_array(value: str, column: str, row_number: int) -> list[Any]:
    try:
        decoded = json.loads(
            value,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_json_constant,
        )
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        raise OutputValidationError(
            (f"row {row_number} column {column} is not valid JSON: {exc}",)
        ) from exc
    if not isinstance(decoded, list):
        raise OutputValidationError(
            (f"row {row_number} column {column} must be a JSON array",)
        )
    if any(not isinstance(item, dict) for item in decoded):
        raise OutputValidationError(
            (f"row {row_number} column {column} must contain JSON objects only",)
        )
    return decoded


def _source_id_from_reference(reference: str) -> str | None:
    if reference.startswith(_REQUEST_SOURCE_PREFIX):
        return reference[len(_REQUEST_SOURCE_PREFIX) :]
    if "::" not in reference:
        return None
    record = reference.split("::", 1)[1]
    if "=" in record:
        return record.rsplit("=", 1)[1].split("/", 1)[0]
    if "." in record:
        return record.rsplit(".", 1)[1].split("/", 1)[0]
    return None


def _source_id_for_item(item: object) -> str | None:
    source = getattr(item, "source", "")
    details = getattr(item, "details", {})
    if source == "dataset/ab_tests.sqlite":
        comparison_id = details.get("comparison_id")
        if isinstance(comparison_id, str) and comparison_id:
            return comparison_id
    reference = getattr(item, "source_reference", None)
    if isinstance(reference, str):
        parsed = _source_id_from_reference(reference)
        if parsed:
            return parsed
    for field in ("delivery_id", "scope_id", "ad_id", "campaign_id"):
        candidate = getattr(item, field, None)
        if isinstance(candidate, str) and candidate:
            return candidate
    return None


def _reference_index(
    decision: CampaignDecision,
) -> tuple[dict[str, str], set[str]]:
    index: dict[str, str] = {}
    source_ids: set[str] = {decision.request.case_id}
    for item in decision.evidence_bundle.evidence:
        source_id = _source_id_for_item(item)
        if source_id:
            source_ids.add(source_id)
            index[item.evidence_id] = source_id
            index[item.source_reference] = source_id
        for field in ("ad_id", "scope_id", "delivery_id", "campaign_id"):
            candidate = getattr(item, field)
            if isinstance(candidate, str) and candidate:
                source_ids.add(candidate)
        for field in ("comparison_id", "arm_id", "asset_id", "report_id"):
            candidate = item.details.get(field)
            if isinstance(candidate, str) and candidate:
                source_ids.add(candidate)
    for issue in decision.evidence_bundle.issues:
        for reference in issue.source_references:
            source_id = _source_id_from_reference(reference)
            if source_id:
                source_ids.add(source_id)
                index[reference] = source_id
    for issue in (*decision.metrics.issues, *decision.creative.issues):
        for reference in issue.evidence_refs:
            if reference in index:
                continue
            source_id = _source_id_from_reference(reference)
            if source_id:
                source_ids.add(source_id)
                index[reference] = source_id
    index[_REQUEST_SOURCE_PREFIX + decision.request.case_id] = decision.request.case_id
    for allocation in decision.budget.allocations:
        if allocation.quote_reference:
            source_ids.add(allocation.quote_reference)
            index[allocation.quote_reference] = allocation.quote_reference
    return index, source_ids


def _source_id(
    reference: str,
    reference_index: Mapping[str, str],
) -> str:
    source_id = reference_index.get(reference)
    if source_id is None:
        source_id = _source_id_from_reference(reference)
    if source_id is None:
        raise OutputValidationError(
            (f"evidence reference cannot be mapped to a source ID: {reference}",)
        )
    return source_id


def _metric_objective_name(decision: CampaignDecision) -> str:
    return decision.request.objective


def _decision_metrics(decision: CampaignDecision) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for delivery in decision.metrics.deliveries:
        outcomes = delivery.qualifying_outcomes.value
        spend = delivery.spend_usd
        record: dict[str, Any] = {
            "ad_variant_id": delivery.ad_id,
            "scope": {"scope_id": delivery.scope_id},
        }
        if spend is not None and outcomes is not None:
            record["spend_usd"] = _number(spend)
            record["qualifying_outcomes"] = _number(outcomes)
        record["primary"] = {
            "name": _metric_objective_name(decision),
            "value": _number(delivery.primary.value),
            "unit": (
                "count"
                if decision.request.objective == "max_confirmed_outcomes"
                else delivery.primary.unit
            ),
            "status": delivery.primary.status,
        }
        record["secondary"] = {
            "name": delivery.secondary.name,
            "value": _number(delivery.secondary.value),
            "unit": delivery.secondary.unit,
            "status": delivery.secondary.status,
            "operator": delivery.secondary.operator,
            "limit": _number(delivery.secondary.limit),
            "meets_limit": delivery.secondary.meets_limit,
        }
        records.append(record)
    return records


def _segment_time(milliseconds: object) -> str | None:
    if isinstance(milliseconds, bool) or not isinstance(milliseconds, (int, float)):
        return None
    if not math.isfinite(float(milliseconds)) or milliseconds < 0:
        return None
    total_milliseconds = int(milliseconds)
    minutes, remainder = divmod(total_milliseconds, 60_000)
    seconds, fraction = divmod(remainder, 1_000)
    if fraction:
        return f"{minutes:02d}:{seconds:02d}.{fraction:03d}"
    return f"{minutes:02d}:{seconds:02d}"


def _creative_recommendations(decision: CampaignDecision) -> list[dict[str, Any]]:
    reference_index, _ = _reference_index(decision)
    items_by_id = {
        item.evidence_id: item for item in decision.evidence_bundle.evidence
    }
    recommendations: list[dict[str, Any]] = []
    for insight in decision.creative.insights:
        if insight.recommendation_type == "evidence_gap":
            continue
        video_segments = [
            items_by_id[reference]
            for reference in insight.evidence_refs
            if reference in items_by_id
            and items_by_id[reference].source
            == "dataset/video_segment_metrics.sqlite"
            and items_by_id[reference].metric_name == "video_segment_engagement"
        ]
        if video_segments:
            element = "video opening"
        elif insight.recommendation_type == "evidence_based_baseline":
            element = "creative baseline"
        elif "copy" in insight.recommendation.lower() or "cta" in insight.recommendation.lower():
            element = "copy/CTA"
        else:
            element = "creative evidence"

        recommendation: dict[str, Any] = {
            "ad_variant_id": insight.ad_id,
            "element": element,
            "proposed_change": insight.recommendation,
        }
        if video_segments:
            spans = []
            for item in sorted(
                video_segments,
                key=lambda value: (
                    value.details.get("segment_start_ms", 0),
                    value.details.get("segment_end_ms", 0),
                ),
            ):
                start = _segment_time(item.details.get("segment_start_ms"))
                end = _segment_time(item.details.get("segment_end_ms"))
                if start is not None and end is not None:
                    spans.append(f"{start}–{end}")
            if spans:
                recommendation["reference"] = "; ".join(dict.fromkeys(spans))
        if insight.reasoning:
            recommendation["reason"] = insight.reasoning
        if insight.evidence_refs:
            recommendation["source_id"] = _source_id(
                insight.evidence_refs[0],
                reference_index,
            )
        recommendations.append(recommendation)
    return recommendations


def _metric_finding(delivery: object, objective: str) -> str:
    primary = delivery.primary
    primary_name = objective
    primary_value = (
        "null" if primary.value is None else _money_text(_decimal(primary.value, "primary metric"))
    )
    primary_text = (
        f"{primary_name} {primary_value} {primary.unit} ({primary.status})"
    )
    secondary = delivery.secondary
    secondary_value = (
        "null"
        if secondary.value is None
        else _money_text(_decimal(secondary.value, "secondary metric"))
    )
    secondary_limit = (
        "null"
        if secondary.limit is None
        else _money_text(_decimal(secondary.limit, "secondary limit"))
    )
    secondary_text = (
        f"{secondary.name} {secondary_value} {secondary.unit} ({secondary.status}, "
        f"{secondary.operator} {secondary_limit}, meets_limit={secondary.meets_limit})"
    )
    spend_text = (
        "spend unavailable"
        if delivery.spend_usd is None
        else f"spend USD {_money_text(_decimal(delivery.spend_usd, 'spend'))}"
    )
    outcomes = delivery.qualifying_outcomes
    outcome_text = (
        f"qualifying outcomes {outcomes.value} ({outcomes.status})"
    )
    return (
        f"{delivery.ad_id}/{delivery.scope_id}, delivery {delivery.delivery_id}: "
        f"{primary_text}; {secondary_text}; {spend_text}; {outcome_text}"
    )


def _comparisons(decision: CampaignDecision) -> list[dict[str, Any]]:
    comparisons: list[dict[str, Any]] = []
    for comparison in decision.metrics.comparisons:
        if len(comparison.arms) < 2:
            continue
        arms = sorted(comparison.arms, key=lambda arm: arm.arm_id)
        varied = sorted({arm.changed_element for arm in arms if arm.changed_element})
        held_fixed = sorted({arm.held_fixed for arm in arms if arm.held_fixed})
        findings = []
        for arm in arms:
            if arm.deliveries:
                details = "; ".join(
                    _metric_finding(delivery, decision.request.objective)
                    for delivery in sorted(
                        arm.deliveries,
                        key=lambda delivery: (
                            delivery.ad_id,
                            delivery.scope_id,
                            delivery.delivery_id,
                        ),
                    )
                )
            else:
                details = "no linked delivery metrics are available"
            findings.append(f"{arm.arm_id}: {details}")
        finding = (
            "Reported arm-level results: "
            + "; ".join(findings)
            + ". Results are descriptive; they do not establish that the varied "
            "element caused any difference."
        )
        comparisons.append(
            {
                "status": "analyzed",
                "comparison_id": comparison.comparison_id,
                "arms": [arm.arm_id for arm in arms],
                "varied": varied,
                "held_fixed": held_fixed,
                "finding": finding,
            }
        )
    return comparisons


def _statement_citations(
    decision: CampaignDecision,
    reference_index: Mapping[str, str],
) -> list[dict[str, str]]:
    items_by_reference = {}
    for item in decision.evidence_bundle.evidence:
        items_by_reference[item.evidence_id] = item
        items_by_reference[item.source_reference] = item
    details_by_source: dict[str, set[str]] = {}

    def add(reference: str, detail: str) -> None:
        source_id = _source_id(reference, reference_index)
        item = items_by_reference.get(reference)
        if item is not None:
            facts = [f"source record {item.source}"]
            if item.metric_name:
                facts.append(f"{item.metric_name}={item.metric_value}")
            if item.quality:
                facts.append(f"quality={item.quality}")
            for name in ("ad_id", "scope_id", "delivery_id"):
                value = getattr(item, name)
                if value:
                    facts.append(f"{name}={value}")
            for name in (
                "stage",
                "denominator",
                "window_days",
                "comparison_id",
                "arm_id",
                "changed_element",
                "held_fixed",
                "max_spend_usd",
                "segment_start_ms",
                "segment_end_ms",
            ):
                value = item.details.get(name)
                if value is not None:
                    facts.append(f"{name}={value}")
            detail = "; ".join(facts)
        details_by_source.setdefault(source_id, set()).add(detail)

    request = decision.request
    add(
        _REQUEST_SOURCE_PREFIX + request.case_id,
        (
            f"Request objective={request.objective}; budget USD "
            f"{_money_text(request.budget_usd)}; success_event={request.success_event}; "
            f"protected metric {request.secondary_metric} "
            f"{request.secondary_operator} {_money_text(request.secondary_limit_pct)}%."
        ),
    )

    for delivery in decision.metrics.deliveries:
        detail = _metric_finding(delivery, decision.request.objective)
        references = {
            *delivery.primary.evidence_refs,
            *delivery.qualifying_outcomes.evidence_refs,
            *delivery.secondary.evidence_refs,
            *delivery.spend_evidence_refs,
        }
        for reference in references:
            add(reference, detail)

    for insight in decision.creative.insights:
        if insight.recommendation_type == "evidence_gap":
            continue
        detail = f"Supports the recommendation for {insight.ad_id}."
        for reference in insight.evidence_refs:
            add(reference, detail)

    for comparison in decision.metrics.comparisons:
        for arm in comparison.arms:
            for item in decision.evidence_bundle.evidence:
                if (
                    item.metric_name == "ab_test_design"
                    and item.details.get("comparison_id") == comparison.comparison_id
                    and item.details.get("arm_id") == arm.arm_id
                ):
                    add(
                        item.evidence_id,
                        (
                            f"Comparison {comparison.comparison_id}, arm {arm.arm_id}: "
                            f"varied {arm.changed_element}; held fixed {arm.held_fixed}."
                        ),
                    )
            for delivery in arm.deliveries:
                detail = (
                    f"Comparison {comparison.comparison_id}, arm {arm.arm_id}: "
                    + _metric_finding(delivery, decision.request.objective)
                )
                references = {
                    *delivery.primary.evidence_refs,
                    *delivery.qualifying_outcomes.evidence_refs,
                    *delivery.secondary.evidence_refs,
                    *delivery.spend_evidence_refs,
                }
                for reference in references:
                    add(reference, detail)

    for allocation in decision.budget.allocations:
        detail = (
            f"Explicit future quote for {allocation.ad_id}/{allocation.scope_id}: "
            f"USD {_money_text(allocation.recommended_amount_usd)}."
        )
        for reference in allocation.evidence_refs:
            add(reference, detail)
        add(
            allocation.quote_reference,
            f"Caller-supplied quote for {allocation.ad_id}/{allocation.scope_id}.",
        )

    return [
        {"source_id": source_id, "detail": "; ".join(sorted(details))}
        for source_id, details in sorted(details_by_source.items())
    ]


def _rationale(decision: CampaignDecision) -> str:
    request = decision.request
    budget = decision.budget
    statuses = sorted(
        {delivery.primary.status for delivery in decision.metrics.deliveries}
    )
    primary_status = ", ".join(statuses) if statuses else "unavailable"
    secondary_statuses = sorted(
        {delivery.secondary.status for delivery in decision.metrics.deliveries}
    )
    secondary_status = (
        ", ".join(secondary_statuses) if secondary_statuses else "unavailable"
    )
    guardrail = (
        f"{request.secondary_metric} {request.secondary_operator} "
        f"{_money_text(request.secondary_limit_pct)}%"
    )
    if budget.allocations:
        placements = ", ".join(
            f"{allocation.ad_id}/{allocation.scope_id} USD "
            f"{_money_text(allocation.recommended_amount_usd)}"
            for allocation in budget.allocations
        )
        return (
            f"Recommend {placements} for {request.objective}, within the request "
            f"budget of USD {_money_text(request.budget_usd)} and enforcing "
            f"{guardrail}. USD {_money_text(budget.unallocated_budget_usd)} remains "
            f"unallocated; primary evidence status: {primary_status}, protected "
            f"metric status: {secondary_status}."
        )

    blockers = [
        constraint.message
        for constraint in budget.constraints
        if constraint.code
        in {
            "question_constraints_unverified",
            "future_quote_missing",
            "performance_evidence_missing",
            "primary_metric_unavailable",
            "primary_evidence_unconfirmed",
            "no_confirmed_outcomes",
            "secondary_limit_not_confirmed",
            "campaign_budget_unavailable",
        }
    ]
    reason = blockers[0] if blockers else "No placement passed the deterministic allocation gates."
    return (
        f"No allocation is recommended for {request.objective}: {reason} Primary "
        f"evidence status: {primary_status}. The protected limit {guardrail} was "
        f"not relaxed (evidence status: {secondary_status}). USD "
        f"{_money_text(budget.unallocated_budget_usd)} of the USD "
        f"{_money_text(request.budget_usd)} request budget remains unallocated."
    )


def _build_output_row(decision: CampaignDecision) -> dict[str, str]:
    reference_index, _ = _reference_index(decision)
    allocations = [
        {
            "ad_variant_id": allocation.ad_id,
            "scope": {"scope_id": allocation.scope_id},
            "allocation_usd": _number(allocation.recommended_amount_usd),
        }
        for allocation in decision.budget.allocations
    ]
    metrics = _decision_metrics(decision)
    creative = _creative_recommendations(decision)
    comparisons = _comparisons(decision)
    citations = _statement_citations(decision, reference_index)
    return {
        "case_id": decision.request.case_id,
        "allocations_json": _json_text(allocations),
        "unallocated_budget_usd": _money_text(
            decision.budget.unallocated_budget_usd
        ),
        "decision_metrics_json": _json_text(metrics),
        "creative_recommendations_json": _json_text(creative),
        "comparisons_json": _json_text(comparisons),
        "evidence_refs_json": _json_text(citations),
        "rationale": _rationale(decision),
    }


def _input_ids(requests: Sequence[Mapping[str, str]]) -> tuple[str, ...]:
    case_ids: list[str] = []
    for index, request in enumerate(requests, start=1):
        case_id = request.get("case_id")
        if not isinstance(case_id, str) or not case_id:
            raise OutputValidationError(
                (f"input request {index} has no valid case_id",)
            )
        case_ids.append(case_id)
    if len(set(case_ids)) != len(case_ids):
        raise OutputValidationError(("input requests contain duplicate case_id values",))
    return tuple(case_ids)


def _is_number(value: object) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _object_keys(
    value: Mapping[str, Any],
    required: set[str],
    optional: set[str],
    label: str,
    errors: list[str],
) -> None:
    keys = set(value)
    missing = required - keys
    unsupported = keys - required - optional
    if missing:
        errors.append(f"{label} is missing fields: {', '.join(sorted(missing))}")
    if unsupported:
        errors.append(f"{label} has unsupported fields: {', '.join(sorted(unsupported))}")


def _validate_metric_record(
    record: Mapping[str, Any],
    row_index: int,
    errors: list[str],
) -> None:
    label = f"row {row_index} decision metric"
    _object_keys(
        record,
        _METRIC_REQUIRED_FIELDS,
        _METRIC_OPTIONAL_FIELDS,
        label,
        errors,
    )
    if not isinstance(record.get("ad_variant_id"), str) or not record["ad_variant_id"]:
        errors.append(f"{label} ad_variant_id must be a non-empty string")
    scope = record.get("scope")
    if not isinstance(scope, dict) or set(scope) != {"scope_id"}:
        errors.append(f"{label} scope must contain only scope_id")
    elif not isinstance(scope["scope_id"], str) or not scope["scope_id"]:
        errors.append(f"{label} scope_id must be a non-empty string")
    for key in ("spend_usd", "qualifying_outcomes"):
        if key in record and record[key] is not None and not _is_number(record[key]):
            errors.append(f"{label} {key} must be a finite number or null")
    if ("spend_usd" in record) != ("qualifying_outcomes" in record):
        errors.append(f"{label} spend_usd and qualifying_outcomes must appear together")

    primary = record.get("primary")
    if not isinstance(primary, dict):
        errors.append(f"{label} primary must be an object")
    else:
        expected = {"name", "value", "unit", "status"}
        if set(primary) != expected:
            errors.append(f"{label} primary must contain exactly {', '.join(sorted(expected))}")
        if not isinstance(primary.get("name"), str) or not primary["name"]:
            errors.append(f"{label} primary name must be a non-empty string")
        if not isinstance(primary.get("unit"), str) or not primary["unit"]:
            errors.append(f"{label} primary unit must be a non-empty string")
        if (
            not isinstance(primary.get("status"), str)
            or primary["status"] not in _METRIC_STATUSES
        ):
            errors.append(f"{label} primary status is invalid")
        if primary.get("value") is not None and not _is_number(primary["value"]):
            errors.append(f"{label} primary value must be a finite number or null")
        if primary.get("status") == "confirmed" and primary.get("value") is None:
            errors.append(f"{label} confirmed primary metric cannot have a null value")

    secondary = record.get("secondary")
    if not isinstance(secondary, dict):
        errors.append(f"{label} secondary must be an object")
    else:
        expected = {
            "name",
            "value",
            "unit",
            "status",
            "operator",
            "limit",
            "meets_limit",
        }
        optional_counts = {"numerator", "denominator"}
        if not expected <= set(secondary) or set(secondary) - expected - optional_counts:
            errors.append(
                f"{label} secondary must contain required fields {', '.join(sorted(expected))} and only optional numerator/denominator counts"
            )
        if ("numerator" in secondary) != ("denominator" in secondary):
            errors.append(f"{label} secondary numerator and denominator must appear together")
        for key in ("numerator", "denominator"):
            if key in secondary and (
                not _is_number(secondary[key]) or secondary[key] < 0
            ):
                errors.append(f"{label} secondary {key} must be a non-negative finite number")
        if not isinstance(secondary.get("name"), str) or not secondary["name"]:
            errors.append(f"{label} secondary name must be a non-empty string")
        if not isinstance(secondary.get("unit"), str) or not secondary["unit"]:
            errors.append(f"{label} secondary unit must be a non-empty string")
        if (
            not isinstance(secondary.get("status"), str)
            or secondary["status"] not in _METRIC_STATUSES
        ):
            errors.append(f"{label} secondary status is invalid")
        if (
            not isinstance(secondary.get("operator"), str)
            or secondary["operator"] not in {"<=", ">="}
        ):
            errors.append(f"{label} secondary operator must be <= or >=")
        if not _is_number(secondary.get("limit")):
            errors.append(f"{label} secondary limit must be a finite number")
        if secondary.get("value") is not None and not _is_number(secondary["value"]):
            errors.append(f"{label} secondary value must be a finite number or null")
        if (
            secondary.get("status") == "confirmed"
            and "denominator" in secondary
            and _is_number(secondary["denominator"])
            and secondary["denominator"] <= 0
        ):
            errors.append(f"{label} confirmed secondary rate denominator must be positive")
        if (
            secondary.get("meets_limit") is not None
            and not isinstance(secondary.get("meets_limit"), bool)
        ):
            errors.append(f"{label} meets_limit must be true, false, or null")
        if secondary.get("status") != "confirmed" and secondary.get("meets_limit") is not None:
            errors.append(f"{label} unavailable secondary evidence must use null meets_limit")


def _validate_json_objects(
    row: Mapping[str, str],
    row_index: int,
    valid_source_ids: set[str],
    errors: list[str],
) -> dict[str, list[dict[str, Any]]]:
    parsed = {
        column: _load_json_array(row[column], column, row_index)
        for column in OUTPUT_COLUMNS
        if column.endswith("_json")
    }

    for allocation in parsed["allocations_json"]:
        label = f"row {row_index} allocation"
        expected = {"ad_variant_id", "scope", "allocation_usd"}
        if set(allocation) != expected:
            errors.append(f"{label} must contain exactly {', '.join(sorted(expected))}")
        if not isinstance(allocation.get("ad_variant_id"), str) or not allocation["ad_variant_id"]:
            errors.append(f"{label} ad_variant_id must be a non-empty string")
        scope = allocation.get("scope")
        if not isinstance(scope, dict) or set(scope) != {"scope_id"}:
            errors.append(f"{label} scope must contain only scope_id")
        elif not isinstance(scope["scope_id"], str) or not scope["scope_id"]:
            errors.append(f"{label} scope_id must be a non-empty string")
        if not _is_number(allocation.get("allocation_usd")) or allocation["allocation_usd"] <= 0:
            errors.append(f"{label} allocation_usd must be a positive finite number")

    for metric in parsed["decision_metrics_json"]:
        _validate_metric_record(metric, row_index, errors)

    for recommendation in parsed["creative_recommendations_json"]:
        label = f"row {row_index} creative recommendation"
        _object_keys(
            recommendation,
            _CREATIVE_REQUIRED_FIELDS,
            _CREATIVE_OPTIONAL_FIELDS,
            label,
            errors,
        )
        ad_id = recommendation.get("ad_variant_id")
        if ad_id is not None and (not isinstance(ad_id, str) or not ad_id):
            errors.append(f"{label} ad_variant_id must be a non-empty string or null")
        for key in ("element", "proposed_change"):
            if not isinstance(recommendation.get(key), str) or not recommendation[key]:
                errors.append(f"{label} {key} must be a non-empty string")
        for key in ("reference", "reason"):
            if key in recommendation and recommendation[key] is not None and not isinstance(
                recommendation[key], str
            ):
                errors.append(f"{label} {key} must be a string or null")
        if "source_id" in recommendation:
            if (
                not isinstance(recommendation["source_id"], str)
                or recommendation["source_id"] not in valid_source_ids
            ):
                errors.append(f"{label} source_id is not a valid evidence reference")

    for comparison in parsed["comparisons_json"]:
        label = f"row {row_index} comparison"
        status = comparison.get("status")
        if status == "analyzed":
            expected = _ANALYZED_COMPARISON_FIELDS
            optional: set[str] = set()
        elif status == "proposed":
            expected = _PROPOSED_COMPARISON_FIELDS
            optional = _PROPOSED_COMPARISON_OPTIONAL_FIELDS
        else:
            errors.append(f"{label} status must be analyzed or proposed")
            continue
        _object_keys(comparison, expected, optional, label, errors)
        if status == "analyzed":
            if not isinstance(comparison.get("comparison_id"), str) or not comparison["comparison_id"]:
                errors.append(f"{label} analyzed comparison_id must be a non-empty string")
            if not isinstance(comparison.get("finding"), str) or not comparison["finding"]:
                errors.append(f"{label} finding must be a non-empty string")
        elif comparison.get("comparison_id") is not None:
            errors.append(f"{label} proposed comparison_id must be null")
        for key in ("arms", "varied", "held_fixed"):
            value = comparison.get(key)
            if not isinstance(value, list) or any(
                not isinstance(element, str) for element in value
            ):
                errors.append(f"{label} {key} must be an array of strings")
        if status == "proposed" and (
            not isinstance(comparison.get("decision_rule"), str)
            or not comparison["decision_rule"]
        ):
            errors.append(f"{label} decision_rule must be a non-empty string")
        if "estimated_cost_usd" in comparison and not _is_number(
            comparison["estimated_cost_usd"]
        ):
            errors.append(f"{label} estimated_cost_usd must be a finite number")
        if "available_for_test_usd" in comparison and not _is_number(
            comparison["available_for_test_usd"]
        ):
            errors.append(f"{label} available_for_test_usd must be a finite number")
        for key in ("fits_budget", "fits_deadline"):
            if key in comparison and not isinstance(comparison[key], bool):
                errors.append(f"{label} {key} must be a boolean")

    for reference in parsed["evidence_refs_json"]:
        if set(reference) != {"source_id", "detail"}:
            errors.append(
                f"row {row_index} evidence reference must contain exactly source_id and detail"
            )
            continue
        if (
            not isinstance(reference.get("source_id"), str)
            or reference["source_id"] not in valid_source_ids
        ):
            errors.append(f"row {row_index} contains an invalid evidence source_id")
        if not isinstance(reference.get("detail"), str) or not reference["detail"]:
            errors.append(f"row {row_index} evidence detail must be a non-empty string")

    if not parsed["evidence_refs_json"]:
        errors.append(f"row {row_index} must cite at least one source")

    return parsed


def validate_output_location(
    output_path: str | Path,
    repository_root: str | Path = _REPOSITORY_ROOT,
) -> Path:
    """Require the submission file to be repository-root output.csv."""
    root = Path(repository_root).expanduser().resolve()
    target = Path(output_path).expanduser()
    if not target.is_absolute():
        target = root / target
    target = target.resolve()
    expected = (root / "output.csv").resolve()
    if target != expected:
        raise OutputValidationError(
            (f"output must be written to the repository root path {expected}",)
        )
    return target


def validate_output_rows(
    requests: Sequence[Mapping[str, str]],
    rows: Sequence[Mapping[str, str]],
    decisions: Sequence[CampaignDecision],
) -> None:
    """Validate row identity, schema, citations, and budget reconciliation."""
    expected_ids = _input_ids(requests)
    errors: list[str] = []
    if len(rows) != len(requests) or len(decisions) != len(requests):
        errors.append("output rows and decisions must match the input request count")
    actual_ids = tuple(row.get("case_id", "") for row in rows)
    if len(set(actual_ids)) != len(actual_ids):
        errors.append("output contains duplicate case_id values")
    if actual_ids != expected_ids:
        errors.append("output case_ids and order must exactly match the input requests")

    request_by_id = {request["case_id"]: request for request in requests}
    decision_by_id = {decision.request.case_id: decision for decision in decisions}
    for row_index, row in enumerate(rows, start=1):
        if tuple(row.keys()) != OUTPUT_COLUMNS:
            errors.append(
                f"row {row_index} columns must exactly match the required order"
            )
            continue
        case_id = row.get("case_id", "")
        request = request_by_id.get(case_id)
        decision = decision_by_id.get(case_id)
        if request is None or decision is None:
            errors.append(f"row {row_index} has an invalid request ID")
            continue

        try:
            request_budget = _decimal(request["budget_usd"], "request budget")
            unallocated = _decimal(
                row["unallocated_budget_usd"],
                f"row {row_index} unallocated budget",
            )
        except (KeyError, ValueError) as exc:
            errors.append(f"row {row_index} has an invalid budget: {exc}")
            continue
        if unallocated < 0:
            errors.append(f"row {row_index} unallocated budget cannot be negative")
        if not isinstance(row.get("rationale"), str) or not row["rationale"].strip():
            errors.append(f"row {row_index} rationale must be a non-empty string")

        _, valid_source_ids = _reference_index(decision)
        try:
            parsed = _validate_json_objects(
                row,
                row_index,
                valid_source_ids,
                errors,
            )
        except OutputValidationError as exc:
            errors.extend(exc.errors)
            continue
        allocation_total = Decimal(0)
        serialized_placements: dict[Placement, Decimal] = {}
        allocations = parsed["allocations_json"]
        evidence_refs = parsed["evidence_refs_json"]
        for allocation in allocations:
            if not _is_number(allocation.get("allocation_usd")):
                continue
            placement = (
                allocation.get("ad_variant_id"),
                allocation.get("scope", {}).get("scope_id")
                if isinstance(allocation.get("scope"), dict)
                else None,
            )
            try:
                amount = _decimal(allocation["allocation_usd"], "allocation")
            except ValueError:
                continue
            allocation_total += amount
            if placement in serialized_placements:
                errors.append(f"row {row_index} contains a duplicate allocation")
            serialized_placements[placement] = amount
        if allocation_total > request_budget:
            errors.append(f"row {row_index} allocations exceed the request budget")
        if allocation_total + unallocated != request_budget:
            errors.append(f"row {row_index} budget does not reconcile to the request")

        expected_allocations = {
            (allocation.ad_id, allocation.scope_id): allocation.recommended_amount_usd
            for allocation in decision.budget.allocations
        }
        if serialized_placements != expected_allocations:
            errors.append(
                f"row {row_index} allocations do not match the validated decision"
            )
        if unallocated != decision.budget.unallocated_budget_usd:
            errors.append(
                f"row {row_index} unallocated budget differs from the validated decision"
            )
        expected_json = {
            "allocations_json": [
                {
                    "ad_variant_id": allocation.ad_id,
                    "scope": {"scope_id": allocation.scope_id},
                    "allocation_usd": _number(allocation.recommended_amount_usd),
                }
                for allocation in decision.budget.allocations
            ],
            "decision_metrics_json": _decision_metrics(decision),
            "creative_recommendations_json": _creative_recommendations(decision),
            "comparisons_json": _comparisons(decision),
            "evidence_refs_json": _statement_citations(
                decision,
                _reference_index(decision)[0],
            ),
        }
        for column, expected_value in expected_json.items():
            if parsed[column] != expected_value:
                errors.append(
                    f"row {row_index} {column} differs from the validated decision"
                )

        for reference in evidence_refs:
            if reference.get("source_id") not in valid_source_ids:
                errors.append(f"row {row_index} contains an invalid evidence reference")
        if not decision.validation.passed:
            errors.append(f"row {row_index} is based on an unvalidated decision")

    if errors:
        raise OutputValidationError(errors)


def build_output_rows(
    requests: Sequence[Mapping[str, str]],
    decisions: Sequence[CampaignDecision],
) -> tuple[dict[str, str], ...]:
    """Serialize validated per-request decisions into the official row format."""
    expected_ids = _input_ids(requests)
    decision_ids = tuple(decision.request.case_id for decision in decisions)
    if decision_ids != expected_ids:
        raise OutputValidationError(
            ("decisions must match the input request IDs and order exactly",)
        )
    rows = tuple(_build_output_row(decision) for decision in decisions)
    validate_output_rows(requests, rows, decisions)
    return rows


def validate_output_csv(
    output_path: str | Path,
    requests: Sequence[Mapping[str, str]],
    decisions: Sequence[CampaignDecision],
    repository_root: str | Path = _REPOSITORY_ROOT,
) -> None:
    """Validate the written CSV file, exact header, row count, and all records."""
    path = validate_output_location(output_path, repository_root)
    if not path.is_file():
        raise OutputValidationError((f"output file does not exist: {path}",))
    try:
        with path.open("r", encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if tuple(reader.fieldnames or ()) != OUTPUT_COLUMNS:
                raise OutputValidationError(
                    ("CSV header does not match the required names and order",)
                )
            rows = list(reader)
    except (csv.Error, OSError, UnicodeError) as exc:
        raise OutputValidationError((f"unable to read output CSV: {exc}",)) from exc
    if any(None in row for row in rows):
        raise OutputValidationError(("CSV contains rows with extra columns",))
    validate_output_rows(requests, rows, decisions)


def generate_output_csv(
    requests: Sequence[Mapping[str, str]],
    *,
    output_path: str | Path | None = None,
    dataset_dir: str | Path | None = None,
    allocation_quotes_by_case: Mapping[
        str, Mapping[Placement, AllocationQuote]
    ]
    | None = None,
    question_reviewed_cases: set[str] | None = None,
    repository_root: str | Path = _REPOSITORY_ROOT,
) -> tuple[CampaignDecision, ...]:
    """Run each request through the API and write the root submission CSV."""
    request_ids = _input_ids(requests)
    path = validate_output_location(
        output_path or (Path(repository_root) / "output.csv"),
        repository_root,
    )
    quotes_by_case = allocation_quotes_by_case or {}
    reviewed_cases = question_reviewed_cases or set()
    unknown_reviewed_ids = reviewed_cases - set(request_ids)
    unknown_quote_ids = set(quotes_by_case) - set(request_ids)
    if unknown_reviewed_ids or unknown_quote_ids:
        invalid_ids = sorted(unknown_reviewed_ids | unknown_quote_ids)
        raise OutputValidationError(
            ("configuration references unknown case IDs: " + ", ".join(invalid_ids),)
        )

    decisions = tuple(
        orchestrate_request(
            request,
            dataset_dir=dataset_dir,
            allocation_quotes=quotes_by_case.get(request["case_id"], {}),
            question_reviewed=request["case_id"] in reviewed_cases,
        )
        for request in requests
    )
    rows = build_output_rows(requests, decisions)

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=path.parent,
            prefix=".output.csv.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temp_path = Path(stream.name)
            writer = csv.DictWriter(
                stream,
                fieldnames=OUTPUT_COLUMNS,
                lineterminator="\n",
                extrasaction="raise",
            )
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temp_path, path)
        temp_path = None
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()

    validate_output_csv(path, requests, decisions, repository_root)
    return decisions
