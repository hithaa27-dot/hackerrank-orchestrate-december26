import json
import sys
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from meraki.agent import orchestrate_request
from meraki.data import load_sample_marketing_requests
from meraki.decision import RecommendedAllocation
from meraki.intelligence import EvidenceItem
from meraki.validation import build_output_rows

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))

from evaluation.main import (
    _check_allocation_constraints,
    _check_budget_reconciliation,
    _check_citations_and_creatives,
    _check_output_budget,
    _check_reporting_cutoff,
    _check_secondary_protection,
)


class EvaluationChecksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        request = next(
            item
            for item in load_sample_marketing_requests()
            if item["case_id"] == "case_01"
        )
        cls.request = request
        cls.decision = orchestrate_request(request)

    def _with_one_allocation(self, decision=None):
        decision = decision or self.decision
        scope = next(
            item
            for item in decision.evidence_bundle.evidence
            if item.source == "dataset/case_scopes.sqlite"
            and item.metric_name == "scope_eligibility"
        )
        ad = next(
            item
            for item in decision.evidence_bundle.evidence
            if item.source == "dataset/ads.sqlite"
            and item.campaign_id == decision.request.campaign_id
            and item.metric_name == "ad_creative"
        )
        allocation = RecommendedAllocation(
            ad_id=ad.ad_id or "unknown_ad",
            scope_id=scope.scope_id or "unknown_scope",
            recommended_amount_usd=Decimal("1"),
            quote_reference="test-quote",
            historical_spend_usd=Decimal(0),
            historical_outcomes=0,
            explanation="test allocation",
            evidence_refs=(),
        )
        budget = replace(
            decision.budget,
            allocated_budget_usd=Decimal("1"),
            unallocated_budget_usd=decision.budget.request_budget_usd - Decimal("1"),
            allocations=(allocation,),
        )
        return replace(decision, budget=budget), scope

    def test_budget_audit_detects_non_reconciling_result(self) -> None:
        invalid_budget = replace(
            self.decision.budget,
            unallocated_budget_usd=self.decision.budget.unallocated_budget_usd
            - Decimal("1"),
        )
        decision = replace(self.decision, budget=invalid_budget)

        issues = _check_budget_reconciliation(self.request, decision)

        self.assertIn("budget_reconciliation", {issue["code"] for issue in issues})

    def test_budget_audit_detects_campaign_cap_exceeded(self) -> None:
        decision, _ = self._with_one_allocation()
        budget = replace(
            decision.budget,
            campaign_budget_limit_usd=Decimal("0.50"),
        )
        decision = replace(decision, budget=budget)

        issues = _check_budget_reconciliation(self.request, decision)

        self.assertIn(
            "request_or_campaign_budget_cap",
            {issue["code"] for issue in issues},
        )

    def test_output_budget_audit_detects_non_reconciling_csv_values(self) -> None:
        row = build_output_rows([self.request], [self.decision])[0]
        row["unallocated_budget_usd"] = "0"

        issues = _check_output_budget(self.request, row)

        self.assertIn("budget_reconciliation", {issue["code"] for issue in issues})

    def test_allocation_audit_rejects_ineligible_scope(self) -> None:
        decision, scope = self._with_one_allocation()
        evidence = tuple(
            replace(item, eligibility_status="ineligible", metric_value="ineligible")
            if item.evidence_id == scope.evidence_id
            else item
            for item in decision.evidence_bundle.evidence
        )
        decision = replace(
            decision,
            evidence_bundle=replace(decision.evidence_bundle, evidence=evidence),
        )

        issues = _check_allocation_constraints(decision)

        self.assertIn("scope_eligibility", {issue["code"] for issue in issues})

    def test_allocation_audit_rejects_exceeded_ad_scope_cap(self) -> None:
        decision, scope = self._with_one_allocation()
        allocation = decision.budget.allocations[0]
        ad_limit = EvidenceItem(
            evidence_id="test-ad-limit",
            source="dataset/ad_limits.sqlite",
            campaign_id=decision.request.campaign_id,
            ad_id=allocation.ad_id,
            metric_name="max_spend_usd",
            metric_value=0.5,
            reporting_period=decision.request.as_of,
            reporting_date=decision.request.as_of,
            eligibility_status="eligible",
            source_reference="test-ad-limit",
            quality="observed",
            scope_id=allocation.scope_id,
        )
        evidence = tuple(
            replace(
                item,
                details={**item.details, "max_spend_usd": 100},
            )
            if item.evidence_id == scope.evidence_id
            else item
            for item in decision.evidence_bundle.evidence
            if not (
                item.source == "dataset/ad_limits.sqlite"
                and item.ad_id == allocation.ad_id
                and item.scope_id == allocation.scope_id
            )
        ) + (ad_limit,)
        decision = replace(
            decision,
            evidence_bundle=replace(decision.evidence_bundle, evidence=evidence),
        )

        issues = _check_allocation_constraints(decision)

        self.assertIn("ad_spend_cap", {issue["code"] for issue in issues})

    def test_secondary_audit_rejects_unconfirmed_protection(self) -> None:
        decision, _ = self._with_one_allocation()

        issues = _check_secondary_protection(decision)

        self.assertIn("secondary_protection", {issue["code"] for issue in issues})

    def test_cutoff_audit_rejects_future_evidence_finding(self) -> None:
        finding = SimpleNamespace(
            severity="error",
            code="future_evidence_in_bundle",
            message="record is after as_of",
        )
        decision = replace(
            self.decision,
            evidence_review=replace(
                self.decision.evidence_review,
                findings=(finding,),
            ),
        )

        issues = _check_reporting_cutoff(decision)

        self.assertIn("reporting_cutoff", {issue["code"] for issue in issues})

    def test_citation_audit_rejects_unknown_source_id(self) -> None:
        row = build_output_rows([self.request], [self.decision])[0]
        row["evidence_refs_json"] = json.dumps(
            [{"source_id": "not-a-source", "detail": "unsupported citation"}]
        )

        issues, traceable, total, _ = _check_citations_and_creatives(
            row, self.decision
        )

        self.assertIn("citation_traceability", {issue["code"] for issue in issues})
        self.assertEqual((traceable, total), (0, 1))

    def test_creative_audit_rejects_recommendation_without_matching_insight(self) -> None:
        row = build_output_rows([self.request], [self.decision])[0]
        row["creative_recommendations_json"] = json.dumps(
            [
                {
                    "ad_variant_id": "not-a-campaign-ad",
                    "element": "copy/CTA",
                    "proposed_change": "Unsupported suggestion",
                    "source_id": "not-a-source",
                }
            ]
        )

        issues, _, _, _ = _check_citations_and_creatives(row, self.decision)

        self.assertIn("creative_support", {issue["code"] for issue in issues})


if __name__ == "__main__":
    unittest.main()
