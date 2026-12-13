"""Deterministic orchestration for one marketing request."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from meraki.decision import (
    AllocationQuote,
    BudgetOptimizationResult,
    Placement,
    optimize_budget,
)
from meraki.intelligence import (
    CampaignMetricAnalysis,
    CreativeIntelligenceAnalysis,
    EvidenceBundle,
    analyze_campaign_metrics,
    analyze_creative_intelligence,
    retrieve_evidence,
)


DecisionCategory = Literal[
    "confirmed_fact",
    "inference",
    "recommendation",
    "missing_evidence",
    "contradictory_evidence",
    "ruled_out_option",
    "uncertainty",
]
FindingSeverity = Literal["error", "warning"]
_SUPPORTED_OBJECTIVES = {
    "cost_per_outcome",
    "max_confirmed_outcomes",
    "net_value",
}
_DELIVERY_SOURCES = {
    "dataset/delivery_report.sqlite",
    "dataset/outcome_reports.sqlite",
    "dataset/secondary_reports.sqlite",
    "dataset/ab_tests.sqlite",
    "dataset/video_segment_metrics.sqlite",
}


@dataclass(frozen=True)
class RequestUnderstanding:
    """Structured request fields and the status of free-text review."""

    case_id: str
    campaign_id: str
    as_of: str
    objective: str
    budget_usd: Decimal
    success_event: str
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: Decimal
    question_constraints_reviewed: bool
    structured_constraints: tuple[str, ...]


@dataclass(frozen=True)
class DecisionStatement:
    """A categorized decision claim with its evidence provenance."""

    category: DecisionCategory
    text: str
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class DecisionFinding:
    """A final validation or evidence-review finding."""

    code: str
    message: str
    severity: FindingSeverity
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvidenceReview:
    """Cutoff and eligibility checks over the retrieved request bundle."""

    checked_evidence_count: int
    eligible_scope_ids: tuple[str, ...]
    findings: tuple[DecisionFinding, ...]


@dataclass(frozen=True)
class DecisionValidation:
    """Validation result for the final structured decision."""

    passed: bool
    findings: tuple[DecisionFinding, ...]


@dataclass(frozen=True)
class CampaignDecision:
    """Complete, validated result for one request."""

    request: RequestUnderstanding
    evidence_bundle: EvidenceBundle
    evidence_review: EvidenceReview
    metrics: CampaignMetricAnalysis
    budget: BudgetOptimizationResult
    creative: CreativeIntelligenceAnalysis
    statements: tuple[DecisionStatement, ...]
    validation: DecisionValidation
    reasoning_mode: Literal["deterministic"]


class DecisionValidationError(ValueError):
    """Raised when a composed decision violates an enforced invariant."""

    def __init__(self, findings: tuple[DecisionFinding, ...]) -> None:
        self.findings = findings
        summary = "; ".join(finding.message for finding in findings)
        super().__init__(f"Final decision validation failed: {summary}")


def _decimal(value: object, field: str, *, non_negative: bool = True) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        parsed = Decimal(str(value).replace(",", "").replace("$", "").strip())
    except (InvalidOperation, AttributeError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not parsed.is_finite() or (non_negative and parsed < 0):
        raise ValueError(
            f"{field} must be a finite {'non-negative ' if non_negative else ''}number"
        )
    return parsed


def _understand_request(
    request: Mapping[str, str],
    question_reviewed: bool,
) -> RequestUnderstanding:
    required = (
        "case_id",
        "campaign_id",
        "as_of",
        "objective",
        "budget_usd",
        "success_event",
        "secondary_metric",
        "secondary_operator",
        "secondary_limit_pct",
    )
    missing = [field for field in required if not request.get(field)]
    if missing:
        raise ValueError(f"Request is missing required fields: {', '.join(missing)}")
    if not isinstance(question_reviewed, bool):
        raise ValueError("question_reviewed must be a bool")
    if request["objective"] not in _SUPPORTED_OBJECTIVES:
        raise ValueError(f"Unsupported objective: {request['objective']}")
    if request["secondary_operator"] not in {"<=", ">="}:
        raise ValueError(
            f"Unsupported secondary operator: {request['secondary_operator']}"
        )
    try:
        date.fromisoformat(request["as_of"])
    except ValueError as exc:
        raise ValueError(f"Request as_of must be an ISO date: {request['as_of']}") from exc

    budget = _decimal(request["budget_usd"], "request budget")
    secondary_limit = _decimal(
        request["secondary_limit_pct"],
        "secondary metric limit",
    )
    case_id = request["case_id"]
    campaign_id = request["campaign_id"]
    objective = request["objective"]
    success_event = request["success_event"]
    secondary_metric = request["secondary_metric"]
    secondary_operator = request["secondary_operator"]
    constraints = (
        f"Budget is USD {budget}.",
        f"Optimize {objective} for exact event {success_event}.",
        (
            f"Protect {secondary_metric} {secondary_operator} "
            f"{secondary_limit}%."
        ),
        f"Use evidence available by {request['as_of']}.",
    )
    return RequestUnderstanding(
        case_id=case_id,
        campaign_id=campaign_id,
        as_of=request["as_of"],
        objective=objective,
        budget_usd=budget,
        success_event=success_event,
        secondary_metric=secondary_metric,
        secondary_operator=secondary_operator,
        secondary_limit_pct=secondary_limit,
        question_constraints_reviewed=question_reviewed,
        structured_constraints=constraints,
    )


def review_evidence(
    request: RequestUnderstanding,
    evidence_bundle: EvidenceBundle,
) -> EvidenceReview:
    """Check that request-scoped evidence respects cutoff and eligibility."""
    findings: list[DecisionFinding] = []
    scope_items = {
        item.scope_id: item
        for item in evidence_bundle.evidence
        if item.source == "dataset/case_scopes.sqlite"
        and item.metric_name == "scope_eligibility"
        and item.scope_id is not None
    }
    eligible_scope_ids = tuple(
        sorted(
            scope_id
            for scope_id, item in scope_items.items()
            if item.eligibility_status == "eligible"
            and item.metric_value == "eligible"
        )
    )
    eligible = set(eligible_scope_ids)
    for item in evidence_bundle.evidence:
        if item.reporting_date:
            try:
                date.fromisoformat(item.reporting_date)
            except ValueError:
                findings.append(
                    DecisionFinding(
                        code="invalid_evidence_date",
                        message=f"{item.evidence_id} has an invalid report date.",
                        severity="error",
                        evidence_refs=(item.evidence_id,),
                    )
                )
                continue
            if item.reporting_date > request.as_of:
                findings.append(
                    DecisionFinding(
                        code="future_evidence_in_bundle",
                        message=f"{item.evidence_id} is reported after as_of.",
                        severity="error",
                        evidence_refs=(item.evidence_id,),
                    )
                )
        if (
            item.source in _DELIVERY_SOURCES
            and item.quality != "peer_benchmark_only"
            and item.campaign_id == request.campaign_id
        ):
            if item.eligibility_status != "eligible":
                findings.append(
                    DecisionFinding(
                        code="noneligible_performance_evidence",
                        message=(
                            f"Client performance evidence {item.evidence_id} is not "
                            "marked eligible."
                        ),
                        severity="error",
                        evidence_refs=(item.evidence_id,),
                    )
                )
            if item.scope_id is None or item.scope_id not in eligible:
                findings.append(
                    DecisionFinding(
                        code="performance_scope_not_eligible",
                        message=(
                            f"Client performance evidence {item.evidence_id} does not "
                            "map to an eligible request scope."
                        ),
                        severity="error",
                        evidence_refs=(item.evidence_id,),
                    )
                )
        if (
            item.source == "dataset/ad_limits.sqlite"
            and item.reporting_period
            and item.reporting_period > request.as_of
        ):
            findings.append(
                DecisionFinding(
                    code="future_effective_ad_limit",
                    message=f"{item.evidence_id} is effective after as_of.",
                    severity="error",
                    evidence_refs=(item.evidence_id,),
                )
            )
    return EvidenceReview(
        checked_evidence_count=len(evidence_bundle.evidence),
        eligible_scope_ids=eligible_scope_ids,
        findings=tuple(
            sorted(findings, key=lambda finding: (finding.code, finding.evidence_refs))
        ),
    )


def validate_decision(
    request: RequestUnderstanding,
    evidence_bundle: EvidenceBundle,
    metrics: CampaignMetricAnalysis,
    budget: BudgetOptimizationResult,
    creative: CreativeIntelligenceAnalysis,
    allocation_quotes: Mapping[Placement, AllocationQuote],
    statements: tuple[DecisionStatement, ...],
) -> DecisionValidation:
    """Validate budget, eligibility, caps, evidence and API identity invariants."""
    findings: list[DecisionFinding] = []

    identities_match = (
        evidence_bundle.case_id == request.case_id
        and evidence_bundle.campaign_id == request.campaign_id
        and evidence_bundle.as_of == request.as_of
        and metrics.case_id == request.case_id
        and metrics.campaign_id == request.campaign_id
        and metrics.as_of == request.as_of
        and metrics.objective == request.objective
        and budget.case_id == request.case_id
        and budget.campaign_id == request.campaign_id
        and budget.objective == request.objective
        and budget.request_budget_usd == request.budget_usd
        and budget.question_reviewed == request.question_constraints_reviewed
        and creative.case_id == request.case_id
        and creative.campaign_id == request.campaign_id
        and creative.as_of == request.as_of
        and creative.objective == request.objective
    )
    if not identities_match:
        findings.append(
            DecisionFinding(
                code="decision_identity_mismatch",
                message="Request, evidence, metrics, and budget results do not match.",
                severity="error",
            )
        )

    amounts = [
        allocation.recommended_amount_usd for allocation in budget.allocations
    ]
    allocated = sum(amounts, Decimal(0))
    if (
        allocated != budget.allocated_budget_usd
        or allocated + budget.unallocated_budget_usd != request.budget_usd
        or allocated > request.budget_usd
        or budget.unallocated_budget_usd < 0
        or budget.permitted_spend_usd > request.budget_usd
        or budget.request_budget_usd != request.budget_usd
    ):
        findings.append(
            DecisionFinding(
                code="budget_reconciliation_failed",
                message="Allocations and unallocated funds do not reconcile to the request budget.",
                severity="error",
            )
        )
    maximum_spend = min(
        request.budget_usd,
        budget.campaign_budget_limit_usd
        if budget.campaign_budget_limit_usd is not None
        else Decimal(0),
    )
    if allocated > maximum_spend:
        findings.append(
            DecisionFinding(
                code="campaign_or_request_budget_exceeded",
                message="Allocations exceed the request or campaign budget limit.",
                severity="error",
            )
        )
    if (
        budget.campaign_budget_limit_usd is not None
        and budget.permitted_spend_usd > budget.campaign_budget_limit_usd
    ):
        findings.append(
            DecisionFinding(
                code="permitted_spend_exceeds_campaign_limit",
                message="Permitted spend exceeds the campaign budget limit.",
                severity="error",
            )
        )
    if budget.allocations and not request.question_constraints_reviewed:
        findings.append(
            DecisionFinding(
                code="unreviewed_question_allocated",
                message="Allocations were produced without request-question review.",
                severity="error",
            )
        )

    scopes = {
        item.scope_id: item
        for item in evidence_bundle.evidence
        if item.source == "dataset/case_scopes.sqlite"
        and item.metric_name == "scope_eligibility"
        and item.scope_id is not None
    }
    campaign_ads = {
        item.ad_id
        for item in evidence_bundle.evidence
        if item.source == "dataset/ads.sqlite"
        and item.campaign_id == request.campaign_id
        and item.metric_name == "ad_creative"
        and item.details.get("ad_source") == "campaign"
        and item.ad_id is not None
    }
    scope_usage: dict[str, Decimal] = defaultdict(Decimal)
    ad_scope_usage: dict[Placement, Decimal] = defaultdict(Decimal)
    seen_placements: set[Placement] = set()
    for allocation in budget.allocations:
        placement = (allocation.ad_id, allocation.scope_id)
        if placement in seen_placements:
            findings.append(
                DecisionFinding(
                    code="duplicate_allocation",
                    message=f"More than one allocation targets {allocation.ad_id}/{allocation.scope_id}.",
                    severity="error",
                )
            )
        seen_placements.add(placement)
        if allocation.recommended_amount_usd <= 0:
            findings.append(
                DecisionFinding(
                    code="nonpositive_allocation",
                    message=f"Allocation for {allocation.ad_id}/{allocation.scope_id} is not positive.",
                    severity="error",
                )
            )
        scope = scopes.get(allocation.scope_id)
        if (
            scope is None
            or scope.eligibility_status != "eligible"
            or scope.metric_value != "eligible"
        ):
            findings.append(
                DecisionFinding(
                    code="allocation_scope_ineligible",
                    message=f"Allocation targets noneligible scope {allocation.scope_id}.",
                    severity="error",
                )
            )
            continue
        if allocation.ad_id not in campaign_ads:
            findings.append(
                DecisionFinding(
                    code="allocation_ad_not_in_campaign",
                    message=f"Allocation targets non-client campaign ad {allocation.ad_id}.",
                    severity="error",
                )
            )
        try:
            scope_cap = _decimal(scope.details.get("max_spend_usd"), "scope cap")
        except ValueError:
            scope_cap = Decimal(-1)
        if scope_cap < 0:
            findings.append(
                DecisionFinding(
                    code="allocation_scope_cap_unavailable",
                    message=f"Allocation scope {allocation.scope_id} has no valid spend cap.",
                    severity="error",
                    evidence_refs=(scope.evidence_id,),
                )
            )
        else:
            scope_usage[allocation.scope_id] += allocation.recommended_amount_usd
            ad_scope_usage[placement] += allocation.recommended_amount_usd
            if scope_usage[allocation.scope_id] > scope_cap:
                findings.append(
                    DecisionFinding(
                        code="allocation_scope_cap_exceeded",
                        message=f"Allocations exceed scope cap for {allocation.scope_id}.",
                        severity="error",
                        evidence_refs=(scope.evidence_id,),
                    )
                )

        quote = allocation_quotes.get((allocation.ad_id, allocation.scope_id))
        quote_matches = False
        if (
            isinstance(quote, AllocationQuote)
            and quote.source_reference == allocation.quote_reference
        ):
            try:
                quote_matches = (
                    _decimal(quote.amount_usd, "allocation quote")
                    == allocation.recommended_amount_usd
                )
            except ValueError:
                pass
        if not quote_matches:
            findings.append(
                DecisionFinding(
                    code="allocation_quote_mismatch",
                    message=(
                        f"Allocation for {allocation.ad_id}/{allocation.scope_id} "
                        "does not match its explicit quote."
                    ),
                    severity="error",
                )
            )
        cap_items = [
            item
            for item in evidence_bundle.evidence
            if item.source == "dataset/ad_limits.sqlite"
            and item.metric_name == "max_spend_usd"
            and item.ad_id == allocation.ad_id
            and item.scope_id == allocation.scope_id
            and item.quality == "observed"
        ]
        cap_values: set[Decimal] = set()
        for item in cap_items:
            try:
                value = _decimal(item.metric_value, "ad cap")
            except ValueError:
                continue
            if value >= 0:
                cap_values.add(value)
        if not cap_values or len(cap_values) != 1:
            findings.append(
                DecisionFinding(
                    code="allocation_ad_cap_unavailable",
                    message=f"Allocation has no unique verified ad cap for {allocation.ad_id}.",
                    severity="error",
                    evidence_refs=tuple(sorted(item.evidence_id for item in cap_items)),
                )
            )
        elif ad_scope_usage[placement] > next(iter(cap_values)):
            findings.append(
                DecisionFinding(
                    code="allocation_ad_cap_exceeded",
                    message=f"Allocation exceeds the ad cap for {allocation.ad_id}.",
                    severity="error",
                    evidence_refs=tuple(sorted(item.evidence_id for item in cap_items)),
                )
            )

        delivery_metrics = [
            delivery
            for delivery in metrics.deliveries
            if delivery.ad_id == allocation.ad_id
            and delivery.scope_id == allocation.scope_id
            and delivery.campaign_id == request.campaign_id
        ]
        if not delivery_metrics or any(
            delivery.primary.status != "confirmed"
            or delivery.secondary.status != "confirmed"
            or delivery.secondary.meets_limit is not True
            for delivery in delivery_metrics
        ):
            findings.append(
                DecisionFinding(
                    code="allocation_performance_gate_failed",
                    message=(
                        f"Allocation for {allocation.ad_id}/{allocation.scope_id} "
                        "lacks confirmed primary and passing secondary evidence."
                    ),
                    severity="error",
                    evidence_refs=tuple(
                        sorted(
                            reference
                            for delivery in delivery_metrics
                            for reference in (
                                *delivery.primary.evidence_refs,
                                *delivery.secondary.evidence_refs,
                            )
                        )
                    ),
                )
            )

    known_evidence_ids = {
        reference
        for item in evidence_bundle.evidence
        for reference in (item.evidence_id, item.source_reference)
    }
    known_evidence_ids.update(
        reference
        for issue in evidence_bundle.issues
        for reference in issue.source_references
    )
    known_evidence_ids.update(
        reference
        for issue in metrics.issues
        for reference in issue.evidence_refs
    )
    for statement in statements:
        for reference in statement.evidence_refs:
            if (
                reference not in known_evidence_ids
                and reference
                != f"dataset/marketing_requests.csv::case_id={request.case_id}"
            ):
                findings.append(
                    DecisionFinding(
                        code="decision_citation_missing",
                        message=f"Decision statement cites unknown evidence {reference}.",
                        severity="error",
                    )
                )

    return DecisionValidation(
        passed=not any(finding.severity == "error" for finding in findings),
        findings=tuple(
            sorted(findings, key=lambda finding: (finding.code, finding.message))
        ),
    )


def _reasoning_statements(
    request: RequestUnderstanding,
    evidence_bundle: EvidenceBundle,
    metrics: CampaignMetricAnalysis,
    budget: BudgetOptimizationResult,
    creative: CreativeIntelligenceAnalysis,
    review: EvidenceReview,
) -> tuple[DecisionStatement, ...]:
    statements: list[DecisionStatement] = []
    request_ref = (
        f"dataset/marketing_requests.csv::case_id={request.case_id}",
    )
    for text in request.structured_constraints:
        statements.append(
            DecisionStatement(
                category="confirmed_fact",
                text=text,
                evidence_refs=request_ref,
            )
        )
    if request.question_constraints_reviewed:
        statements.append(
            DecisionStatement(
                category="confirmed_fact",
                text="The caller attested that free-text request constraints were reviewed.",
                evidence_refs=request_ref,
            )
        )
    else:
        statements.append(
            DecisionStatement(
                category="missing_evidence",
                text=(
                    "Free-text request constraints have not been attested as reviewed; "
                    "the budget optimizer therefore withheld allocations."
                ),
                evidence_refs=request_ref,
            )
        )

    for delivery in metrics.deliveries:
        for metric in (delivery.primary, delivery.secondary):
            refs = metric.evidence_refs
            if metric.status == "confirmed":
                statements.append(
                    DecisionStatement(
                        category="confirmed_fact",
                        text=(
                            f"{delivery.ad_id}/{delivery.scope_id}: {metric.name}="
                            f"{metric.value} {metric.unit}; status confirmed."
                        ),
                        evidence_refs=refs,
                    )
                )
                if metric.meets_limit is not None:
                    statements.append(
                        DecisionStatement(
                            category="confirmed_fact",
                            text=(
                                f"{delivery.ad_id}/{delivery.scope_id}: protected "
                                f"metric meets limit={metric.meets_limit}."
                            ),
                            evidence_refs=refs,
                        )
                    )
            else:
                category: DecisionCategory = (
                    "contradictory_evidence"
                    if "conflict" in (metric.reason or "").lower()
                    else "missing_evidence"
                )
                statements.append(
                    DecisionStatement(
                        category=category,
                        text=(
                            f"{delivery.ad_id}/{delivery.scope_id}: {metric.name} "
                            f"is {metric.status}; {metric.reason or 'no usable value'}."
                        ),
                        evidence_refs=refs,
                    )
                )

    for issue in (*evidence_bundle.issues, *metrics.issues):
        is_conflict = (
            getattr(issue, "severity", "warning") == "error"
            or "conflict" in issue.code.lower()
            or "conflict" in issue.message.lower()
        )
        statements.append(
            DecisionStatement(
                category="contradictory_evidence" if is_conflict else "missing_evidence",
                text=issue.message,
                evidence_refs=(
                    issue.source_references
                    if hasattr(issue, "source_references")
                    else issue.evidence_refs
                ),
            )
        )

    for finding in review.findings:
        statements.append(
            DecisionStatement(
                category=(
                    "contradictory_evidence"
                    if finding.severity == "error"
                    else "uncertainty"
                ),
                text=finding.message,
                evidence_refs=finding.evidence_refs,
            )
        )

    for constraint in budget.constraints:
        refs = constraint.evidence_refs
        if constraint.ad_id and constraint.scope_id:
            statements.append(
                DecisionStatement(
                    category="ruled_out_option",
                    text=(
                        f"{constraint.ad_id}/{constraint.scope_id} was not allocated: "
                        f"{constraint.message}"
                    ),
                    evidence_refs=refs,
                )
            )
        elif any(
            token in constraint.code
            for token in ("missing", "unavailable", "unconfirmed", "unverified")
        ):
            statements.append(
                DecisionStatement(
                    category="missing_evidence",
                    text=constraint.message,
                    evidence_refs=refs,
                )
            )
        else:
            statements.append(
                DecisionStatement(
                    category="confirmed_fact",
                    text=constraint.message,
                    evidence_refs=refs,
                )
            )

    for allocation in budget.allocations:
        statements.append(
            DecisionStatement(
                category="recommendation",
                text=(
                    f"Recommend USD {allocation.recommended_amount_usd} for "
                    f"{allocation.ad_id}/{allocation.scope_id}: {allocation.explanation}"
                ),
                evidence_refs=allocation.evidence_refs,
            )
        )
    if not budget.allocations:
        blocked_refs = tuple(
            sorted(
                {
                    reference
                    for constraint in budget.constraints
                    for reference in constraint.evidence_refs
                }
            )
        )
        statements.append(
            DecisionStatement(
                category="inference",
                text=(
                    "No placement passed every deterministic evidence, quote, "
                    "eligibility, cap, question-review, and performance gate; funds "
                    "remain unallocated."
                ),
                evidence_refs=blocked_refs,
            )
        )

    for insight in creative.insights:
        statements.append(
            DecisionStatement(
                category="inference",
                text=f"{insight.ad_id}: {insight.identified_pattern}",
                evidence_refs=insight.evidence_refs,
            )
        )
        statements.append(
            DecisionStatement(
                category="recommendation",
                text=(
                    f"{insight.ad_id} ({insight.recommendation_type}): "
                    f"{insight.recommendation}"
                ),
                evidence_refs=insight.evidence_refs,
            )
        )
        for limitation in insight.limitations:
            statements.append(
                DecisionStatement(
                    category="uncertainty",
                    text=f"{insight.ad_id}: {limitation}",
                    evidence_refs=insight.evidence_refs,
                )
            )
    for issue in creative.issues:
        statements.append(
            DecisionStatement(
                category="missing_evidence",
                text=issue.message,
                evidence_refs=issue.evidence_refs,
            )
        )

    unique: dict[tuple[DecisionCategory, str, tuple[str, ...]], DecisionStatement] = {}
    for statement in statements:
        key = (statement.category, statement.text, statement.evidence_refs)
        unique[key] = statement
    return tuple(
        sorted(
            unique.values(),
            key=lambda statement: (
                statement.category,
                statement.text,
                statement.evidence_refs,
            ),
        )
    )


def orchestrate_request(
    request_data: Mapping[str, str],
    *,
    dataset_dir: str | Path | None = None,
    allocation_quotes: Mapping[Placement, AllocationQuote] | None = None,
    question_reviewed: bool = False,
) -> CampaignDecision:
    """Run retrieval, evidence review, metrics, optimization, creative and validation.

    The implementation is deterministic and does not call an external LLM or send
    request/evidence data to a provider. Free-text constraints are not inferred;
    callers must explicitly attest that they reviewed them before allocations are
    considered by the budget optimizer.
    """
    request = _understand_request(request_data, question_reviewed)
    evidence_bundle = retrieve_evidence(request_data, dataset_dir)
    if (
        evidence_bundle.case_id != request.case_id
        or evidence_bundle.campaign_id != request.campaign_id
        or evidence_bundle.as_of != request.as_of
    ):
        raise ValueError("Retrieved evidence does not match the request identity")

    evidence_review = review_evidence(request, evidence_bundle)
    hard_evidence_findings = tuple(
        finding
        for finding in evidence_review.findings
        if finding.severity == "error"
    )
    if hard_evidence_findings:
        raise DecisionValidationError(hard_evidence_findings)

    metrics = analyze_campaign_metrics(request_data, evidence_bundle)
    quotes = allocation_quotes or {}
    budget = optimize_budget(
        request_data,
        evidence_bundle,
        metrics,
        quotes,
        question_reviewed=question_reviewed,
    )
    creative = analyze_creative_intelligence(
        request_data,
        evidence_bundle,
        metrics,
    )
    statements = _reasoning_statements(
        request,
        evidence_bundle,
        metrics,
        budget,
        creative,
        evidence_review,
    )
    validation = validate_decision(
        request,
        evidence_bundle,
        metrics,
        budget,
        creative,
        quotes,
        statements,
    )
    if not validation.passed:
        raise DecisionValidationError(
            tuple(
                finding
                for finding in validation.findings
                if finding.severity == "error"
            )
        )

    return CampaignDecision(
        request=request,
        evidence_bundle=evidence_bundle,
        evidence_review=evidence_review,
        metrics=metrics,
        budget=budget,
        creative=creative,
        statements=statements,
        validation=validation,
        reasoning_mode="deterministic",
    )
