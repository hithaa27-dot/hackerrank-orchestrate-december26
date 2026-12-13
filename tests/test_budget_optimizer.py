from dataclasses import replace
from decimal import Decimal
import unittest

from meraki.decision import AllocationQuote, optimize_budget
from meraki.intelligence import (
    CampaignMetricAnalysis,
    EvidenceBundle,
    EvidenceItem,
    analyze_campaign_metrics,
)


def _build_case(
    *,
    objective: str = "cost_per_outcome",
    budget: str = "100",
    campaign_budget: str = "200",
    candidates: list[dict[str, object]] | None = None,
    outcome_value: str = "10",
    incentive_cost: str = "1",
) -> tuple[
    dict[str, str],
    EvidenceBundle,
    CampaignMetricAnalysis,
    dict[tuple[str, str], AllocationQuote],
]:
    request = {
        "case_id": "case_optimizer",
        "campaign_id": "campaign_optimizer",
        "as_of": "2026-03-10",
        "budget_usd": budget,
        "objective": objective,
        "success_event": "purchase",
        "secondary_metric": "return_rate",
        "secondary_operator": "<=",
        "secondary_limit_pct": "10",
        "outcome_value_usd": outcome_value,
        "incentive_cost_usd": incentive_cost,
        "question": "Compare the eligible placements under the protected return limit.",
    }
    if candidates is None:
        candidates = [
            {
                "ad": "ad_a",
                "scope": "scope_a",
                "scope_cap": 150,
                "ad_cap": 120,
                "spend": 100,
                "outcomes": 5,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
            }
        ]

    evidence: list[EvidenceItem] = [
        EvidenceItem(
            evidence_id="brief:campaign_optimizer",
            source="dataset/campaign_briefs/optimizer.md",
            campaign_id="campaign_optimizer",
            ad_id=None,
            metric_name="campaign_brief",
            metric_value=(
                "- **Campaign ID** `campaign_optimizer`\n"
                f"- **Total budget** USD {campaign_budget}\n"
            ),
            reporting_period=None,
            reporting_date=None,
            eligibility_status="not_applicable",
            source_reference="brief:campaign_optimizer",
            quality="available",
        )
    ]
    quotes: dict[tuple[str, str], AllocationQuote] = {}
    for index, candidate in enumerate(candidates):
        ad_id = str(candidate["ad"])
        scope_id = str(candidate["scope"])
        delivery_id = f"delivery_{index}"
        date = "2026-03-08"
        scope_eligible = candidate.get("eligible", True)
        scope_status = "eligible" if scope_eligible else "ineligible"
        evidence.extend(
            [
                EvidenceItem(
                    evidence_id=f"scope:{scope_id}",
                    source="dataset/case_scopes.sqlite",
                    campaign_id="campaign_optimizer",
                    ad_id=None,
                    metric_name="scope_eligibility",
                    metric_value=scope_status,
                    reporting_period=None,
                    reporting_date=request["as_of"],
                    eligibility_status=scope_status,
                    source_reference=f"scope:{scope_id}",
                    quality="observed",
                    scope_id=scope_id,
                    details={"max_spend_usd": candidate["scope_cap"]},
                ),
                EvidenceItem(
                    evidence_id=f"ad:{ad_id}",
                    source="dataset/ads.sqlite",
                    campaign_id="campaign_optimizer",
                    ad_id=ad_id,
                    metric_name="ad_creative",
                    metric_value="Sample copy",
                    reporting_period=None,
                    reporting_date=None,
                    eligibility_status="not_applicable",
                    source_reference=f"ad:{ad_id}",
                    quality="observed",
                    details={"ad_source": "campaign"},
                ),
                EvidenceItem(
                    evidence_id=f"delivery:{delivery_id}:spend_usd",
                    source="dataset/delivery_report.sqlite",
                    campaign_id="campaign_optimizer",
                    ad_id=ad_id,
                    metric_name="spend_usd",
                    metric_value=candidate["spend"],
                    reporting_period=date,
                    reporting_date=date,
                    eligibility_status=scope_status,
                    source_reference=f"delivery:{delivery_id}",
                    quality="observed",
                    scope_id=scope_id,
                    details={"ad_source": "campaign"},
                    delivery_id=delivery_id,
                ),
                EvidenceItem(
                    evidence_id=f"outcome_reports:{delivery_id}",
                    source="dataset/outcome_reports.sqlite",
                    campaign_id="campaign_optimizer",
                    ad_id=ad_id,
                    metric_name="purchase",
                    metric_value=candidate["outcomes"],
                    reporting_period=date,
                    reporting_date=date,
                    eligibility_status=scope_status,
                    source_reference=f"outcome:{delivery_id}",
                    quality=str(candidate.get("outcome_quality", "settled")),
                    scope_id=scope_id,
                    details={"stage": "outcome", "settles_on": date},
                    delivery_id=delivery_id,
                ),
                EvidenceItem(
                    evidence_id=f"secondary_reports:{delivery_id}",
                    source="dataset/secondary_reports.sqlite",
                    campaign_id="campaign_optimizer",
                    ad_id=ad_id,
                    metric_name="return_rate",
                    metric_value=candidate["secondary_numerator"],
                    reporting_period=date,
                    reporting_date=date,
                    eligibility_status=scope_status,
                    source_reference=f"secondary:{delivery_id}",
                    quality=str(candidate.get("secondary_quality", "settled")),
                    scope_id=scope_id,
                    details={
                        "denominator": candidate["secondary_denominator"],
                        "window_days": 7,
                        "settles_on": date,
                    },
                    delivery_id=delivery_id,
                ),
                EvidenceItem(
                    evidence_id=f"ad_limit:{ad_id}:{scope_id}",
                    source="dataset/ad_limits.sqlite",
                    campaign_id="campaign_optimizer",
                    ad_id=ad_id,
                    metric_name="max_spend_usd",
                    metric_value=candidate["ad_cap"],
                    reporting_period=date,
                    reporting_date=date,
                    eligibility_status=scope_status,
                    source_reference=f"ad_limit:{ad_id}:{scope_id}",
                    quality=str(candidate.get("ad_cap_quality", "observed")),
                    scope_id=scope_id,
                    details={"reason": "Signed future placement quote"},
                ),
            ]
        )
        if "quote" in candidate:
            quotes[(ad_id, scope_id)] = AllocationQuote(
                amount_usd=candidate["quote"],
                source_reference=f"quote:{ad_id}:{scope_id}",
            )

    bundle = EvidenceBundle(
        case_id=request["case_id"],
        campaign_id=request["campaign_id"],
        as_of=request["as_of"],
        evidence=tuple(evidence),
        issues=(),
    )
    metrics = analyze_campaign_metrics(request, bundle)
    return request, bundle, metrics, quotes


class BudgetOptimizerTests(unittest.TestCase):
    def test_cost_objective_chooses_lowest_confirmed_cost_package(self) -> None:
        candidates = [
            {
                "ad": "ad_slow",
                "scope": "scope_a",
                "scope_cap": 150,
                "ad_cap": 100,
                "spend": 100,
                "outcomes": 5,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
                "quote": 40,
            },
            {
                "ad": "ad_efficient",
                "scope": "scope_b",
                "scope_cap": 150,
                "ad_cap": 100,
                "spend": 80,
                "outcomes": 8,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
                "quote": 50,
            },
        ]
        request, bundle, metrics, quotes = _build_case(candidates=candidates)

        result = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )

        self.assertEqual(len(result.allocations), 1)
        allocation = result.allocations[0]
        self.assertEqual(allocation.ad_id, "ad_efficient")
        self.assertEqual(allocation.recommended_amount_usd, Decimal("50"))
        self.assertEqual(allocation.historical_spend_usd, Decimal("80"))
        self.assertIn("historical spend is evidence only", allocation.explanation)
        self.assertEqual(
            result.allocated_budget_usd + result.unallocated_budget_usd,
            result.request_budget_usd,
        )

    def test_net_value_uses_only_positive_confirmed_net_packages(self) -> None:
        candidates = [
            {
                "ad": "ad_positive",
                "scope": "scope_a",
                "scope_cap": 100,
                "ad_cap": 100,
                "spend": 50,
                "outcomes": 10,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
                "quote": 30,
            },
            {
                "ad": "ad_negative",
                "scope": "scope_b",
                "scope_cap": 100,
                "ad_cap": 100,
                "spend": 100,
                "outcomes": 2,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
                "quote": 20,
            },
        ]
        request, bundle, metrics, quotes = _build_case(
            objective="net_value",
            budget="60",
            candidates=candidates,
            outcome_value="10",
            incentive_cost="1",
        )

        result = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )

        self.assertEqual([item.ad_id for item in result.allocations], ["ad_positive"])
        self.assertTrue(
            any(item.code == "net_value_not_positive" for item in result.constraints)
        )

    def test_confirmed_outcome_objective_prefers_more_outcomes_per_quote(self) -> None:
        candidates = [
            {
                "ad": "ad_small",
                "scope": "scope_a",
                "scope_cap": 100,
                "ad_cap": 100,
                "spend": 80,
                "outcomes": 8,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
                "quote": 40,
            },
            {
                "ad": "ad_large",
                "scope": "scope_b",
                "scope_cap": 100,
                "ad_cap": 100,
                "spend": 80,
                "outcomes": 12,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
                "quote": 40,
            },
        ]
        request, bundle, metrics, quotes = _build_case(
            objective="max_confirmed_outcomes",
            budget="40",
            candidates=candidates,
        )

        result = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )

        self.assertEqual([item.ad_id for item in result.allocations], ["ad_large"])
        self.assertEqual(result.allocations[0].historical_outcomes, 12)

    def test_ad_and_scope_caps_block_quotes_and_are_reported(self) -> None:
        candidates = [
            {
                "ad": "ad_cap",
                "scope": "scope_ad",
                "scope_cap": 100,
                "ad_cap": 30,
                "spend": 20,
                "outcomes": 2,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
                "quote": 40,
            },
            {
                "ad": "ad_scope",
                "scope": "scope_low",
                "scope_cap": 25,
                "ad_cap": 100,
                "spend": 20,
                "outcomes": 2,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
                "quote": 40,
            },
        ]
        request, bundle, metrics, quotes = _build_case(candidates=candidates)

        result = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )

        self.assertFalse(result.allocations)
        codes = {item.code for item in result.constraints}
        self.assertIn("ad_cap_exceeded", codes)
        self.assertIn("scope_cap_exceeded", codes)

    def test_scope_cap_is_shared_across_selected_placements(self) -> None:
        candidates = [
            {
                "ad": "ad_a",
                "scope": "scope_shared",
                "scope_cap": 50,
                "ad_cap": 100,
                "spend": 20,
                "outcomes": 2,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
                "quote": 30,
            },
            {
                "ad": "ad_b",
                "scope": "scope_shared",
                "scope_cap": 50,
                "ad_cap": 100,
                "spend": 20,
                "outcomes": 3,
                "secondary_numerator": 1,
                "secondary_denominator": 20,
                "quote": 30,
            },
        ]
        request, bundle, metrics, quotes = _build_case(
            objective="max_confirmed_outcomes",
            candidates=candidates,
        )

        result = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )

        self.assertEqual([item.ad_id for item in result.allocations], ["ad_b"])
        self.assertIn(
            "scope_cap_restricts_quote",
            {item.code for item in result.constraints},
        )
        self.assertEqual(
            result.allocated_budget_usd + result.unallocated_budget_usd,
            result.request_budget_usd,
        )

    def test_malformed_scope_cap_blocks_spend_without_raising(self) -> None:
        candidate = {
            "ad": "ad_a",
            "scope": "scope_a",
            "scope_cap": "unknown",
            "ad_cap": 100,
            "spend": 20,
            "outcomes": 2,
            "secondary_numerator": 1,
            "secondary_denominator": 20,
            "quote": 20,
        }
        request, bundle, metrics, quotes = _build_case(candidates=[candidate])

        result = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )

        self.assertFalse(result.allocations)
        self.assertIn(
            "scope_cap_unavailable",
            {item.code for item in result.constraints},
        )
        self.assertEqual(result.unallocated_budget_usd, result.request_budget_usd)

    def test_campaign_total_caps_each_independent_request(self) -> None:
        candidate = {
            "ad": "ad_a",
            "scope": "scope_a",
            "scope_cap": 100,
            "ad_cap": 100,
            "spend": 20,
            "outcomes": 2,
            "secondary_numerator": 1,
            "secondary_denominator": 20,
            "quote": 60,
        }
        request, bundle, metrics, quotes = _build_case(
            budget="100",
            campaign_budget="50",
            candidates=[candidate],
        )

        result = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )

        self.assertEqual(result.permitted_spend_usd, Decimal("50"))
        self.assertFalse(result.allocations)
        self.assertEqual(result.unallocated_budget_usd, Decimal("100"))
        self.assertTrue(
            any(
                item.code == "campaign_budget_restricts_request"
                for item in result.constraints
            )
        )

    def test_ambiguous_campaign_brief_budget_prevents_spend(self) -> None:
        candidate = {
            "ad": "ad_a",
            "scope": "scope_a",
            "scope_cap": 100,
            "ad_cap": 100,
            "spend": 20,
            "outcomes": 2,
            "secondary_numerator": 1,
            "secondary_denominator": 20,
            "quote": 20,
        }
        request, bundle, metrics, quotes = _build_case(candidates=[candidate])
        evidence = tuple(
            replace(
                item,
                metric_value=(
                    "- **Total budget** USD 200\n"
                    "- **Total budget** USD 250\n"
                ),
            )
            if item.metric_name == "campaign_brief"
            else item
            for item in bundle.evidence
        )
        ambiguous_bundle = replace(bundle, evidence=evidence)

        result = optimize_budget(
            request, ambiguous_bundle, metrics, quotes, question_reviewed=True
        )

        self.assertFalse(result.allocations)
        self.assertEqual(result.permitted_spend_usd, Decimal(0))
        self.assertIn(
            "campaign_budget_unavailable",
            {item.code for item in result.constraints},
        )

    def test_secondary_failure_or_pending_status_prevents_allocation(self) -> None:
        for label, candidate, expected_code in (
            (
                "failed",
                {
                    "ad": "ad_a", "scope": "scope_a", "scope_cap": 100, "ad_cap": 100,
                    "spend": 20, "outcomes": 2, "secondary_numerator": 5,
                    "secondary_denominator": 20, "quote": 20,
                },
                "secondary_limit_not_confirmed",
            ),
            (
                "pending",
                {
                    "ad": "ad_a", "scope": "scope_a", "scope_cap": 100, "ad_cap": 100,
                    "spend": 20, "outcomes": 2, "secondary_numerator": 1,
                    "secondary_denominator": 20, "secondary_quality": "pending", "quote": 20,
                },
                "secondary_limit_not_confirmed",
            ),
        ):
            with self.subTest(label=label):
                request, bundle, metrics, quotes = _build_case(candidates=[candidate])
                result = optimize_budget(
                    request, bundle, metrics, quotes, question_reviewed=True
                )
                self.assertFalse(result.allocations)
                self.assertIn(
                    expected_code,
                    {item.code for item in result.constraints},
                )

    def test_ineligible_scope_is_never_allocated(self) -> None:
        candidate = {
            "ad": "ad_a",
            "scope": "scope_a",
            "scope_cap": 100,
            "ad_cap": 100,
            "spend": 20,
            "outcomes": 2,
            "secondary_numerator": 1,
            "secondary_denominator": 20,
            "eligible": False,
            "quote": 20,
        }
        request, bundle, metrics, quotes = _build_case(candidates=[candidate])

        result = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )

        self.assertFalse(result.allocations)
        self.assertIn(
            "scope_not_eligible",
            {item.code for item in result.constraints},
        )

    def test_zero_budget_and_unreviewed_question_are_conservative(self) -> None:
        candidate = {
            "ad": "ad_a",
            "scope": "scope_a",
            "scope_cap": 100,
            "ad_cap": 100,
            "spend": 20,
            "outcomes": 2,
            "secondary_numerator": 1,
            "secondary_denominator": 20,
            "quote": 20,
        }
        request, bundle, metrics, quotes = _build_case(
            budget="0",
            candidates=[candidate],
        )

        zero = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )
        self.assertEqual(zero.allocated_budget_usd, Decimal(0))
        self.assertEqual(zero.unallocated_budget_usd, Decimal(0))
        self.assertIn("zero_budget", {item.code for item in zero.constraints})

        request, bundle, metrics, quotes = _build_case(candidates=[candidate])
        unreviewed = optimize_budget(request, bundle, metrics, quotes)
        self.assertFalse(unreviewed.allocations)
        self.assertIn(
            "question_constraints_unverified",
            {item.code for item in unreviewed.constraints},
        )
        self.assertEqual(unreviewed.unallocated_budget_usd, Decimal("100"))

    def test_missing_metrics_quote_inventory_and_unallocated_budget(self) -> None:
        request, bundle, metrics, _ = _build_case(candidates=[])
        result = optimize_budget(
            request,
            bundle,
            metrics,
            {("ad_missing", "scope_missing"): AllocationQuote("20", "quote:missing")},
            question_reviewed=True,
        )
        self.assertFalse(result.allocations)
        self.assertIn(
            "performance_evidence_missing",
            {item.code for item in result.constraints},
        )
        self.assertEqual(result.unallocated_budget_usd, result.request_budget_usd)

        candidate = {
            "ad": "ad_a",
            "scope": "scope_a",
            "scope_cap": 100,
            "ad_cap": 100,
            "spend": 20,
            "outcomes": 2,
            "secondary_numerator": 1,
            "secondary_denominator": 20,
        }
        request, bundle, metrics, _ = _build_case(candidates=[candidate])
        missing_quote = optimize_budget(
            request, bundle, metrics, {}, question_reviewed=True
        )
        self.assertIn(
            "future_quote_missing",
            {item.code for item in missing_quote.constraints},
        )
        self.assertEqual(missing_quote.unallocated_budget_usd, Decimal("100"))

    def test_subcent_quotes_rejected_and_reconciliation_is_exact(self) -> None:
        candidate = {
            "ad": "ad_a",
            "scope": "scope_a",
            "scope_cap": 100,
            "ad_cap": 100,
            "spend": 20,
            "outcomes": 2,
            "secondary_numerator": 1,
            "secondary_denominator": 20,
            "quote": "10.005",
        }
        request, bundle, metrics, quotes = _build_case(
            budget="10.009",
            candidates=[candidate],
        )
        invalid = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )
        self.assertFalse(invalid.allocations)
        self.assertIn(
            "future_quote_invalid",
            {item.code for item in invalid.constraints},
        )

        candidate["quote"] = "10.00"
        request, bundle, metrics, quotes = _build_case(
            budget="10.009",
            candidates=[candidate],
        )
        valid = optimize_budget(
            request, bundle, metrics, quotes, question_reviewed=True
        )
        self.assertEqual(valid.allocated_budget_usd, Decimal("10.00"))
        self.assertEqual(valid.unallocated_budget_usd, Decimal("0.009"))
        self.assertEqual(
            valid.allocated_budget_usd + valid.unallocated_budget_usd,
            valid.request_budget_usd,
        )


if __name__ == "__main__":
    unittest.main()
