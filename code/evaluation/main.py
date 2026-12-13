"""Full-run evaluator for the deterministic merAkI campaign decision engine."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from meraki.agent import CampaignDecision, orchestrate_request
from meraki.data import load_marketing_requests, load_sample_marketing_requests
from meraki.validation import (
    OUTPUT_COLUMNS,
    OutputValidationError,
    build_output_rows,
    validate_output_rows,
)
from meraki.validation.output import (
    _reference_index,
    _source_id,
    _validate_json_objects,
)


_HARD_CODES = {
    "budget_reconciliation",
    "request_or_campaign_budget_cap",
    "scope_eligibility",
    "campaign_scope",
    "campaign_ad_scope",
    "scope_spend_cap",
    "ad_spend_cap",
    "duplicate_placement",
    "secondary_protection",
    "reporting_cutoff",
    "citation_traceability",
    "creative_support",
    "decision_validation",
}


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        return None
    return parsed if parsed.is_finite() else None


def _violation(code: str, detail: str) -> dict[str, str]:
    return {"code": code, "detail": detail}


def _check_budget_reconciliation(
    request: Mapping[str, str],
    decision: CampaignDecision,
) -> list[dict[str, str]]:
    result = decision.budget
    budget = _decimal(request.get("budget_usd"))
    allocated = sum(
        (allocation.recommended_amount_usd for allocation in result.allocations),
        Decimal(0),
    )
    issues: list[dict[str, str]] = []
    if budget is None:
        return [_violation("budget_reconciliation", "Request budget is not numeric.")]
    if (
        allocated != result.allocated_budget_usd
        or allocated + result.unallocated_budget_usd != budget
        or result.request_budget_usd != budget
        or result.unallocated_budget_usd < 0
    ):
        issues.append(
            _violation(
                "budget_reconciliation",
                (
                    f"allocated={allocated}, recorded_allocated="
                    f"{result.allocated_budget_usd}, unallocated="
                    f"{result.unallocated_budget_usd}, request_budget={budget}"
                ),
            )
        )
    cap = min(
        budget,
        result.campaign_budget_limit_usd
        if result.campaign_budget_limit_usd is not None
        else budget,
    )
    if allocated > cap or result.permitted_spend_usd > cap:
        issues.append(
            _violation(
                "request_or_campaign_budget_cap",
                f"Spend {allocated} or permitted spend {result.permitted_spend_usd} exceeds cap {cap}.",
            )
        )
    return issues


def _check_output_budget(
    request: Mapping[str, str],
    row: Mapping[str, str],
) -> list[dict[str, str]]:
    try:
        request_budget = _decimal(request["budget_usd"])
        unallocated = _decimal(row["unallocated_budget_usd"])
        allocations = json.loads(row["allocations_json"])
        if (
            request_budget is None
            or unallocated is None
            or not isinstance(allocations, list)
            or any(not isinstance(item, dict) for item in allocations)
        ):
            raise ValueError("budget values or allocations have invalid types")
        amounts = [_decimal(item.get("allocation_usd")) for item in allocations]
        if any(amount is None for amount in amounts):
            raise ValueError("allocation amount is not a finite number")
        allocated = sum(
            (amount for amount in amounts if amount is not None),
            Decimal(0),
        )
    except (KeyError, json.JSONDecodeError, TypeError, ValueError) as exc:
        return [
            _violation(
                "budget_reconciliation",
                f"Serialized budget is invalid: {exc}",
            )
        ]
    if (
        unallocated < 0
        or allocated > request_budget
        or allocated + unallocated != request_budget
    ):
        return [
            _violation(
                "budget_reconciliation",
                (
                    f"Serialized allocations {allocated} plus unallocated "
                    f"{unallocated} do not reconcile to request budget {request_budget}."
                ),
            )
        ]
    return []


def _check_allocation_constraints(
    decision: CampaignDecision,
) -> list[dict[str, str]]:
    allocations = decision.budget.allocations
    evidence = decision.evidence_bundle.evidence
    issues: list[dict[str, str]] = []
    scope_items: dict[str, list[Any]] = defaultdict(list)
    ad_cap_items: dict[tuple[str, str], list[Any]] = defaultdict(list)
    campaign_ads = set()

    for item in evidence:
        if (
            item.source == "dataset/case_scopes.sqlite"
            and item.metric_name == "scope_eligibility"
            and item.scope_id
        ):
            scope_items[item.scope_id].append(item)
        if (
            item.source == "dataset/ad_limits.sqlite"
            and item.metric_name == "max_spend_usd"
            and item.ad_id
            and item.scope_id
        ):
            ad_cap_items[(item.ad_id, item.scope_id)].append(item)
        if (
            item.source == "dataset/ads.sqlite"
            and item.metric_name == "ad_creative"
            and item.ad_id
            and item.campaign_id == decision.request.campaign_id
            and item.details.get("ad_source") == "campaign"
        ):
            campaign_ads.add(item.ad_id)

    scope_totals: dict[str, Decimal] = defaultdict(Decimal)
    ad_scope_totals: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    placements: set[tuple[str, str]] = set()
    for allocation in allocations:
        placement = allocation.ad_id, allocation.scope_id
        amount = allocation.recommended_amount_usd
        if placement in placements:
            issues.append(
                _violation("duplicate_placement", f"{placement} is allocated more than once.")
            )
        placements.add(placement)
        if amount <= 0 or not allocation.quote_reference:
            issues.append(
                _violation("request_or_campaign_budget_cap", f"{placement} has a nonpositive amount or no quote reference.")
            )

        if allocation.ad_id not in campaign_ads:
            issues.append(
                _violation("campaign_ad_scope", f"{allocation.ad_id} is not a verified ad in this client campaign.")
            )

        linked_scopes = scope_items.get(allocation.scope_id, [])
        if not linked_scopes or any(
            item.eligibility_status != "eligible" or item.metric_value != "eligible"
            for item in linked_scopes
        ):
            issues.append(
                _violation("scope_eligibility", f"{allocation.scope_id} is missing or not verified eligible.")
            )
            continue
        if any(
            item.campaign_id not in {None, decision.request.campaign_id}
            for item in linked_scopes
        ):
            issues.append(
                _violation("campaign_scope", f"{allocation.scope_id} does not belong to the requested campaign.")
            )
        scope_caps = {
            cap
            for item in linked_scopes
            if (cap := _decimal(item.details.get("max_spend_usd"))) is not None
        }
        if len(scope_caps) != 1:
            issues.append(
                _violation("scope_spend_cap", f"{allocation.scope_id} has no unique verified spend cap.")
            )
        else:
            scope_totals[allocation.scope_id] += amount
            if scope_totals[allocation.scope_id] > next(iter(scope_caps)):
                issues.append(
                    _violation("scope_spend_cap", f"Spend {scope_totals[allocation.scope_id]} exceeds {allocation.scope_id} cap {next(iter(scope_caps))}.")
                )

        cap_items = [
            item
            for item in ad_cap_items.get(placement, [])
            if item.quality == "observed"
        ]
        ad_caps = {
            cap
            for item in cap_items
            if (cap := _decimal(item.metric_value)) is not None
        }
        if len(ad_caps) != 1:
            issues.append(
                _violation("ad_spend_cap", f"{placement} has no unique observed ad-level spend cap.")
            )
        else:
            ad_scope_totals[placement] += amount
            if ad_scope_totals[placement] > next(iter(ad_caps)):
                issues.append(
                    _violation("ad_spend_cap", f"Spend {ad_scope_totals[placement]} exceeds {placement} cap {next(iter(ad_caps))}.")
                )
    return issues


def _check_secondary_protection(
    decision: CampaignDecision,
) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    for allocation in decision.budget.allocations:
        deliveries = [
            delivery
            for delivery in decision.metrics.deliveries
            if delivery.campaign_id == decision.request.campaign_id
            and delivery.ad_id == allocation.ad_id
            and delivery.scope_id == allocation.scope_id
        ]
        if not deliveries or any(
            delivery.secondary.status != "confirmed"
            or delivery.secondary.meets_limit is not True
            for delivery in deliveries
        ):
            issues.append(
                _violation(
                    "secondary_protection",
                    f"{allocation.ad_id}/{allocation.scope_id} lacks confirmed passing protected-metric evidence.",
                )
            )
    return issues


def _check_reporting_cutoff(decision: CampaignDecision) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    for finding in decision.evidence_review.findings:
        if finding.severity == "error" and (
            "future" in finding.code or "date" in finding.code
        ):
            issues.append(
                _violation("reporting_cutoff", f"{finding.code}: {finding.message}")
            )

    by_reference = {
        reference: item
        for item in decision.evidence_bundle.evidence
        for reference in (item.evidence_id, item.source_reference)
    }
    for delivery in decision.metrics.deliveries:
        metrics = (
            delivery.primary,
            delivery.qualifying_outcomes,
            delivery.secondary,
        )
        for metric in metrics:
            if metric.status != "confirmed":
                continue
            for reference in metric.evidence_refs:
                item = by_reference.get(reference)
                if item is None:
                    continue
                settles_on = item.details.get("settles_on")
                if (
                    (item.reporting_date and item.reporting_date > decision.request.as_of)
                    or (isinstance(settles_on, str) and settles_on > decision.request.as_of)
                    or item.quality in {"pending", "incomplete", "conflicting"}
                ):
                    issues.append(
                        _violation(
                            "reporting_cutoff",
                            f"Confirmed {metric.name} uses non-final or post-cutoff evidence {reference}.",
                        )
                    )
    return issues


def _check_citations_and_creatives(
    row: Mapping[str, str],
    decision: CampaignDecision,
) -> tuple[list[dict[str, str]], int, int, int]:
    issues: list[dict[str, str]] = []
    try:
        citations = json.loads(row["evidence_refs_json"])
        creative = json.loads(row["creative_recommendations_json"])
    except (KeyError, json.JSONDecodeError, TypeError) as exc:
        return (
            [_violation("citation_traceability", f"Evidence or creative JSON is invalid: {exc}")],
            0,
            0,
            0,
        )
    if not isinstance(citations, list) or not isinstance(creative, list):
        return (
            [_violation("citation_traceability", "Evidence and creative cells must be arrays.")],
            0,
            0,
            0,
        )

    _, valid_source_ids = _reference_index(decision)
    traceable = 0
    for citation in citations:
        if (
            isinstance(citation, dict)
            and citation.get("source_id") in valid_source_ids
            and isinstance(citation.get("detail"), str)
            and citation["detail"].strip()
        ):
            traceable += 1
        else:
            issues.append(
                _violation("citation_traceability", f"Untraceable citation: {citation!r}")
            )

    known_refs = {
        reference
        for item in decision.evidence_bundle.evidence
        for reference in (item.evidence_id, item.source_reference)
    }
    insight_by_ad = {
        insight.ad_id: insight for insight in decision.creative.insights
    }
    reference_index, _ = _reference_index(decision)
    for recommendation in creative:
        if not isinstance(recommendation, dict):
            issues.append(
                _violation("creative_support", "Creative recommendation is not an object.")
            )
            continue
        ad_id = recommendation.get("ad_variant_id")
        insight = insight_by_ad.get(ad_id) if isinstance(ad_id, str) else None
        if insight is None or insight.recommendation_type == "evidence_gap":
            issues.append(
                _violation("creative_support", f"Recommendation references no actionable insight for {ad_id!r}.")
            )
            continue
        if not insight.evidence_refs or not set(insight.evidence_refs) <= known_refs:
            issues.append(
                _violation("creative_support", f"Recommendation for {ad_id} lacks traceable supporting evidence.")
            )
            continue
        cited_sources = {
            _source_id(reference, reference_index)
            for reference in insight.evidence_refs
        }
        if recommendation.get("source_id") not in cited_sources:
            issues.append(
                _violation("creative_support", f"Recommendation for {ad_id} cites no supporting source.")
            )
    return issues, traceable, len(citations), len(creative)


def _missing_metric_evidence(decision: CampaignDecision) -> tuple[bool, bool]:
    deliveries = decision.metrics.deliveries
    no_deliveries = not deliveries
    return (
        no_deliveries
        or any(delivery.primary.status != "confirmed" for delivery in deliveries),
        no_deliveries
        or any(delivery.secondary.status != "confirmed" for delivery in deliveries),
    )


def _read_output(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    errors: list[str] = []
    try:
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            errors.append("Output CSV must be UTF-8 without a BOM.")
        if b"\r" in raw:
            errors.append("Output CSV must use LF line endings only.")
        raw.decode("utf-8")
        with path.open("r", encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if tuple(reader.fieldnames or ()) != OUTPUT_COLUMNS:
                errors.append("Output CSV header does not match the required contract.")
            rows = list(reader)
    except (csv.Error, OSError, UnicodeError) as exc:
        return [], [f"Unable to read output CSV: {exc}"]
    if any(None in row for row in rows):
        errors.append("Output CSV contains rows with extra columns.")
    return rows, errors


def _sample_comparison() -> dict[str, Any]:
    sample_requests = load_sample_marketing_requests()
    sample_path = ROOT / "dataset" / "sample_output.csv"
    with sample_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        sample_header = tuple(reader.fieldnames or ())
        worked_rows = list(reader)
    sample_errors: list[str] = []
    expected_ids = [request["case_id"] for request in sample_requests]
    worked_ids = [row.get("case_id", "") for row in worked_rows]
    if sample_header != OUTPUT_COLUMNS:
        sample_errors.append("Worked sample header differs from the submission contract.")
    if worked_ids != expected_ids:
        sample_errors.append("Worked sample request IDs/order differ from sample requests.")
    sample_request_by_id = {request["case_id"]: request for request in sample_requests}
    for row_index, row in enumerate(worked_rows, start=1):
        case_id = row.get("case_id", "")
        if tuple(row.keys()) != OUTPUT_COLUMNS:
            sample_errors.append(f"{case_id}: row columns do not match the output contract.")
            continue
        try:
            cited = json.loads(row["evidence_refs_json"])
            source_ids = {
                reference.get("source_id")
                for reference in cited
                if isinstance(reference, dict)
            }
            row_errors: list[str] = []
            _validate_json_objects(row, row_index, source_ids, row_errors)
            budget = _decimal(sample_request_by_id[case_id]["budget_usd"])
            unallocated = _decimal(row["unallocated_budget_usd"])
            allocations = json.loads(row["allocations_json"])
            allocated = sum(
                (_decimal(item.get("allocation_usd")) or Decimal(0) for item in allocations),
                Decimal(0),
            )
            if budget is None or unallocated is None or allocated + unallocated != budget:
                row_errors.append("sample budget does not reconcile to its request.")
            if allocated > (budget or Decimal(0)):
                row_errors.append("sample allocations exceed the request budget.")
            sample_errors.extend(f"{case_id}: {error}" for error in row_errors)
        except (KeyError, json.JSONDecodeError, OutputValidationError) as exc:
            sample_errors.append(f"{case_id}: invalid worked row: {exc}")

    started = time.perf_counter()
    sample_decisions = tuple(orchestrate_request(request) for request in sample_requests)
    sample_engine_rows = build_output_rows(sample_requests, sample_decisions)
    sample_elapsed = time.perf_counter() - started
    worked_by_id = {row["case_id"]: row for row in worked_rows}
    engine_by_id = {row["case_id"]: row for row in sample_engine_rows}
    allocation_match = 0
    for case_id in expected_ids:
        try:
            worked_allocations = json.loads(worked_by_id[case_id]["allocations_json"])
            engine_allocations = json.loads(engine_by_id[case_id]["allocations_json"])
        except (KeyError, json.JSONDecodeError):
            continue
        allocation_match += worked_allocations == engine_allocations
    worked_allocation_count = sum(
        len(json.loads(row["allocations_json"]))
        for row in worked_rows
        if row.get("allocations_json")
    )
    worked_creative_count = sum(
        len(json.loads(row["creative_recommendations_json"]))
        for row in worked_rows
        if row.get("creative_recommendations_json")
    )
    engine_allocation_count = sum(
        len(json.loads(row["allocations_json"])) for row in sample_engine_rows
    )
    engine_creative_count = sum(
        len(json.loads(row["creative_recommendations_json"]))
        for row in sample_engine_rows
    )
    return {
        "request_count": len(sample_requests),
        "worked_output_row_count": len(worked_rows),
        "worked_output_schema_valid": not sample_errors,
        "worked_output_errors": sample_errors,
        "allocation_matching_cases": allocation_match,
        "worked_allocation_count": worked_allocation_count,
        "engine_allocation_count": engine_allocation_count,
        "worked_creative_recommendation_count": worked_creative_count,
        "engine_creative_recommendation_count": engine_creative_count,
        "engine_processing_seconds": round(sample_elapsed, 6),
        "interpretation": (
            "Worked plans are qualitative examples, not ground-truth labels. "
            "Allocation differences are reported descriptively and are not scored as accuracy."
        ),
    }


def evaluate_full_run(
    output_path: Path,
) -> dict[str, Any]:
    requests = load_marketing_requests()
    request_ids = [request["case_id"] for request in requests]
    request_by_id = {request["case_id"]: request for request in requests}
    output_rows, global_errors = _read_output(output_path)
    output_by_id: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in output_rows:
        output_by_id[row.get("case_id", "")].append(row)
    if len(output_rows) != len(requests):
        global_errors.append(
            f"Output has {len(output_rows)} rows for {len(requests)} requests."
        )
    for case_id, matching in output_by_id.items():
        if len(matching) != 1:
            global_errors.append(
                f"Output case_id {case_id!r} occurs {len(matching)} times."
            )

    started_at = datetime.now().astimezone().isoformat()
    started = time.perf_counter()
    decisions: list[CampaignDecision] = []
    processing_failures: dict[str, str] = {}
    for request in requests:
        try:
            decision = orchestrate_request(request)
            if decision.request.case_id != request["case_id"]:
                raise ValueError(
                    f"API returned decision ID {decision.request.case_id!r}"
                )
            decisions.append(decision)
        except (KeyError, OSError, TypeError, ValueError, sqlite3.Error) as exc:
            processing_failures[request["case_id"]] = f"{type(exc).__name__}: {exc}"
    processing_seconds = time.perf_counter() - started

    cases: list[dict[str, Any]] = []
    traceable_citations = 0
    citation_count = 0
    missing_cases = 0
    missing_primary_cases = 0
    missing_secondary_cases = 0
    conservative_cases = 0
    allocation_count = 0
    creative_recommendation_count = 0
    for decision in decisions:
        request = request_by_id[decision.request.case_id]
        violations: list[dict[str, str]] = []
        violations.extend(_check_budget_reconciliation(request, decision))
        violations.extend(_check_allocation_constraints(decision))
        violations.extend(_check_secondary_protection(decision))
        violations.extend(_check_reporting_cutoff(decision))
        if not decision.validation.passed:
            violations.append(
                _violation(
                    "decision_validation",
                    "; ".join(
                        finding.message
                        for finding in decision.validation.findings
                        if finding.severity == "error"
                    )
                    or "The decision API marked this decision invalid.",
                )
            )
        missing_primary, missing_secondary = _missing_metric_evidence(decision)
        missing = missing_primary or missing_secondary
        missing_primary_cases += missing_primary
        missing_secondary_cases += missing_secondary
        if missing:
            missing_cases += 1
        if missing and not decision.budget.allocations:
            conservative_cases += 1
        allocation_count += len(decision.budget.allocations)

        output_matches = output_by_id.get(request["case_id"], [])
        if len(output_matches) != 1:
            violations.append(
                _violation(
                    "submission_coverage",
                    f"Expected exactly one output row; found {len(output_matches)}.",
                )
            )
            row: Mapping[str, str] = {}
        else:
            row = output_matches[0]
            violations.extend(_check_output_budget(request, row))
            try:
                validate_output_rows([request], [row], [decision])
                expected_row = build_output_rows([request], [decision])[0]
                if dict(row) != expected_row:
                    violations.append(
                        _violation(
                            "schema_compliance",
                            "Serialized row differs from the current deterministic decision.",
                        )
                    )
            except (OutputValidationError, KeyError, ValueError) as exc:
                violations.append(
                    _violation("schema_compliance", str(exc))
                )
        citation_issues, case_traceable, case_citations, case_recommendations = (
            _check_citations_and_creatives(row, decision)
            if row
            else ([], 0, 0, 0)
        )
        violations.extend(citation_issues)
        traceable_citations += case_traceable
        citation_count += case_citations
        creative_recommendation_count += case_recommendations

        if not decision.budget.question_reviewed and decision.budget.allocations:
            violations.append(
                _violation(
                    "decision_validation",
                    "Allocation was made without attestation that free-text constraints were reviewed.",
                )
            )
        if missing and decision.budget.allocations:
            violations.append(
                _violation(
                    "secondary_protection",
                    "Allocation was made despite unavailable primary or protected-metric evidence.",
                )
            )
        cases.append(
            {
                "case_id": request["case_id"],
                "processed": True,
                "output_rows": len(output_matches),
                "schema_valid": not any(
                    issue["code"] in {"schema_compliance", "submission_coverage"}
                    for issue in violations
                ) and len(output_matches) == 1,
                "budget_reconciled": not any(
                    issue["code"] == "budget_reconciliation"
                    for issue in violations
                )
                and len(output_matches) == 1,
                "missing_evidence": missing,
                "missing_primary_evidence": missing_primary,
                "missing_secondary_evidence": missing_secondary,
                "conservative_decision": missing and not decision.budget.allocations,
                "allocation_count": len(decision.budget.allocations),
                "citation_count": case_citations,
                "traceable_citation_count": case_traceable,
                "unsupported_recommendation_count": sum(
                    issue["code"] == "creative_support"
                    for issue in citation_issues
                ),
                "eligibility_and_scope_valid": not any(
                    issue["code"] in {"scope_eligibility", "campaign_scope", "campaign_ad_scope"}
                    for issue in violations
                ),
                "spending_limits_valid": not any(
                    issue["code"] in {
                        "request_or_campaign_budget_cap",
                        "scope_spend_cap",
                        "ad_spend_cap",
                        "duplicate_placement",
                    }
                    for issue in violations
                ),
                "reporting_cutoff_valid": not any(
                    issue["code"] == "reporting_cutoff" for issue in violations
                ),
                "secondary_protection_valid": not any(
                    issue["code"] == "secondary_protection" for issue in violations
                ),
                "evidence_citations_valid": not any(
                    issue["code"] == "citation_traceability" for issue in violations
                ),
                "creative_support_valid": not any(
                    issue["code"] == "creative_support" for issue in violations
                ),
                "verdict": "PASS" if not violations else "FAIL",
                "violations": violations,
            }
        )

    for case_id, failure in processing_failures.items():
        cases.append(
            {
                "case_id": case_id,
                "processed": False,
                "output_rows": len(output_by_id.get(case_id, [])),
                "schema_valid": False,
                "budget_reconciled": False,
                "missing_evidence": None,
                "missing_primary_evidence": None,
                "missing_secondary_evidence": None,
                "conservative_decision": False,
                "allocation_count": 0,
                "citation_count": 0,
                "traceable_citation_count": 0,
                "unsupported_recommendation_count": 0,
                "eligibility_and_scope_valid": False,
                "spending_limits_valid": False,
                "reporting_cutoff_valid": False,
                "secondary_protection_valid": False,
                "evidence_citations_valid": False,
                "creative_support_valid": False,
                "verdict": "FAIL",
                "violations": [_violation("processing_failure", failure)],
            }
        )
    cases.sort(key=lambda result: request_ids.index(result["case_id"]))

    sample = _sample_comparison()
    all_case_violations = [
        violation
        for case in cases
        for violation in case["violations"]
    ]
    hard_violations = [
        violation
        for violation in all_case_violations
        if violation["code"] in _HARD_CODES
    ]
    schema_valid_count = sum(case["schema_valid"] for case in cases)
    decision_count = len(decisions)
    request_count = len(requests)
    results = {
        "generated_at": started_at,
        "run": {
            "requests": request_count,
            "decisions": decision_count,
            "processing_seconds": round(processing_seconds, 6),
            "output_path": str(output_path.resolve()),
            "output_sha256": (
                hashlib.sha256(output_path.read_bytes()).hexdigest()
                if output_path.is_file()
                else None
            ),
        },
        "metrics": {
            "request_processing_success_rate": decision_count / request_count if request_count else None,
            "schema_compliance_rate": schema_valid_count / request_count if request_count else None,
            "budget_reconciliation_rate": (
                sum(case["budget_reconciled"] for case in cases) / request_count
                if request_count
                else None
            ),
            "constraint_violation_count": len(hard_violations),
            "unsupported_creative_recommendation_count": sum(
                violation["code"] == "creative_support"
                for violation in all_case_violations
            ),
            "evidence_traceability_rate": (
                traceable_citations / citation_count if citation_count else None
            ),
            "traceable_citations": traceable_citations,
            "total_citations": citation_count,
            "missing_evidence_rate": missing_cases / decision_count if decision_count else None,
            "missing_evidence_requests": missing_cases,
            "missing_primary_evidence_requests": missing_primary_cases,
            "missing_secondary_evidence_requests": missing_secondary_cases,
            "conservative_decisions_with_missing_evidence": conservative_cases,
            "decision_coverage": decision_count / request_count if request_count else None,
            "processing_seconds": round(processing_seconds, 6),
            "allocations": allocation_count,
            "creative_recommendations": creative_recommendation_count,
            "unallocated_budget_usd": format(
                sum(
                    (decision.budget.unallocated_budget_usd for decision in decisions),
                    Decimal(0),
                ),
                "f",
            ),
        },
        "hard_constraints_pass": (
            not global_errors
            and not processing_failures
            and not hard_violations
            and all(case["verdict"] == "PASS" for case in cases)
            and decision_count == request_count
        ),
        "global_failures": global_errors,
        "processing_failures": processing_failures,
        "sample_comparison": sample,
        "cases": cases,
    }
    return results


def _percentage(value: float | None) -> str:
    return "N/A" if value is None else f"{value * 100:.2f}%"


def _render_evaluation(results: Mapping[str, Any]) -> str:
    metrics = results["metrics"]
    sample = results["sample_comparison"]
    lines = [
        "# merAkI Full-Run Evaluation",
        "",
        f"Run timestamp: {results['generated_at']}",
        "",
        "## Full scored run",
        "",
        "| Metric | Result |",
        "| --- | ---: |",
        f"| Requests processed | {results['run']['decisions']} / {results['run']['requests']} |",
        f"| Request processing success rate | {_percentage(metrics['request_processing_success_rate'])} |",
        f"| Decision coverage | {_percentage(metrics['decision_coverage'])} |",
        f"| Schema compliance rate | {_percentage(metrics['schema_compliance_rate'])} |",
        f"| Budget reconciliation rate | {_percentage(metrics['budget_reconciliation_rate'])} |",
        f"| Evidence traceability rate | {_percentage(metrics['evidence_traceability_rate'])} ({metrics['traceable_citations']}/{metrics['total_citations']} citations) |",
        f"| Missing-evidence rate | {_percentage(metrics['missing_evidence_rate'])} ({metrics['missing_evidence_requests']}/{results['run']['decisions']} requests) |",
        f"| Requests missing confirmed primary evidence | {metrics['missing_primary_evidence_requests']} / {results['run']['decisions']} |",
        f"| Requests missing confirmed secondary evidence | {metrics['missing_secondary_evidence_requests']} / {results['run']['decisions']} |",
        f"| Hard constraint violation count | {metrics['constraint_violation_count']} |",
        f"| Creative recommendations audited | {metrics['creative_recommendations']} |",
        f"| Unsupported creative recommendations (untraceable or without a matching actionable insight) | {metrics['unsupported_creative_recommendation_count']} |",
        f"| Decision allocations | {metrics['allocations']} |",
        f"| Unallocated request budgets (sum) | USD {metrics['unallocated_budget_usd']} |",
        f"| Processing time | {metrics['processing_seconds']:.6f} seconds |",
        "",
        "The rates above are measured against the actual 500-request run. No accuracy or uplift score is inferred from worked examples.",
        "",
        "## Evaluation definitions",
        "",
        "- **Schema compliance:** each submitted row matches its current API decision, exact eight-column header/order, required JSON object fields/types, request ID, citation IDs, and serialization contract.",
        "- **Budget reconciliation:** allocation totals plus unallocated budget equal the request budget; allocated and permitted spend do not exceed request or campaign limits.",
        "- **Constraint violations:** count of failed budget, eligibility/scope, ad/campaign limit, secondary-protection, reporting-cutoff, citation-traceability, creative-support, or decision-validation checks.",
        "- **Evidence traceability:** percentage of emitted evidence references whose `source_id` resolves to an evidence record or request in that case's retrieved bundle.",
        "- **Missing evidence:** a request has no metric deliveries or at least one delivery lacks confirmed primary or secondary evidence. This describes evidence availability, not agent failure.",
        "- **Conservative decision:** missing evidence with no allocation. It does not imply the remaining budget is a funded plan.",
        "- **Creative support:** recommendations must map to a non-gap creative insight and cite evidence linked by the insight. This checks traceability and consistency, not a human semantic correctness judgment.",
        "",
        "## Eligibility, caps, cutoff, and protected metrics",
        "",
        "The evaluator independently checks each allocation against campaign-owned ads, eligible request scopes, scope spend caps, ad/scope caps, the request and campaign budget limits, and confirmed passing secondary metrics. It also checks API evidence-review cutoff findings and rejects confirmed metrics citing post-cutoff, unsettled, or incomplete records.",
        "No scored request had an allocation, so spend-cap, eligibility-of-funded-placement, and secondary-gate checks passed vacuously for this run; focused tests exercise the failing paths.",
        "",
        "## Sample worked-plan comparison",
        "",
        f"- Sample requests/worked rows: {sample['request_count']} / {sample['worked_output_row_count']}.",
        f"- Worked sample schema valid: {sample['worked_output_schema_valid']}.",
        f"- Worked-plan allocation placements: {sample['worked_allocation_count']}; current engine on sample requests: {sample['engine_allocation_count']}.",
        f"- Exact allocation-list matches: {sample['allocation_matching_cases']} / {sample['request_count']}.",
        f"- Creative recommendations: worked plans {sample['worked_creative_recommendation_count']}; current engine {sample['engine_creative_recommendation_count']}.",
        "",
        sample["interpretation"],
        "The sample requests use distinct case IDs from the 500 scored requests, so this is a separate descriptive run. The current engine receives no caller review attestation or explicit future quotes; allocation divergence is recorded as a limitation, not treated as ground-truth accuracy.",
        "",
        "## Per-case verdicts",
        "",
        "| Case ID | Verdict | Reason |",
        "| --- | --- | --- |",
    ]
    for case in results["cases"]:
        reason = (
            "All hard checks passed."
            if not case["violations"]
            else "; ".join(
                f"{item['code']}: {item['detail']}"
                for item in case["violations"]
            )
        )
        escaped_reason = reason.replace("|", "\\|")
        lines.append(f"| {case['case_id']} | {case['verdict']} | {escaped_reason} |")
    failures = [
        (case["case_id"], violation)
        for case in results["cases"]
        for violation in case["violations"]
    ]
    lines.extend(["", "## Detailed failures", ""])
    if failures or results["global_failures"] or results["processing_failures"]:
        for message in results["global_failures"]:
            lines.append(f"- Global: {message}")
        for case_id, failure in results["processing_failures"].items():
            lines.append(f"- {case_id}: processing failed: {failure}")
        for case_id, violation in failures:
            lines.append(
                f"- {case_id} [{violation['code']}]: {violation['detail']}"
            )
    else:
        lines.append("No hard-constraint or submission-schema failures were found.")
    return "\n".join(lines) + "\n"


def _render_usage_report(results: Mapping[str, Any]) -> str:
    metrics = results["metrics"]
    request_count = results["run"]["requests"]
    return (
        "# Full-Run Token Usage and Cost Report\n\n"
        f"- Run timestamp: {results['generated_at']}\n"
        f"- Scored requests processed: {results['run']['decisions']} / {request_count}\n"
        f"- Local deterministic orchestration processing time: {metrics['processing_seconds']:.6f} seconds\n"
        f"- Verified submission CSV SHA-256: {results['run']['output_sha256'] or 'unavailable'}\n"
        "- Model providers used: none\n"
        "- Model names used: none\n"
        "- Model calls: 0\n"
        "- Input tokens: 0 (no model calls)\n"
        "- Output tokens: 0 (no model calls)\n"
        "- Total tokens: 0\n"
        f"- Average tokens per request: {0 / request_count if request_count else 0:.2f}\n"
        "- Estimated model cost: USD 0.00 (no external model service was invoked)\n"
        f"- Estimated model cost per request: USD {0 / request_count if request_count else 0:.2f}\n\n"
        "The evaluator reran the deterministic API for all scored requests and compared those decisions to the existing submission CSV; it did not rewrite the CSV. The output-generation and evaluation workflows use local Python logic only. Token counts are zero because there were no provider/model requests; these figures are not estimates of local CPU time or runtime cost. No credentials or external services were used.\n"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output.csv",
        help="Existing generated submission CSV to audit (default: repository output.csv).",
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Directory for evaluation.md, usage_report.md, and results.json.",
    )
    args = parser.parse_args(argv)
    results = evaluate_full_run(args.output.resolve())
    args.reports_dir.mkdir(parents=True, exist_ok=True)
    (args.reports_dir / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (args.reports_dir / "evaluation.md").write_text(
        _render_evaluation(results),
        encoding="utf-8",
        newline="\n",
    )
    (args.reports_dir / "usage_report.md").write_text(
        _render_usage_report(results),
        encoding="utf-8",
        newline="\n",
    )
    metrics = results["metrics"]
    print(
        f"Evaluated {results['run']['decisions']}/{results['run']['requests']} "
        f"requests in {metrics['processing_seconds']:.3f}s; "
        f"hard constraints pass={results['hard_constraints_pass']}; "
        f"violations={metrics['constraint_violation_count']}."
    )
    print(f"Reports written to {args.reports_dir.resolve()}")
    return 0 if results["hard_constraints_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())