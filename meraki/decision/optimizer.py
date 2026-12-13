"""Conservative deterministic budget selection for one campaign request."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TypeAlias

from meraki.intelligence.metrics import CampaignMetricAnalysis, DeliveryMetricAnalysis
from meraki.intelligence.retrieval import EvidenceBundle, EvidenceItem


MoneyInput: TypeAlias = Decimal | int | float | str
Placement: TypeAlias = tuple[str, str]
_CENT = Decimal("0.01")
_CAMPAIGN_BUDGET = re.compile(
    r"\*\*Total budget\*\*\s*USD\s*\$?([\d,]+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AllocationQuote:
    """Explicit, caller-supplied future placement price; never inferred from history."""

    amount_usd: MoneyInput
    source_reference: str


@dataclass(frozen=True)
class RecommendedAllocation:
    """A recommended quote package, separate from historical delivery spend."""

    ad_id: str
    scope_id: str
    recommended_amount_usd: Decimal
    quote_reference: str
    historical_spend_usd: Decimal
    historical_outcomes: int
    explanation: str
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True)
class OptimizationConstraint:
    """A cap, evidence gate, or selection reason applied by the optimizer."""

    code: str
    message: str
    ad_id: str | None = None
    scope_id: str | None = None
    limit_usd: Decimal | None = None
    requested_usd: Decimal | None = None
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class BudgetOptimizationResult:
    """Complete per-request budget recommendation and reconciliation."""

    case_id: str
    campaign_id: str
    objective: str
    request_budget_usd: Decimal
    campaign_budget_limit_usd: Decimal | None
    permitted_spend_usd: Decimal
    allocated_budget_usd: Decimal
    unallocated_budget_usd: Decimal
    allocations: tuple[RecommendedAllocation, ...]
    constraints: tuple[OptimizationConstraint, ...]
    question_reviewed: bool


@dataclass(frozen=True)
class _Candidate:
    ad_id: str
    scope_id: str
    quote_usd: Decimal
    quote_reference: str
    scope_cap_usd: Decimal
    ad_cap_usd: Decimal
    historical_spend_usd: Decimal
    historical_outcomes: int
    cost_per_outcome: Decimal | None
    historical_net_value_usd: Decimal | None
    evidence_refs: tuple[str, ...]


def _money(value: object, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, float, str)):
        raise ValueError(f"{field} must be a non-negative USD amount")
    try:
        amount = Decimal(str(value).replace(",", "").replace("$", "").strip())
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be a non-negative USD amount") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{field} must be a non-negative USD amount")
    return amount


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, float, str)):
        raise ValueError(f"{field} must be a finite number")
    try:
        amount = Decimal(str(value).replace(",", "").replace("$", "").strip())
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not amount.is_finite():
        raise ValueError(f"{field} must be a finite number")
    return amount


def _brief_budget(
    campaign_id: str,
    items: Sequence[EvidenceItem],
) -> tuple[Decimal | None, tuple[str, ...]]:
    matching = [
        item for item in items
        if item.metric_name == "campaign_brief"
        and item.campaign_id == campaign_id
    ]
    parsed: list[tuple[Decimal, str]] = []
    for item in matching:
        if not isinstance(item.metric_value, str):
            continue
        matches = list(_CAMPAIGN_BUDGET.finditer(item.metric_value))
        if len(matches) == 1:
            match = matches[0]
            parsed.append(
                (_money(match.group(1), "campaign total budget"), item.evidence_id)
            )
    if not matching or len(parsed) != len(matching):
        return None, tuple(sorted(item.evidence_id for item in matching))
    values = {value for value, _ in parsed}
    refs = tuple(sorted(reference for _, reference in parsed))
    if len(values) != 1:
        return None, refs
    return next(iter(values)), refs


def _scope_caps(
    items: Sequence[EvidenceItem],
) -> dict[str, tuple[bool, Decimal | None, tuple[str, ...]]]:
    grouped: dict[str, list[EvidenceItem]] = defaultdict(list)
    for item in items:
        if (
            item.source != "dataset/case_scopes.sqlite"
            or item.metric_name != "scope_eligibility"
            or item.scope_id is None
        ):
            continue
        grouped[item.scope_id].append(item)

    scopes: dict[str, tuple[bool, Decimal | None, tuple[str, ...]]] = {}
    for scope_id, rows in grouped.items():
        refs = tuple(sorted(item.evidence_id for item in rows))
        eligible = all(
            item.eligibility_status == "eligible" and item.metric_value == "eligible"
            for item in rows
        )
        try:
            raw_caps = [item.details.get("max_spend_usd") for item in rows]
            if any(raw_cap is None for raw_cap in raw_caps):
                cap = None
            else:
                cap_values = {
                    _money(raw_cap, "scope max_spend_usd") for raw_cap in raw_caps
                }
                cap = next(iter(cap_values)) if len(cap_values) == 1 else None
        except ValueError:
            cap = None
        scopes[scope_id] = (eligible, cap, refs)
    return scopes


def _ad_caps(
    items: Sequence[EvidenceItem],
) -> dict[Placement, tuple[Decimal | None, tuple[str, ...], str | None]]:
    grouped: dict[Placement, list[EvidenceItem]] = defaultdict(list)
    for item in items:
        if (
            item.source == "dataset/ad_limits.sqlite"
            and item.metric_name == "max_spend_usd"
            and item.ad_id is not None
            and item.scope_id is not None
        ):
            grouped[(item.ad_id, item.scope_id)].append(item)

    caps: dict[Placement, tuple[Decimal | None, tuple[str, ...], str | None]] = {}
    for placement, rows in grouped.items():
        refs = tuple(sorted(item.evidence_id for item in rows))
        if any(item.quality == "conflicting" for item in rows):
            caps[placement] = (None, refs, "ad_limit_conflict")
            continue
        if any(item.quality != "observed" for item in rows):
            caps[placement] = (None, refs, "ad_limit_unavailable")
            continue
        try:
            values = {_money(item.metric_value, "ad max_spend_usd") for item in rows}
        except ValueError:
            caps[placement] = (None, refs, "ad_limit_unavailable")
            continue
        if len(values) != 1:
            caps[placement] = (None, refs, "ad_limit_conflict")
            continue
        caps[placement] = (next(iter(values)), refs, None)
    return caps


def _confirmed_candidate_metrics(
    objective: str,
    deliveries: Sequence[DeliveryMetricAnalysis],
) -> tuple[Decimal, int, Decimal | None, Decimal | None, tuple[str, ...], str | None]:
    refs: set[str] = set()
    spends: list[Decimal] = []
    outcome_counts: list[int] = []
    net_values: list[Decimal] = []

    for delivery in deliveries:
        refs.update(delivery.spend_evidence_refs)
        refs.update(delivery.qualifying_outcomes.evidence_refs)
        refs.update(delivery.secondary.evidence_refs)
        refs.update(delivery.primary.evidence_refs)

        if delivery.spend_usd is None:
            return Decimal(0), 0, None, None, tuple(sorted(refs)), "historical_spend_unavailable"
        spend = _money(delivery.spend_usd, "historical spend")
        if spend <= 0:
            return Decimal(0), 0, None, None, tuple(sorted(refs)), "historical_spend_not_positive"
        if (
            delivery.qualifying_outcomes.status != "confirmed"
            or delivery.qualifying_outcomes.value is None
        ):
            return Decimal(0), 0, None, None, tuple(sorted(refs)), "primary_evidence_unconfirmed"
        outcomes_decimal = _money(
            delivery.qualifying_outcomes.value,
            "confirmed outcomes",
        )
        if outcomes_decimal != outcomes_decimal.to_integral_value():
            return Decimal(0), 0, None, None, tuple(sorted(refs)), "outcome_count_invalid"
        if (
            delivery.secondary.status != "confirmed"
            or delivery.secondary.meets_limit is not True
        ):
            return Decimal(0), 0, None, None, tuple(sorted(refs)), "secondary_limit_not_confirmed"
        if delivery.primary.status != "confirmed" or delivery.primary.value is None:
            return Decimal(0), 0, None, None, tuple(sorted(refs)), "primary_metric_unavailable"

        spends.append(spend)
        outcome_counts.append(int(outcomes_decimal))
        if objective == "net_value":
            net_values.append(_decimal(delivery.primary.value, "historical net value"))

    total_spend = sum(spends, Decimal(0))
    total_outcomes = sum(outcome_counts)
    if total_outcomes <= 0:
        return total_spend, total_outcomes, None, None, tuple(sorted(refs)), "no_confirmed_outcomes"
    if objective == "cost_per_outcome":
        return (
            total_spend,
            total_outcomes,
            total_spend / total_outcomes,
            None,
            tuple(sorted(refs)),
            None,
        )
    if objective == "net_value":
        return (
            total_spend,
            total_outcomes,
            None,
            sum(net_values, Decimal(0)),
            tuple(sorted(refs)),
            None,
        )
    return total_spend, total_outcomes, None, None, tuple(sorted(refs)), None


def _candidate_rank(
    objective: str,
    candidate: _Candidate,
) -> tuple[object, ...]:
    if objective == "cost_per_outcome":
        return (
            candidate.cost_per_outcome,
            -candidate.historical_outcomes,
            candidate.quote_usd,
            candidate.ad_id,
            candidate.scope_id,
        )
    if objective == "net_value":
        net_value = candidate.historical_net_value_usd or Decimal(0)
        return (
            -(net_value / candidate.quote_usd),
            -net_value,
            candidate.quote_usd,
            candidate.ad_id,
            candidate.scope_id,
        )
    return (
        -(Decimal(candidate.historical_outcomes) / candidate.quote_usd),
        -candidate.historical_outcomes,
        candidate.quote_usd,
        candidate.ad_id,
        candidate.scope_id,
    )


def optimize_budget(
    request: Mapping[str, str],
    evidence_bundle: EvidenceBundle,
    metrics: CampaignMetricAnalysis,
    allocation_quotes: Mapping[Placement, AllocationQuote],
    *,
    question_reviewed: bool = False,
) -> BudgetOptimizationResult:
    """Select explicit quote packages using confirmed metrics and binding caps.

    Historical delivery measurements rank quoted packages; no performance rate is
    projected onto the quote amount. Free-text constraints require caller review.
    """
    required = ("case_id", "campaign_id", "as_of", "budget_usd", "objective")
    missing = [field for field in required if not request.get(field)]
    if missing:
        raise ValueError(f"Request is missing required fields: {', '.join(missing)}")
    if not isinstance(question_reviewed, bool):
        raise ValueError("question_reviewed must be a bool")

    case_id = request["case_id"]
    campaign_id = request["campaign_id"]
    objective = request["objective"]
    budget = _money(request["budget_usd"], "request budget")
    if objective not in {"cost_per_outcome", "max_confirmed_outcomes", "net_value"}:
        raise ValueError(f"Unsupported objective: {objective}")

    if (
        evidence_bundle.case_id != case_id
        or evidence_bundle.campaign_id != campaign_id
        or evidence_bundle.as_of != request["as_of"]
        or metrics.case_id != case_id
        or metrics.campaign_id != campaign_id
        or metrics.as_of != request["as_of"]
        or metrics.objective != objective
    ):
        raise ValueError("Request, evidence bundle, and metrics must identify the same case")

    constraints: list[OptimizationConstraint] = [
        OptimizationConstraint(
            code="request_budget",
            message="Allocations are bounded by this request's budget.",
            limit_usd=budget,
        )
    ]
    campaign_budget, campaign_refs = _brief_budget(
        campaign_id,
        evidence_bundle.evidence,
    )
    if campaign_budget is None:
        permitted_spend = Decimal(0)
        constraints.append(
            OptimizationConstraint(
                code="campaign_budget_unavailable",
                message="The campaign brief total budget is missing or ambiguous; no spend is permitted.",
                evidence_refs=campaign_refs,
            )
        )
    else:
        permitted_spend = min(budget, campaign_budget)
        constraints.append(
            OptimizationConstraint(
                code="campaign_budget_limit",
                message="Per-request spend is capped at the lower of request budget and campaign total.",
                limit_usd=permitted_spend,
                evidence_refs=campaign_refs,
            )
        )
        if campaign_budget < budget:
            constraints.append(
                OptimizationConstraint(
                    code="campaign_budget_restricts_request",
                    message="The campaign total limits this request below its stated budget.",
                    limit_usd=campaign_budget,
                    requested_usd=budget,
                    evidence_refs=campaign_refs,
                )
            )

    if budget == 0:
        constraints.append(
            OptimizationConstraint(
                code="zero_budget",
                message="The request has no budget available for allocation.",
            )
        )
    if not question_reviewed:
        constraints.append(
            OptimizationConstraint(
                code="question_constraints_unverified",
                message=(
                    "The request question has not been reviewed; possible "
                    "booking, stock, timing, or economic constraints are unresolved."
                ),
            )
        )

    scopes = _scope_caps(evidence_bundle.evidence)
    ad_caps = _ad_caps(evidence_bundle.evidence)
    deliveries_by_placement: dict[Placement, list[DeliveryMetricAnalysis]] = defaultdict(list)
    for delivery in metrics.deliveries:
        if delivery.campaign_id == campaign_id:
            deliveries_by_placement[(delivery.ad_id, delivery.scope_id)].append(delivery)

    if not deliveries_by_placement:
        constraints.append(
            OptimizationConstraint(
                code="performance_evidence_missing",
                message="No client-campaign delivery metrics are available to evaluate.",
            )
        )
    for ad_id, scope_id in sorted(set(allocation_quotes) - set(deliveries_by_placement)):
        scope_facts = scopes.get(scope_id)
        if scope_facts is None or not scope_facts[0]:
            constraints.append(
                OptimizationConstraint(
                    code="scope_not_eligible",
                    message="The quoted placement lacks affirmative request-specific scope eligibility.",
                    ad_id=ad_id,
                    scope_id=scope_id,
                    evidence_refs=scope_facts[2] if scope_facts else (),
                )
            )
            continue
        constraints.append(
            OptimizationConstraint(
                code="performance_evidence_missing",
                message="The quoted placement has no matching Stage 3 delivery metrics.",
                ad_id=ad_id,
                scope_id=scope_id,
            )
        )

    candidate_by_placement: dict[Placement, _Candidate] = {}
    for placement in sorted(deliveries_by_placement):
        ad_id, scope_id = placement
        placement_refs = tuple(
            sorted(
                reference
                for delivery in deliveries_by_placement[placement]
                for reference in (
                    *delivery.spend_evidence_refs,
                    *delivery.qualifying_outcomes.evidence_refs,
                    *delivery.secondary.evidence_refs,
                    *delivery.primary.evidence_refs,
                )
            )
        )
        scope_facts = scopes.get(scope_id)
        if scope_facts is None or not scope_facts[0]:
            constraints.append(
                OptimizationConstraint(
                    code="scope_not_eligible",
                    message="The placement lacks affirmative request-specific scope eligibility.",
                    ad_id=ad_id,
                    scope_id=scope_id,
                    evidence_refs=scope_facts[2] if scope_facts else placement_refs,
                )
            )
            continue
        scope_cap = scope_facts[1]
        if scope_cap is None:
            constraints.append(
                OptimizationConstraint(
                    code="scope_cap_unavailable",
                    message="The eligible scope has no numeric spend cap.",
                    ad_id=ad_id,
                    scope_id=scope_id,
                    evidence_refs=scope_facts[2],
                )
            )
            continue

        ad_cap_data = ad_caps.get(placement)
        if ad_cap_data is None or ad_cap_data[0] is None:
            code = ad_cap_data[2] if ad_cap_data and ad_cap_data[2] else "ad_cap_unavailable"
            constraints.append(
                OptimizationConstraint(
                    code=code,
                    message="A unique, non-conflicting current ad-specific spend cap is required.",
                    ad_id=ad_id,
                    scope_id=scope_id,
                    evidence_refs=ad_cap_data[1] if ad_cap_data else placement_refs,
                )
            )
            continue
        ad_cap, ad_cap_refs, _ = ad_cap_data

        quote = allocation_quotes.get(placement)
        if quote is None:
            constraints.append(
                OptimizationConstraint(
                    code="future_quote_missing",
                    message="No explicit future quote was supplied for this ad/scope package.",
                    ad_id=ad_id,
                    scope_id=scope_id,
                    limit_usd=min(scope_cap, ad_cap),
                    evidence_refs=placement_refs,
                )
            )
            continue
        if (
            not isinstance(quote, AllocationQuote)
            or not isinstance(quote.source_reference, str)
            or not quote.source_reference.strip()
        ):
            constraints.append(
                OptimizationConstraint(
                    code="future_quote_invalid",
                    message="A quote must include a positive amount and source reference.",
                    ad_id=ad_id,
                    scope_id=scope_id,
                )
            )
            continue
        try:
            quote_amount = _money(quote.amount_usd, "future quote")
        except ValueError as exc:
            constraints.append(
                OptimizationConstraint(
                    code="future_quote_invalid",
                    message=str(exc),
                    ad_id=ad_id,
                    scope_id=scope_id,
                )
            )
            continue
        if quote_amount == 0 or quote_amount != quote_amount.quantize(_CENT):
            constraints.append(
                OptimizationConstraint(
                    code="future_quote_invalid",
                    message="Future quote must be positive and expressed in whole cents.",
                    ad_id=ad_id,
                    scope_id=scope_id,
                    requested_usd=quote_amount,
                )
            )
            continue
        if quote_amount > scope_cap:
            constraints.append(
                OptimizationConstraint(
                    code="scope_cap_exceeded",
                    message="The quoted package exceeds its eligible scope cap.",
                    ad_id=ad_id,
                    scope_id=scope_id,
                    limit_usd=scope_cap,
                    requested_usd=quote_amount,
                    evidence_refs=scope_facts[2],
                )
            )
            continue
        if quote_amount > ad_cap:
            constraints.append(
                OptimizationConstraint(
                    code="ad_cap_exceeded",
                    message="The quoted package exceeds its ad-specific cap.",
                    ad_id=ad_id,
                    scope_id=scope_id,
                    limit_usd=ad_cap,
                    requested_usd=quote_amount,
                    evidence_refs=ad_cap_refs,
                )
            )
            continue

        (
            historical_spend,
            historical_outcomes,
            cost_per_outcome,
            historical_net_value,
            metric_refs,
            metric_failure,
        ) = _confirmed_candidate_metrics(
            objective,
            deliveries_by_placement[placement],
        )
        if metric_failure:
            constraints.append(
                OptimizationConstraint(
                    code=metric_failure,
                    message=(
                        f"Confirmed primary and passing secondary metrics are "
                        f"required for {ad_id} in {scope_id}."
                    ),
                    ad_id=ad_id,
                    scope_id=scope_id,
                    evidence_refs=metric_refs,
                )
            )
            continue
        if objective == "net_value" and (
            historical_net_value is None or historical_net_value <= 0
        ):
            constraints.append(
                OptimizationConstraint(
                    code="net_value_not_positive",
                    message="Only packages with positive confirmed historical net value are eligible.",
                    ad_id=ad_id,
                    scope_id=scope_id,
                    evidence_refs=metric_refs,
                )
            )
            continue
        candidate_by_placement[placement] = _Candidate(
            ad_id=ad_id,
            scope_id=scope_id,
            quote_usd=quote_amount,
            quote_reference=quote.source_reference,
            scope_cap_usd=scope_cap,
            ad_cap_usd=ad_cap,
            historical_spend_usd=historical_spend,
            historical_outcomes=historical_outcomes,
            cost_per_outcome=cost_per_outcome,
            historical_net_value_usd=historical_net_value,
            evidence_refs=tuple(sorted(set(metric_refs + scope_facts[2] + ad_cap_refs))),
        )

    candidates = sorted(
        candidate_by_placement.values(),
        key=lambda candidate: _candidate_rank(objective, candidate),
    )
    selected: list[_Candidate] = []
    if budget > 0 and campaign_budget is not None and question_reviewed:
        scope_usage: dict[str, Decimal] = defaultdict(Decimal)
        allocated = Decimal(0)
        for candidate in candidates:
            if objective == "cost_per_outcome" and selected:
                constraints.append(
                    OptimizationConstraint(
                        code="cost_objective_single_package",
                        message=(
                            "No spend-response curve is available; the lowest "
                            "historical cost-per-outcome quoted package is preferred "
                            "instead of extrapolating across packages."
                        ),
                        ad_id=candidate.ad_id,
                        scope_id=candidate.scope_id,
                        evidence_refs=candidate.evidence_refs,
                    )
                )
                continue
            if allocated + candidate.quote_usd > permitted_spend:
                constraints.append(
                    OptimizationConstraint(
                        code="request_or_campaign_budget_restricts_quote",
                        message="The complete quoted package does not fit the remaining permitted budget.",
                        ad_id=candidate.ad_id,
                        scope_id=candidate.scope_id,
                        limit_usd=permitted_spend - allocated,
                        requested_usd=candidate.quote_usd,
                        evidence_refs=candidate.evidence_refs,
                    )
                )
                continue
            if scope_usage[candidate.scope_id] + candidate.quote_usd > candidate.scope_cap_usd:
                constraints.append(
                    OptimizationConstraint(
                        code="scope_cap_restricts_quote",
                        message="The package would exceed the remaining scope cap.",
                        ad_id=candidate.ad_id,
                        scope_id=candidate.scope_id,
                        limit_usd=candidate.scope_cap_usd - scope_usage[candidate.scope_id],
                        requested_usd=candidate.quote_usd,
                        evidence_refs=candidate.evidence_refs,
                    )
                )
                continue
            selected.append(candidate)
            allocated += candidate.quote_usd
            scope_usage[candidate.scope_id] += candidate.quote_usd

    allocations = tuple(
        RecommendedAllocation(
            ad_id=candidate.ad_id,
            scope_id=candidate.scope_id,
            recommended_amount_usd=candidate.quote_usd,
            quote_reference=candidate.quote_reference,
            historical_spend_usd=candidate.historical_spend_usd,
            historical_outcomes=candidate.historical_outcomes,
            explanation=(
                f"Selected the explicit quoted package using confirmed historical "
                f"{objective} performance and a confirmed passing secondary metric; "
                "historical spend is evidence only, not the recommended amount."
            ),
            evidence_refs=candidate.evidence_refs,
        )
        for candidate in sorted(selected, key=lambda item: (item.ad_id, item.scope_id))
    )
    allocated_budget = sum(
        (allocation.recommended_amount_usd for allocation in allocations),
        Decimal(0),
    )
    unallocated_budget = budget - allocated_budget
    if unallocated_budget < 0:
        raise ArithmeticError("Optimizer allocated more than the request budget")

    return BudgetOptimizationResult(
        case_id=case_id,
        campaign_id=campaign_id,
        objective=objective,
        request_budget_usd=budget,
        campaign_budget_limit_usd=campaign_budget,
        permitted_spend_usd=permitted_spend,
        allocated_budget_usd=allocated_budget,
        unallocated_budget_usd=unallocated_budget,
        allocations=allocations,
        constraints=tuple(
            sorted(
                constraints,
                key=lambda item: (
                    item.code,
                    item.ad_id or "",
                    item.scope_id or "",
                    item.message,
                ),
            )
        ),
        question_reviewed=question_reviewed,
    )
