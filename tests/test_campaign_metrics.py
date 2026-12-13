import unittest

from meraki.intelligence import (
    EvidenceBundle,
    EvidenceItem,
    analyze_campaign_metrics,
)


def _request(objective: str = "cost_per_outcome") -> dict[str, str]:
    return {
        "case_id": "case_metrics",
        "campaign_id": "campaign_metrics",
        "as_of": "2026-01-05",
        "objective": objective,
        "success_event": "signup",
        "secondary_metric": "uninstall",
        "secondary_operator": "<=",
        "secondary_limit_pct": "10",
        "outcome_value_usd": "30",
        "incentive_cost_usd": "5",
    }


def _delivery_evidence(
    delivery_id: str,
    *,
    spend: float = 100.0,
    outcome_count: int | None = 5,
    outcome_quality: str = "settled",
    secondary_numerator: int | None = 2,
    secondary_denominator: int | None = 20,
    secondary_quality: str = "settled",
) -> list[EvidenceItem]:
    date = "2026-01-03"
    evidence = [
        EvidenceItem(
            evidence_id=f"delivery:{delivery_id}:spend_usd",
            source="dataset/delivery_report.sqlite",
            campaign_id="campaign_metrics",
            ad_id="ad_metrics",
            metric_name="spend_usd",
            metric_value=spend,
            reporting_period=date,
            reporting_date=date,
            eligibility_status="eligible",
            source_reference=f"delivery:{delivery_id}",
            quality="observed",
            scope_id="scope_metrics",
            details={"ad_source": "campaign"},
            delivery_id=delivery_id,
        ),
        EvidenceItem(
            evidence_id=f"outcome_reports:outcome_{delivery_id}",
            source="dataset/outcome_reports.sqlite",
            campaign_id="campaign_metrics",
            ad_id="ad_metrics",
            metric_name="signup",
            metric_value=outcome_count,
            reporting_period=date,
            reporting_date=date,
            eligibility_status="eligible",
            source_reference=f"outcome:{delivery_id}",
            quality=outcome_quality,
            scope_id="scope_metrics",
            details={"stage": "outcome", "settles_on": date},
            delivery_id=delivery_id,
        ),
        EvidenceItem(
            evidence_id=f"secondary_reports:secondary_{delivery_id}",
            source="dataset/secondary_reports.sqlite",
            campaign_id="campaign_metrics",
            ad_id="ad_metrics",
            metric_name="uninstall",
            metric_value=secondary_numerator,
            reporting_period=date,
            reporting_date=date,
            eligibility_status="eligible",
            source_reference=f"secondary:{delivery_id}",
            quality=secondary_quality,
            scope_id="scope_metrics",
            details={
                "denominator": secondary_denominator,
                "window_days": 7,
                "settles_on": date,
            },
            delivery_id=delivery_id,
        ),
    ]
    return evidence


def _bundle(
    request: dict[str, str],
    evidence: list[EvidenceItem],
) -> EvidenceBundle:
    return EvidenceBundle(
        case_id=request["case_id"],
        campaign_id=request["campaign_id"],
        as_of=request["as_of"],
        evidence=tuple(evidence),
        issues=(),
    )


class CampaignMetricsTests(unittest.TestCase):
    def test_cost_per_outcome_and_secondary_limit_are_matched_per_delivery(self) -> None:
        request = _request()
        analysis = analyze_campaign_metrics(
            request,
            _bundle(request, _delivery_evidence("delivery_a")),
        )

        delivery = analysis.deliveries[0]
        self.assertEqual(delivery.delivery_id, "delivery_a")
        self.assertEqual(delivery.primary.value, 20.0)
        self.assertEqual(delivery.primary.status, "confirmed")
        self.assertEqual(delivery.primary.numerator, 100.0)
        self.assertEqual(delivery.primary.denominator, 5)
        self.assertEqual(delivery.qualifying_outcomes.value, 5)
        self.assertEqual(delivery.secondary.value, 10.0)
        self.assertTrue(delivery.secondary.meets_limit)
        self.assertEqual(delivery.secondary.window_days, 7)

    def test_only_exact_outcome_stage_counts_and_zero_has_no_cost_ratio(self) -> None:
        request = _request()
        evidence = _delivery_evidence("delivery_a", outcome_count=0)
        evidence.extend(
            [
                EvidenceItem(
                    evidence_id="outcome_reports:funnel_signup",
                    source="dataset/outcome_reports.sqlite",
                    campaign_id="campaign_metrics",
                    ad_id="ad_metrics",
                    metric_name="signup",
                    metric_value=50,
                    reporting_period="2026-01-03",
                    reporting_date="2026-01-03",
                    eligibility_status="eligible",
                    source_reference="outcome:funnel_signup",
                    quality="settled",
                    scope_id="scope_metrics",
                    details={"stage": "funnel"},
                    delivery_id="delivery_a",
                ),
                EvidenceItem(
                    evidence_id="outcome_reports:other_event",
                    source="dataset/outcome_reports.sqlite",
                    campaign_id="campaign_metrics",
                    ad_id="ad_metrics",
                    metric_name="purchase",
                    metric_value=99,
                    reporting_period="2026-01-03",
                    reporting_date="2026-01-03",
                    eligibility_status="eligible",
                    source_reference="outcome:other_event",
                    quality="settled",
                    scope_id="scope_metrics",
                    details={"stage": "outcome"},
                    delivery_id="delivery_a",
                ),
            ]
        )

        delivery = analyze_campaign_metrics(request, _bundle(request, evidence)).deliveries[0]

        self.assertEqual(delivery.qualifying_outcomes.value, 0)
        self.assertEqual(delivery.qualifying_outcomes.status, "confirmed")
        self.assertIsNone(delivery.primary.value)
        self.assertEqual(delivery.primary.status, "unavailable")
        self.assertEqual(delivery.primary.denominator, 0)

    def test_unsettled_values_are_not_exposed_as_confirmed_metrics(self) -> None:
        request = _request()
        evidence = _delivery_evidence(
            "delivery_a",
            outcome_quality="pending",
            secondary_quality="pending",
        )

        delivery = analyze_campaign_metrics(request, _bundle(request, evidence)).deliveries[0]

        self.assertIsNone(delivery.qualifying_outcomes.value)
        self.assertEqual(delivery.qualifying_outcomes.status, "pending")
        self.assertIsNone(delivery.primary.value)
        self.assertEqual(delivery.primary.status, "pending")
        self.assertIsNone(delivery.secondary.value)
        self.assertEqual(delivery.secondary.status, "pending")

    def test_reported_without_settlement_is_unavailable_and_diagnostic(self) -> None:
        request = _request()
        analysis = analyze_campaign_metrics(
            request,
            _bundle(
                request,
                _delivery_evidence(
                    "delivery_a",
                    outcome_quality="reported",
                    secondary_quality="reported",
                ),
            ),
        )

        delivery = analysis.deliveries[0]
        self.assertEqual(delivery.qualifying_outcomes.status, "unavailable")
        self.assertEqual(delivery.primary.status, "unavailable")
        self.assertEqual(delivery.secondary.status, "unavailable")
        self.assertTrue(
            any(issue.code == "metric_evidence_unconfirmed" for issue in analysis.issues)
        )
        self.assertTrue(
            any(issue.code == "secondary_evidence_unconfirmed" for issue in analysis.issues)
        )

    def test_greater_than_operator_and_zero_denominator(self) -> None:
        request = dict(_request(), secondary_operator=">=", secondary_limit_pct="9")
        delivery = analyze_campaign_metrics(
            request,
            _bundle(request, _delivery_evidence("delivery_a")),
        ).deliveries[0]
        self.assertEqual(delivery.secondary.value, 10.0)
        self.assertTrue(delivery.secondary.meets_limit)

        zero_denominator_analysis = analyze_campaign_metrics(
            request,
            _bundle(
                request,
                _delivery_evidence("delivery_a", secondary_denominator=0),
            ),
        )
        zero_denominator = zero_denominator_analysis.deliveries[0].secondary
        self.assertIsNone(zero_denominator.value)
        self.assertEqual(zero_denominator.status, "unavailable")
        self.assertIsNone(zero_denominator.meets_limit)
        self.assertTrue(
            any(
                issue.code == "secondary_ratio_invalid"
                for issue in zero_denominator_analysis.issues
            )
        )

    def test_conflicting_outcome_reports_cannot_produce_a_primary_metric(self) -> None:
        request = _request()
        evidence = _delivery_evidence(
            "delivery_a",
            outcome_count=5,
            outcome_quality="conflicting",
        )

        delivery = analyze_campaign_metrics(request, _bundle(request, evidence)).deliveries[0]

        self.assertIsNone(delivery.qualifying_outcomes.value)
        self.assertEqual(delivery.qualifying_outcomes.status, "unavailable")
        self.assertIsNone(delivery.primary.value)
        self.assertEqual(delivery.primary.status, "unavailable")

    def test_net_value_uses_explicit_request_economics_only(self) -> None:
        request = _request("net_value")
        delivery = analyze_campaign_metrics(
            request,
            _bundle(request, _delivery_evidence("delivery_a", spend=40, outcome_count=3)),
        ).deliveries[0]

        self.assertEqual(delivery.primary.value, 35.0)
        self.assertEqual(delivery.primary.status, "confirmed")

        incomplete_request = dict(request, incentive_cost_usd="")
        incomplete = analyze_campaign_metrics(
            incomplete_request,
            _bundle(incomplete_request, _delivery_evidence("delivery_a", spend=40, outcome_count=3)),
        )
        self.assertIsNone(incomplete.deliveries[0].primary.value)
        self.assertEqual(incomplete.deliveries[0].primary.status, "unavailable")
        self.assertTrue(
            any(issue.code == "net_value_terms_unavailable" for issue in incomplete.issues)
        )

    def test_completed_comparison_arms_keep_their_delivery_metrics_separate(self) -> None:
        request = _request("max_confirmed_outcomes")
        evidence = (
            _delivery_evidence("delivery_a", outcome_count=3)
            + _delivery_evidence("delivery_b", outcome_count=4)
        )
        for arm_id, delivery_id in (
            ("arm_a", "delivery_a"),
            ("arm_b", "delivery_b"),
        ):
            evidence.append(
                EvidenceItem(
                    evidence_id=f"ab_tests:comparison_a:{arm_id}:{delivery_id}",
                    source="dataset/ab_tests.sqlite",
                    campaign_id="campaign_metrics",
                    ad_id="ad_metrics",
                    metric_name="ab_test_design",
                    metric_value="opening",
                    reporting_period="2026-01-03",
                    reporting_date="2026-01-03",
                    eligibility_status="eligible",
                    source_reference=f"ab_test:{arm_id}",
                    quality="observed",
                    scope_id="scope_metrics",
                    details={
                        "comparison_id": "comparison_a",
                        "arm_id": arm_id,
                        "assignment_method": "random",
                        "held_fixed": "audience",
                    },
                    delivery_id=delivery_id,
                )
            )

        analysis = analyze_campaign_metrics(request, _bundle(request, evidence))

        self.assertEqual(len(analysis.comparisons), 1)
        arms = analysis.comparisons[0].arms
        self.assertEqual([arm.arm_id for arm in arms], ["arm_a", "arm_b"])
        self.assertEqual([arm.changed_element for arm in arms], ["opening", "opening"])
        self.assertEqual([arm.deliveries[0].primary.value for arm in arms], [3, 4])
        self.assertEqual(
            [arm.deliveries[0].delivery_id for arm in arms],
            ["delivery_a", "delivery_b"],
        )


if __name__ == "__main__":
    unittest.main()
