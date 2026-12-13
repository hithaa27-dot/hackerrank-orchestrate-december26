from dataclasses import replace
import unittest

from meraki.intelligence import (
    EvidenceBundle,
    EvidenceItem,
    analyze_campaign_metrics,
    analyze_creative_intelligence,
)


def _request(objective: str = "cost_per_outcome") -> dict[str, str]:
    return {
        "case_id": "case_creative",
        "campaign_id": "campaign_creative",
        "as_of": "2026-03-10",
        "objective": objective,
        "success_event": "purchase",
        "secondary_metric": "return_rate",
        "secondary_operator": "<=",
        "secondary_limit_pct": "10",
    }


def _bundle(
    request: dict[str, str],
    ads: list[dict[str, object]],
) -> EvidenceBundle:
    evidence: list[EvidenceItem] = []
    scope_ids = sorted({str(ad.get("scope", "scope_a")) for ad in ads})
    for scope_id in scope_ids:
        evidence.append(
            EvidenceItem(
                evidence_id=f"scope:{scope_id}",
                source="dataset/case_scopes.sqlite",
                campaign_id=request["campaign_id"],
                ad_id=None,
                metric_name="scope_eligibility",
                metric_value="eligible",
                reporting_period=None,
                reporting_date=request["as_of"],
                eligibility_status="eligible",
                source_reference=f"scope:{scope_id}",
                quality="observed",
                scope_id=scope_id,
                details={
                    "audience": "new mobile shoppers",
                    "platform": "social",
                    "channel": "feed",
                },
            )
        )

    for index, ad in enumerate(ads):
        ad_id = str(ad["ad_id"])
        scope_id = str(ad.get("scope", "scope_a"))
        delivery_id = str(ad.get("delivery_id", f"delivery_{index}"))
        path = str(ad.get("asset", "creative.jpg"))
        evidence.extend(
            [
                EvidenceItem(
                    evidence_id=f"ad:{ad_id}",
                    source="dataset/ads.sqlite",
                    campaign_id=request["campaign_id"],
                    ad_id=ad_id,
                    metric_name="ad_creative",
                    metric_value=str(ad.get("copy", "Save time with mobile ordering.")),
                    reporting_period=None,
                    reporting_date=None,
                    eligibility_status="not_applicable",
                    source_reference=f"ad:{ad_id}",
                    quality="observed",
                    details={
                        "ad_source": "campaign",
                        "brand": "Sample brand",
                        "cta": str(ad.get("cta", "Order now")),
                        "media_paths": (f"media/{path}",),
                    },
                ),
                EvidenceItem(
                    evidence_id=f"asset:{ad_id}",
                    source=f"dataset/media/{path}",
                    campaign_id=request["campaign_id"],
                    ad_id=ad_id,
                    metric_name="creative_asset_metadata",
                    metric_value="." + path.rsplit(".", 1)[-1],
                    reporting_period=None,
                    reporting_date=None,
                    eligibility_status="not_applicable",
                    source_reference=f"dataset/media/{path}",
                    quality="metadata_only",
                    details={"size_bytes": 1000},
                ),
            ]
        )
        for metric, value in (
            ("impressions", ad.get("impressions", 1000)),
            ("clicks", ad.get("clicks", 10)),
            ("interactions", ad.get("interactions", 25)),
            ("spend_usd", ad.get("spend", 40)),
        ):
            evidence.append(
                EvidenceItem(
                    evidence_id=f"delivery:{delivery_id}:{metric}",
                    source="dataset/delivery_report.sqlite",
                    campaign_id=request["campaign_id"],
                    ad_id=ad_id,
                    metric_name=metric,
                    metric_value=value,
                    reporting_period="2026-03-08",
                    reporting_date="2026-03-08",
                    eligibility_status="eligible",
                    source_reference=f"delivery:{delivery_id}",
                    quality="observed" if value is not None else "incomplete",
                    scope_id=scope_id,
                    details={
                        "ad_source": "campaign",
                        "metric_quality": "observed" if value is not None else "incomplete",
                    },
                    delivery_id=delivery_id,
                )
            )
        outcome_count = ad.get("outcomes", 5)
        evidence.extend(
            [
                EvidenceItem(
                    evidence_id=f"outcome:{delivery_id}",
                    source="dataset/outcome_reports.sqlite",
                    campaign_id=request["campaign_id"],
                    ad_id=ad_id,
                    metric_name=request["success_event"],
                    metric_value=outcome_count,
                    reporting_period="2026-03-08",
                    reporting_date="2026-03-09",
                    eligibility_status="eligible",
                    source_reference=f"outcome:{delivery_id}",
                    quality=str(ad.get("outcome_quality", "settled")),
                    scope_id=scope_id,
                    details={"stage": "outcome", "settles_on": "2026-03-09"},
                    delivery_id=delivery_id,
                ),
                EvidenceItem(
                    evidence_id=f"secondary:{delivery_id}",
                    source="dataset/secondary_reports.sqlite",
                    campaign_id=request["campaign_id"],
                    ad_id=ad_id,
                    metric_name=request["secondary_metric"],
                    metric_value=ad.get("secondary_numerator", 1),
                    reporting_period="2026-03-08",
                    reporting_date="2026-03-09",
                    eligibility_status="eligible",
                    source_reference=f"secondary:{delivery_id}",
                    quality="settled",
                    scope_id=scope_id,
                    details={
                        "denominator": 20,
                        "window_days": 7,
                        "settles_on": "2026-03-09",
                    },
                    delivery_id=delivery_id,
                ),
            ]
        )
        for segment_start, segment_end, starts, ends, clicks in ad.get("segments", []):
            evidence.append(
                EvidenceItem(
                    evidence_id=f"video:{delivery_id}:{segment_start}",
                    source="dataset/video_segment_metrics.sqlite",
                    campaign_id=request["campaign_id"],
                    ad_id=ad_id,
                    metric_name="video_segment_engagement",
                    metric_value=clicks,
                    reporting_period="2026-03-08",
                    reporting_date="2026-03-09",
                    eligibility_status="eligible",
                    source_reference=f"video:{delivery_id}:{segment_start}",
                    quality="observed",
                    scope_id=scope_id,
                    details={
                        "segment_start_ms": segment_start,
                        "segment_end_ms": segment_end,
                        "playbacks_at_start": starts,
                        "playbacks_at_end": ends,
                    },
                    delivery_id=delivery_id,
                )
            )

    return EvidenceBundle(
        case_id=request["case_id"],
        campaign_id=request["campaign_id"],
        as_of=request["as_of"],
        evidence=tuple(evidence),
        issues=(),
    )


class CreativeIntelligenceTests(unittest.TestCase):
    def test_links_client_creative_asset_and_supported_audience(self) -> None:
        request = _request()
        bundle = _bundle(request, [{"ad_id": "ad_a", "asset": "hero.jpg"}])

        result = analyze_creative_intelligence(request, bundle)

        self.assertEqual(len(result.insights), 1)
        insight = result.insights[0]
        self.assertEqual(insight.campaign_id, "campaign_creative")
        self.assertEqual(insight.creative_reference, "ad_a")
        self.assertEqual(insight.asset_references, ("dataset/media/hero.jpg",))
        self.assertEqual(insight.target_audiences, ("new mobile shoppers / social / feed",))
        self.assertTrue(
            any("not visually inspected" in line for line in insight.observed_evidence)
        )
        self.assertIn(
            "Image/video contents were not visually inspected; asset references and file metadata only.",
            insight.limitations,
        )

    def test_same_scope_ctr_pattern_is_descriptive_and_not_causal(self) -> None:
        request = _request()
        bundle = _bundle(
            request,
            [
                {"ad_id": "ad_high", "clicks": 30},
                {"ad_id": "ad_low", "clicks": 5},
            ],
        )

        result = analyze_creative_intelligence(request, bundle)
        by_ad = {insight.ad_id: insight for insight in result.insights}

        self.assertIn("above other campaign creative", by_ad["ad_high"].identified_pattern)
        self.assertIn("below other campaign creative", by_ad["ad_low"].identified_pattern)
        self.assertIn("not evidence that the creative caused", by_ad["ad_low"].identified_pattern)
        self.assertIn(
            "purchase for the cost_per_outcome objective and protect return_rate",
            by_ad["ad_low"].recommendation,
        )
        self.assertTrue(
            {
                "delivery:delivery_0:impressions",
                "delivery:delivery_0:clicks",
            }
            <= set(by_ad["ad_low"].evidence_refs)
        )
        self.assertTrue(
            any("upstream response measures" in item for item in by_ad["ad_low"].limitations)
        )

    def test_video_retention_supports_a_test_hypothesis_without_visual_claims(self) -> None:
        request = _request()
        bundle = _bundle(
            request,
            [
                {
                    "ad_id": "ad_video",
                    "asset": "story.mp4",
                    "segments": [
                        (0, 3000, 100, 70, 4),
                        (3000, 6000, 70, 21, 2),
                    ],
                }
            ],
        )

        result = analyze_creative_intelligence(request, bundle)
        insight = result.insights[0]

        self.assertIn("lower in the later segment", insight.identified_pattern)
        self.assertIn("shorter opening", insight.recommendation)
        self.assertEqual(insight.recommendation_type, "ai_generated_test_hypothesis")
        self.assertIn("not an explanation of the video's visual content", insight.identified_pattern)
        self.assertTrue(
            any("visually inspected" in limitation for limitation in insight.limitations)
        )

    def test_confirmed_objective_and_guardrail_are_reported_separately(self) -> None:
        request = _request()
        bundle = _bundle(request, [{"ad_id": "ad_a", "outcomes": 5}])
        metrics = analyze_campaign_metrics(request, bundle)

        result = analyze_creative_intelligence(request, bundle, metrics)
        insight = result.insights[0]

        self.assertTrue(
            any("confirmed cost_per_outcome=8.0 USD" in line for line in insight.observed_evidence)
        )
        self.assertTrue(
            any(
                "protected metric 5" in line and "meets limit=True" in line
                for line in insight.observed_evidence
            )
        )
        self.assertEqual(insight.confidence, "low")
        self.assertIn("do not establish which creative element", insight.reasoning)

    def test_completed_comparison_is_reported_without_causal_attribution(self) -> None:
        request = _request("max_confirmed_outcomes")
        bundle = _bundle(
            request,
            [
                {"ad_id": "ad_a", "delivery_id": "delivery_a", "outcomes": 8},
                {"ad_id": "ad_b", "delivery_id": "delivery_b", "outcomes": 4},
            ],
        )
        design = tuple(
            EvidenceItem(
                evidence_id=f"ab:{ad_id}",
                source="dataset/ab_tests.sqlite",
                campaign_id=request["campaign_id"],
                ad_id=ad_id,
                metric_name="ab_test_design",
                metric_value="CTA",
                reporting_period="2026-03-08",
                reporting_date="2026-03-09",
                eligibility_status="eligible",
                source_reference=f"ab:{ad_id}",
                quality="observed",
                scope_id="scope_a",
                details={
                    "comparison_id": "comparison_a",
                    "arm_id": arm_id,
                    "assignment_method": "randomized",
                    "held_fixed": "same audience and offer",
                },
                delivery_id=delivery_id,
            )
            for ad_id, delivery_id, arm_id in (
                ("ad_a", "delivery_a", "arm_a"),
                ("ad_b", "delivery_b", "arm_b"),
            )
        )
        bundle = replace(bundle, evidence=bundle.evidence + design)
        metrics = analyze_campaign_metrics(request, bundle)

        result = analyze_creative_intelligence(request, bundle, metrics)
        insight = result.insights[0]

        self.assertIn("Recorded comparison comparison_a", insight.identified_pattern)
        self.assertIn("8 confirmed qualifying outcomes", insight.identified_pattern)
        self.assertIn("4 confirmed qualifying outcomes", insight.identified_pattern)
        self.assertIn("do not establish that the changed creative element caused", insight.identified_pattern)
        self.assertTrue(any(ref.startswith("ab:") for ref in insight.evidence_refs))
        self.assertEqual(insight.confidence, "moderate")

    def test_missing_performance_is_an_evidence_gap_not_a_performance_claim(self) -> None:
        request = _request()
        bundle = _bundle(
            request,
            [
                {
                    "ad_id": "ad_a",
                    "impressions": None,
                    "clicks": None,
                    "interactions": None,
                    "outcomes": None,
                    "outcome_quality": "incomplete",
                }
            ],
        )

        result = analyze_creative_intelligence(request, bundle)
        insight = result.insights[0]

        self.assertEqual(insight.confidence, "unavailable")
        self.assertEqual(insight.recommendation_type, "evidence_gap")
        self.assertIn("Do not select a creative winner yet.", insight.recommendation)
        self.assertIn(
            "No confirmed objective metric is available for this ad by the request cutoff.",
            insight.limitations,
        )

    def test_missing_asset_file_is_not_described_as_inspected(self) -> None:
        request = _request()
        bundle = _bundle(request, [{"ad_id": "ad_a"}])
        evidence = tuple(
            replace(item, quality="unavailable", metric_value=None)
            if item.metric_name == "creative_asset_metadata"
            else item
            for item in bundle.evidence
        )

        result = analyze_creative_intelligence(
            request, replace(bundle, evidence=evidence)
        )
        insight = result.insights[0]

        self.assertIn("At least one referenced media file is unavailable.", insight.limitations)
        self.assertIn("file metadata is unavailable", insight.observed_evidence[0])

    def test_unrun_campaign_creative_is_not_assigned_an_audience(self) -> None:
        request = _request()
        bundle = _bundle(request, [{"ad_id": "ad_unrun"}])
        evidence = tuple(
            item
            for item in bundle.evidence
            if item.delivery_id is None
        )

        result = analyze_creative_intelligence(
            request, replace(bundle, evidence=evidence)
        )
        insight = result.insights[0]

        self.assertEqual(insight.target_audiences, ())
        self.assertIn(
            "No verified delivery links this creative to an eligible audience.",
            insight.limitations,
        )

    def test_request_and_bundle_identity_must_match(self) -> None:
        request = _request()
        bundle = _bundle(request, [{"ad_id": "ad_a"}])
        wrong_request = dict(request, case_id="case_other")

        with self.assertRaises(ValueError):
            analyze_creative_intelligence(wrong_request, bundle)


if __name__ == "__main__":
    unittest.main()
