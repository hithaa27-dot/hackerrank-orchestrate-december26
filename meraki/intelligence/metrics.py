"""Deterministic campaign metric analysis over retrieved evidence."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal, TypeAlias

from meraki.intelligence.retrieval import EvidenceBundle, EvidenceItem


MetricStatus: TypeAlias = Literal[
    "confirmed", "pending", "unavailable", "partial_window", "projected"
]
MetricValue: TypeAlias = int | float | None


@dataclass(frozen=True)
class MetricResult:
    """A metric value with its status, calculation inputs, and provenance."""

    name: str
    value: MetricValue
    unit: str
    status: MetricStatus
    evidence_refs: tuple[str, ...] = ()
    numerator: MetricValue = None
    denominator: MetricValue = None
    operator: str | None = None
    limit: float | None = None
    meets_limit: bool | None = None
    window_days: int | None = None
    reason: str | None = None


@dataclass(frozen=True)
class MetricIssue:
    """A missing or unusable input to a metric calculation."""

    code: str
    message: str
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class DeliveryMetricAnalysis:
    """Objective and protected-metric results for one delivery cohort."""

    delivery_id: str
    campaign_id: str
    ad_id: str
    scope_id: str
    reporting_period: str
    spend_usd: MetricValue
    spend_evidence_refs: tuple[str, ...]
    primary: MetricResult
    qualifying_outcomes: MetricResult
    secondary: MetricResult


@dataclass(frozen=True)
class ComparisonArmAnalysis:
    """Delivery-level metric results assigned to one observed test arm."""

    comparison_id: str
    arm_id: str
    assignment_method: str
    changed_element: str
    held_fixed: str
    deliveries: tuple[DeliveryMetricAnalysis, ...]


@dataclass(frozen=True)
class ComparisonAnalysis:
    """Observed A/B design with its arm-specific delivery metrics."""

    comparison_id: str
    arms: tuple[ComparisonArmAnalysis, ...]


@dataclass(frozen=True)
class CampaignMetricAnalysis:
    """Objective metrics for one request, with no allocation recommendation."""

    case_id: str
    campaign_id: str
    as_of: str
    objective: str
    deliveries: tuple[DeliveryMetricAnalysis, ...]
    comparisons: tuple[ComparisonAnalysis, ...]
    issues: tuple[MetricIssue, ...]


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def _number(value: Decimal) -> int | float:
    if value == value.to_integral_value():
        return int(value)
    return float(value)


def _quality_status(items: Sequence[EvidenceItem]) -> tuple[MetricStatus, str | None]:
    qualities = {item.quality for item in items}
    if "conflicting" in qualities:
        return "unavailable", "Conflicting latest evidence cannot support a metric."
    if "pending" in qualities:
        return "pending", "The report has not settled by the request cutoff."
    if qualities == {"settled"}:
        return "confirmed", None
    return "unavailable", "The evidence is not confirmed as settled."


def _report_value(
    name: str,
    unit: str,
    items: Sequence[EvidenceItem],
    issues: list[MetricIssue],
) -> tuple[MetricResult, Decimal | None]:
    refs = tuple(sorted(item.evidence_id for item in items))
    if not items:
        return (
            MetricResult(
                name=name,
                value=None,
                unit=unit,
                status="unavailable",
                reason="No matching report is available.",
            ),
            None,
        )

    status, reason = _quality_status(items)
    values = [_decimal(item.metric_value) for item in items]
    distinct_values = {value for value in values}
    if len(distinct_values) > 1:
        status = "unavailable"
        reason = "Matching latest reports disagree."
        issues.append(
            MetricIssue(
                code="metric_report_conflict",
                message=f"Conflicting reports for {name} were not combined.",
                evidence_refs=refs,
            )
        )
    if None in distinct_values or len(distinct_values) != 1:
        status = "unavailable"
        reason = reason or "The report value is missing or invalid."
        value = None
    else:
        value = next(iter(distinct_values))
        if value is not None and value < 0:
            status = "unavailable"
            reason = "The report value is negative."
            value = None

    if status == "unavailable" and not any(
        issue.evidence_refs == refs and issue.code == "metric_report_conflict"
        for issue in issues
    ):
        conflicting = "conflicting" in {item.quality for item in items} or len(distinct_values) > 1
        invalid_value = value is not None and value < 0
        issues.append(
            MetricIssue(
                code=(
                    "metric_report_conflict"
                    if conflicting
                    else (
                        "metric_value_invalid"
                        if invalid_value
                        else "metric_evidence_unconfirmed"
                    )
                ),
                message=reason or f"{name} evidence is unavailable.",
                evidence_refs=refs,
            )
        )

    result_value = (
        _number(value)
        if status == "confirmed" and value is not None
        else None
    )
    return (
        MetricResult(
            name=name,
            value=result_value,
            unit=unit,
            status=status,
            evidence_refs=refs,
            reason=reason,
        ),
        value if status == "confirmed" else None,
    )


def _spend_value(
    delivery_id: str,
    items: Sequence[EvidenceItem],
    issues: list[MetricIssue],
) -> tuple[MetricValue, tuple[str, ...], Decimal | None]:
    spend_items = [
        item for item in items
        if item.source == "dataset/delivery_report.sqlite"
        and item.metric_name == "spend_usd"
    ]
    refs = tuple(sorted(item.evidence_id for item in spend_items))
    if not spend_items:
        context_refs = tuple(sorted(item.evidence_id for item in items))
        issues.append(
            MetricIssue(
                code="delivery_spend_missing",
                message=f"No spend value is available for delivery {delivery_id}.",
                evidence_refs=context_refs,
            )
        )
        return None, refs, None

    values = {_decimal(item.metric_value) for item in spend_items}
    if len(values) != 1 or None in values:
        issues.append(
            MetricIssue(
                code="delivery_spend_conflict",
                message=f"Spend evidence is missing or inconsistent for {delivery_id}.",
                evidence_refs=refs,
            )
        )
        return None, refs, None

    value = next(iter(values))
    if value is None or value < 0 or any(item.quality != "observed" for item in spend_items):
        issues.append(
            MetricIssue(
                code="delivery_spend_unavailable",
                message=f"Spend evidence is not usable for {delivery_id}.",
                evidence_refs=refs,
            )
        )
        return None, refs, None
    return _number(value), refs, value


def _qualifying_outcomes(
    request: Mapping[str, str],
    delivery_id: str,
    delivery_items: Sequence[EvidenceItem],
    issues: list[MetricIssue],
) -> tuple[MetricResult, Decimal | None]:
    matching = [
        item for item in delivery_items
        if item.source == "dataset/outcome_reports.sqlite"
        and item.metric_name == request["success_event"]
        and item.details.get("stage") == "outcome"
    ]
    result, value = _report_value(
        request["success_event"],
        "outcomes",
        matching,
        issues,
    )
    if not matching:
        issues.append(
            MetricIssue(
                code="qualifying_outcome_missing",
                message=(
                    f"No outcome-stage report for {request['success_event']} "
                    f"is available for delivery {delivery_id}."
                ),
                evidence_refs=tuple(
                    sorted(
                        item.evidence_id
                        for item in delivery_items
                        if item.source == "dataset/delivery_report.sqlite"
                    )
                ),
            )
        )
    return result, value


def _secondary_metric(
    request: Mapping[str, str],
    delivery_id: str,
    delivery_items: Sequence[EvidenceItem],
    issues: list[MetricIssue],
) -> MetricResult:
    matching = [
        item for item in delivery_items
        if item.source == "dataset/secondary_reports.sqlite"
        and item.metric_name == request["secondary_metric"]
    ]
    refs = tuple(sorted(item.evidence_id for item in matching))
    if not matching:
        issues.append(
            MetricIssue(
                code="secondary_metric_missing",
                message=(
                    f"No report for {request['secondary_metric']} "
                    f"is available for delivery {delivery_id}."
                ),
                evidence_refs=tuple(
                    sorted(
                        item.evidence_id
                        for item in delivery_items
                        if item.source == "dataset/delivery_report.sqlite"
                    )
                ),
            )
        )
        return MetricResult(
            name=request["secondary_metric"],
            value=None,
            unit="percent",
            status="unavailable",
            reason="No matching secondary report is available.",
        )

    status, reason = _quality_status(matching)
    numerators = {_decimal(item.metric_value) for item in matching}
    denominators = {
        _decimal(item.details.get("denominator")) for item in matching
    }
    windows = {item.details.get("window_days") for item in matching}
    if len(numerators) != 1 or len(denominators) != 1 or len(windows) != 1:
        status = "unavailable"
        reason = "Matching secondary reports disagree on their values or window."
        issues.append(
            MetricIssue(
                code="secondary_report_conflict",
                message="Conflicting secondary report values were not combined.",
                evidence_refs=refs,
            )
        )

    numerator = next(iter(numerators)) if len(numerators) == 1 else None
    denominator = next(iter(denominators)) if len(denominators) == 1 else None
    window_value = next(iter(windows)) if len(windows) == 1 else None
    window_days = (
        window_value
        if isinstance(window_value, int) and not isinstance(window_value, bool)
        else None
    )

    value: float | None = None
    meets_limit: bool | None = None
    operator = request.get("secondary_operator")
    limit_decimal = _decimal(request.get("secondary_limit_pct"))
    limit = float(limit_decimal) if limit_decimal is not None else None
    if status == "confirmed":
        if numerator is None or denominator is None:
            status = "unavailable"
            reason = "The numerator or denominator is missing or invalid."
            issues.append(
                MetricIssue(
                    code="secondary_ratio_invalid",
                    message=reason,
                    evidence_refs=refs,
                )
            )
        elif numerator < 0 or denominator <= 0 or numerator > denominator:
            status = "unavailable"
            reason = "The secondary ratio has an invalid numerator or denominator."
            issues.append(
                MetricIssue(
                    code="secondary_ratio_invalid",
                    message=reason,
                    evidence_refs=refs,
                )
            )
        else:
            value_decimal = numerator * Decimal(100) / denominator
            value = float(value_decimal)
            if operator in {"<=", ">="} and limit_decimal is not None:
                meets_limit = (
                    value_decimal <= limit_decimal
                    if operator == "<="
                    else value_decimal >= limit_decimal
                )
            else:
                issues.append(
                    MetricIssue(
                        code="secondary_limit_invalid",
                        message="A valid secondary operator and percentage limit are required.",
                        evidence_refs=refs,
                    )
                )
    elif status == "unavailable":
        reason = reason or "The secondary metric is not confirmed."
        if not any(
            issue.evidence_refs == refs
            and issue.code in {
                "secondary_report_conflict",
                "secondary_evidence_unconfirmed",
            }
            for issue in issues
        ):
            issues.append(
                MetricIssue(
                    code=(
                        "secondary_report_conflict"
                        if "conflicting" in {item.quality for item in matching}
                        else "secondary_evidence_unconfirmed"
                    ),
                    message=reason,
                    evidence_refs=refs,
                )
            )

    return MetricResult(
        name=request["secondary_metric"],
        value=value,
        unit="percent",
        status=status,
        evidence_refs=refs,
        numerator=_number(numerator) if numerator is not None else None,
        denominator=_number(denominator) if denominator is not None else None,
        operator=operator,
        limit=limit,
        meets_limit=meets_limit,
        window_days=window_days,
        reason=reason,
    )


def _primary_metric(
    request: Mapping[str, str],
    outcomes: MetricResult,
    outcome_count: Decimal | None,
    spend: MetricValue,
    spend_decimal: Decimal | None,
    spend_refs: tuple[str, ...],
    issues: list[MetricIssue],
) -> MetricResult:
    objective = request["objective"]
    if objective == "max_confirmed_outcomes":
        return outcomes

    refs = tuple(sorted(set(outcomes.evidence_refs + spend_refs)))
    if objective == "cost_per_outcome":
        if outcomes.status != "confirmed":
            return MetricResult(
                name="cost_per_outcome",
                value=None,
                unit="USD",
                status=outcomes.status,
                evidence_refs=refs,
                reason=outcomes.reason,
            )
        if spend_decimal is None:
            return MetricResult(
                name="cost_per_outcome",
                value=None,
                unit="USD",
                status="unavailable",
                evidence_refs=refs,
                reason="Confirmed spend is unavailable.",
            )
        if outcome_count == 0:
            issues.append(
                MetricIssue(
                    code="cost_per_outcome_undefined",
                    message="Cost per outcome is undefined for zero outcomes.",
                    evidence_refs=refs,
                )
            )
            return MetricResult(
                name="cost_per_outcome",
                value=None,
                unit="USD",
                status="unavailable",
                evidence_refs=refs,
                numerator=spend,
                denominator=0,
                reason="Cost per outcome is undefined for zero outcomes.",
            )
        if outcome_count is None or outcome_count <= 0:
            return MetricResult(
                name="cost_per_outcome",
                value=None,
                unit="USD",
                status="unavailable",
                evidence_refs=refs,
                reason="A positive confirmed outcome count is required.",
            )
        cost = spend_decimal / outcome_count
        return MetricResult(
            name="cost_per_outcome",
            value=float(cost),
            unit="USD",
            status="confirmed",
            evidence_refs=refs,
            numerator=spend,
            denominator=_number(outcome_count),
        )

    if outcomes.status != "confirmed":
        return MetricResult(
            name="net_value",
            value=None,
            unit="USD",
            status=outcomes.status,
            evidence_refs=refs,
            reason=outcomes.reason,
        )
    if outcome_count is None or spend_decimal is None:
        return MetricResult(
            name="net_value",
            value=None,
            unit="USD",
            status="unavailable",
            evidence_refs=refs,
            reason="Confirmed outcomes and spend are required.",
        )

    outcome_value = _decimal(request.get("outcome_value_usd"))
    incentive_cost = _decimal(request.get("incentive_cost_usd"))
    if outcome_value is None or incentive_cost is None:
        issues.append(
            MetricIssue(
                code="net_value_terms_unavailable",
                message=(
                    "Net value requires explicit outcome_value_usd and "
                    "incentive_cost_usd request fields."
                ),
            )
        )
        return MetricResult(
            name="net_value",
            value=None,
            unit="USD",
            status="unavailable",
            evidence_refs=refs,
            reason="Explicit per-outcome value and incentive terms are required.",
        )
    if incentive_cost < 0:
        return MetricResult(
            name="net_value",
            value=None,
            unit="USD",
            status="unavailable",
            evidence_refs=refs,
            reason="Incentive cost cannot be negative.",
        )

    net_value = outcome_count * (outcome_value - incentive_cost) - spend_decimal
    return MetricResult(
        name="net_value",
        value=float(net_value),
        unit="USD",
        status="confirmed",
        evidence_refs=refs,
    )


def _delivery_analysis(
    request: Mapping[str, str],
    delivery_id: str,
    delivery_items: Sequence[EvidenceItem],
    issues: list[MetricIssue],
) -> DeliveryMetricAnalysis:
    delivery_facts = [
        item for item in delivery_items
        if item.source == "dataset/delivery_report.sqlite"
    ]
    spend, spend_refs, spend_decimal = _spend_value(
        delivery_id, delivery_facts, issues
    )
    outcomes, outcome_count = _qualifying_outcomes(
        request, delivery_id, delivery_items, issues
    )
    secondary = _secondary_metric(
        request, delivery_id, delivery_items, issues
    )
    primary = _primary_metric(
        request,
        outcomes,
        outcome_count,
        spend,
        spend_decimal,
        spend_refs,
        issues,
    )

    representative = next(
        (
            item for item in delivery_facts
            if item.metric_name == "spend_usd"
        ),
        delivery_facts[0],
    )
    return DeliveryMetricAnalysis(
        delivery_id=delivery_id,
        campaign_id=representative.campaign_id or "",
        ad_id=representative.ad_id or "",
        scope_id=representative.scope_id or "",
        reporting_period=representative.reporting_period or "",
        spend_usd=spend,
        spend_evidence_refs=spend_refs,
        primary=primary,
        qualifying_outcomes=outcomes,
        secondary=secondary,
    )


def _comparisons(
    items: Sequence[EvidenceItem],
    delivery_results: Mapping[str, DeliveryMetricAnalysis],
    issues: list[MetricIssue],
) -> tuple[ComparisonAnalysis, ...]:
    grouped: dict[tuple[str, str], list[EvidenceItem]] = defaultdict(list)
    for item in items:
        if item.metric_name != "ab_test_design" or item.delivery_id is None:
            continue
        comparison_id = item.details.get("comparison_id")
        arm_id = item.details.get("arm_id")
        if isinstance(comparison_id, str) and isinstance(arm_id, str):
            grouped[(comparison_id, arm_id)].append(item)

    comparisons: dict[str, list[ComparisonArmAnalysis]] = defaultdict(list)
    for (comparison_id, arm_id), arm_items in sorted(grouped.items()):
        design_values = {
            (
                item.details.get("assignment_method"),
                item.details.get("changed_element", item.metric_value),
                item.details.get("held_fixed"),
            )
            for item in arm_items
        }
        refs = tuple(sorted(item.evidence_id for item in arm_items))
        if len(design_values) != 1:
            issues.append(
                MetricIssue(
                    code="comparison_design_conflict",
                    message=f"A/B design records disagree for {comparison_id}/{arm_id}.",
                    evidence_refs=refs,
                )
            )
            continue
        assignment_method, changed_element, held_fixed = next(iter(design_values))
        if not all(
            isinstance(value, str)
            for value in (assignment_method, changed_element, held_fixed)
        ):
            continue
        delivery_ids = sorted({item.delivery_id for item in arm_items if item.delivery_id})
        deliveries = tuple(
            delivery_results[delivery_id]
            for delivery_id in delivery_ids
            if delivery_id in delivery_results
        )
        comparisons[comparison_id].append(
            ComparisonArmAnalysis(
                comparison_id=comparison_id,
                arm_id=arm_id,
                assignment_method=assignment_method,
                changed_element=changed_element,
                held_fixed=held_fixed,
                deliveries=deliveries,
            )
        )

    return tuple(
        ComparisonAnalysis(
            comparison_id=comparison_id,
            arms=tuple(sorted(arms, key=lambda arm: arm.arm_id)),
        )
        for comparison_id, arms in sorted(comparisons.items())
    )


def analyze_campaign_metrics(
    request: Mapping[str, str],
    evidence_bundle: EvidenceBundle,
) -> CampaignMetricAnalysis:
    """Calculate auditable request metrics without allocating budget or deciding."""
    required = (
        "case_id",
        "campaign_id",
        "as_of",
        "objective",
        "success_event",
        "secondary_metric",
    )
    missing = [field for field in required if not request.get(field)]
    if missing:
        raise ValueError(f"Request is missing required fields: {', '.join(missing)}")
    try:
        date.fromisoformat(request["as_of"])
    except ValueError as exc:
        raise ValueError(f"Request as_of must be an ISO date: {request['as_of']}") from exc

    identity = (
        ("case_id", request["case_id"], evidence_bundle.case_id),
        ("campaign_id", request["campaign_id"], evidence_bundle.campaign_id),
        ("as_of", request["as_of"], evidence_bundle.as_of),
    )
    mismatches = [
        field for field, request_value, bundle_value in identity
        if request_value != bundle_value
    ]
    if mismatches:
        raise ValueError(
            f"Request and evidence bundle do not match: {', '.join(mismatches)}"
        )
    if request["objective"] not in {
        "cost_per_outcome",
        "max_confirmed_outcomes",
        "net_value",
    }:
        raise ValueError(f"Unsupported objective: {request['objective']}")

    issues: list[MetricIssue] = []
    available_items: list[EvidenceItem] = []
    future_items: list[EvidenceItem] = []
    for item in evidence_bundle.evidence:
        if item.reporting_date and item.reporting_date > evidence_bundle.as_of:
            future_items.append(item)
        else:
            available_items.append(item)
    if future_items:
        issues.append(
            MetricIssue(
                code="future_evidence_excluded",
                message="Evidence reported after as_of was excluded from metric analysis.",
                evidence_refs=tuple(sorted(item.evidence_id for item in future_items)),
            )
        )

    linked_sources = {
        "dataset/delivery_report.sqlite",
        "dataset/outcome_reports.sqlite",
        "dataset/secondary_reports.sqlite",
        "dataset/ab_tests.sqlite",
        "dataset/video_segment_metrics.sqlite",
    }
    unlinked_items = [
        item for item in available_items
        if item.source in linked_sources and item.delivery_id is None
    ]
    if unlinked_items:
        issues.append(
            MetricIssue(
                code="delivery_id_missing",
                message="Delivery-linked evidence is missing its delivery_id.",
                evidence_refs=tuple(sorted(item.evidence_id for item in unlinked_items)),
            )
        )

    items_by_delivery: dict[str, list[EvidenceItem]] = defaultdict(list)
    for item in available_items:
        if item.delivery_id is not None:
            items_by_delivery[item.delivery_id].append(item)

    target_delivery_items: dict[str, list[EvidenceItem]] = defaultdict(list)
    for item in available_items:
        if (
            item.source == "dataset/delivery_report.sqlite"
            and item.delivery_id is not None
            and item.campaign_id == evidence_bundle.campaign_id
            and item.eligibility_status == "eligible"
            and item.details.get("ad_source") == "campaign"
        ):
            target_delivery_items[item.delivery_id].append(item)

    if not target_delivery_items:
        issues.append(
            MetricIssue(
                code="eligible_campaign_delivery_missing",
                message="No eligible client-campaign delivery evidence is available.",
            )
        )

    delivery_results = {
        delivery_id: _delivery_analysis(
            request,
            delivery_id,
            items_by_delivery[delivery_id],
            issues,
        )
        for delivery_id in sorted(target_delivery_items)
    }
    comparisons = _comparisons(
        available_items,
        delivery_results,
        issues,
    )

    return CampaignMetricAnalysis(
        case_id=evidence_bundle.case_id,
        campaign_id=evidence_bundle.campaign_id,
        as_of=evidence_bundle.as_of,
        objective=request["objective"],
        deliveries=tuple(delivery_results.values()),
        comparisons=comparisons,
        issues=tuple(
            sorted(
                issues,
                key=lambda issue: (
                    issue.code,
                    issue.message,
                    issue.evidence_refs,
                ),
            )
        ),
    )
