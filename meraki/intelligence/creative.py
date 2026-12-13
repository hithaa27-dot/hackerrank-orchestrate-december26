"""Evidence-grounded creative insights over retrieved campaign evidence."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

from meraki.intelligence.metrics import (
    CampaignMetricAnalysis,
    ComparisonAnalysis,
    analyze_campaign_metrics,
)
from meraki.intelligence.retrieval import EvidenceBundle, EvidenceItem


CreativeConfidence = Literal["moderate", "low", "unavailable"]
RecommendationType = Literal[
    "ai_generated_test_hypothesis", "evidence_based_baseline", "evidence_gap"
]


@dataclass(frozen=True)
class CreativeInsight:
    """One campaign ad's observed creative evidence and a qualified suggestion."""

    creative_reference: str
    campaign_id: str
    ad_id: str
    target_audiences: tuple[str, ...]
    asset_references: tuple[str, ...]
    observed_evidence: tuple[str, ...]
    identified_pattern: str
    recommendation: str
    recommendation_type: RecommendationType
    reasoning: str
    confidence: CreativeConfidence
    limitations: tuple[str, ...]
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True)
class CreativeIntelligenceIssue:
    """Missing or unusable creative evidence for this request."""

    code: str
    message: str
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class CreativeIntelligenceAnalysis:
    """Structured creative insights for a single request and campaign."""

    case_id: str
    campaign_id: str
    as_of: str
    objective: str
    insights: tuple[CreativeInsight, ...]
    issues: tuple[CreativeIntelligenceIssue, ...]


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def _percent(numerator: Decimal, denominator: Decimal) -> str:
    return f"{(numerator * 100 / denominator):.2f}%"


def _audience_label(scope: EvidenceItem) -> str | None:
    details = scope.details
    audience = details.get("audience")
    dimensions = [
        str(value).strip()
        for value in (audience, details.get("platform"), details.get("channel"))
        if isinstance(value, str) and value.strip()
    ]
    return " / ".join(dimensions) if dimensions else None


def _delivery_observations(
    items: Sequence[EvidenceItem],
    ad_id: str,
) -> tuple[list[str], dict[str, tuple[Decimal, Decimal]], set[str], set[str]]:
    by_delivery: dict[str, dict[str, EvidenceItem]] = defaultdict(dict)
    scopes: set[str] = set()
    for item in items:
        if (
            item.source != "dataset/delivery_report.sqlite"
            or item.ad_id != ad_id
            or item.campaign_id is None
            or item.delivery_id is None
            or item.quality != "observed"
            or item.details.get("ad_source") != "campaign"
            or item.metric_name not in {"impressions", "clicks", "interactions"}
        ):
            continue
        if item.scope_id:
            scopes.add(item.scope_id)
        by_delivery[item.delivery_id][item.metric_name or ""] = item

    observations: list[str] = []
    rates_by_scope: dict[str, tuple[Decimal, Decimal]] = {}
    refs: set[str] = set()
    for delivery_id, facts in sorted(by_delivery.items()):
        impressions_item = facts.get("impressions")
        clicks_item = facts.get("clicks")
        interactions_item = facts.get("interactions")
        impressions = _decimal(impressions_item.metric_value) if impressions_item else None
        clicks = _decimal(clicks_item.metric_value) if clicks_item else None
        interactions = (
            _decimal(interactions_item.metric_value) if interactions_item else None
        )
        if impressions_item:
            refs.add(impressions_item.evidence_id)
        if clicks_item:
            refs.add(clicks_item.evidence_id)
        if interactions_item:
            refs.add(interactions_item.evidence_id)
        measured: list[str] = [f"delivery {delivery_id}"]
        if impressions is not None:
            measured.append(f"{impressions:g} impressions")
        if clicks is not None:
            measured.append(f"{clicks:g} clicks")
        if interactions is not None:
            measured.append(f"{interactions:g} interactions")
        if impressions is not None and clicks is not None and impressions > 0:
            measured.append(f"observed CTR {_percent(clicks, impressions)}")
            scope_id = impressions_item.scope_id if impressions_item else None
            if scope_id:
                previous = rates_by_scope.get(scope_id, (Decimal(0), Decimal(0)))
                rates_by_scope[scope_id] = (
                    previous[0] + clicks,
                    previous[1] + impressions,
                )
        if measured:
            observations.append("; ".join(measured) + ".")

    return observations, rates_by_scope, refs, scopes


def _video_observations(
    items: Sequence[EvidenceItem],
    ad_id: str,
) -> tuple[list[str], list[str], set[str]]:
    by_delivery: dict[str, list[EvidenceItem]] = defaultdict(list)
    refs: set[str] = set()
    for item in items:
        if (
            item.source != "dataset/video_segment_metrics.sqlite"
            or item.metric_name != "video_segment_engagement"
            or item.ad_id != ad_id
            or item.delivery_id is None
            or item.quality != "observed"
        ):
            continue
        by_delivery[item.delivery_id].append(item)
        refs.add(item.evidence_id)

    observations: list[str] = []
    patterns: list[str] = []
    for delivery_id, segments in sorted(by_delivery.items()):
        ordered = sorted(
            segments,
            key=lambda item: (
                _decimal(item.details.get("segment_start_ms")) or Decimal(0),
                _decimal(item.details.get("segment_end_ms")) or Decimal(0),
                item.evidence_id,
            ),
        )
        retention: list[tuple[Decimal, Decimal]] = []
        for item in ordered:
            start = _decimal(item.details.get("playbacks_at_start"))
            end = _decimal(item.details.get("playbacks_at_end"))
            segment_start = _decimal(item.details.get("segment_start_ms"))
            segment_end = _decimal(item.details.get("segment_end_ms"))
            cta_clicks = _decimal(item.metric_value)
            if start is None or end is None or segment_start is None or segment_end is None:
                continue
            ratio = end / start if start > 0 else None
            if ratio is not None:
                retention.append((segment_start, ratio))
            line = (
                f"delivery {delivery_id}, {segment_start / 1000:g}–"
                f"{segment_end / 1000:g}s segment: {start:g} playbacks at start, "
                f"{end:g} at end"
            )
            if ratio is not None:
                line += f" ({_percent(end, start)} segment retention)"
            if cta_clicks is not None:
                line += f", {cta_clicks:g} CTA clicks"
            observations.append(line + ".")

        if len(retention) > 1 and retention[-1][1] < retention[0][1]:
            patterns.append(
                f"Reported segment retention was lower in the later segment of "
                f"delivery {delivery_id} ({_percent(retention[-1][1], Decimal(1))} "
                f"versus {_percent(retention[0][1], Decimal(1))} in the first "
                "segment); this is an observed playback pattern, not an explanation "
                "of the video's visual content."
            )
    return observations, patterns, refs


def _comparison_summary(
    comparison: ComparisonAnalysis,
    objective: str,
) -> tuple[str | None, dict[str, tuple[str, ...]], bool]:
    arm_summaries: dict[str, str] = {}
    arm_ads: dict[str, tuple[str, ...]] = {}
    arm_guardrails_pass: dict[str, bool] = {}
    for arm in comparison.arms:
        deliveries = arm.deliveries
        ad_ids = sorted({delivery.ad_id for delivery in deliveries})
        arm_ads[arm.arm_id] = tuple(ad_ids)
        primary_values = [delivery.primary for delivery in deliveries]
        if not deliveries or any(
            metric.status != "confirmed" or metric.value is None
            for metric in primary_values
        ):
            continue

        if objective == "cost_per_outcome":
            if any(delivery.spend_usd is None for delivery in deliveries):
                continue
            spend = sum(
                (
                    value
                    for delivery in deliveries
                    if (value := _decimal(delivery.spend_usd)) is not None
                ),
                Decimal(0),
            )
            outcomes = sum(
                (
                    value
                    for delivery in deliveries
                    if (value := _decimal(delivery.qualifying_outcomes.value))
                    is not None
                ),
                Decimal(0),
            )
            if outcomes <= 0:
                continue
            primary_text = f"observed cost per outcome USD {spend / outcomes:.2f}"
        elif objective == "net_value":
            value = sum(
                (_decimal(metric.value) or Decimal(0) for metric in primary_values),
                Decimal(0),
            )
            primary_text = f"observed net value USD {value:.2f}"
        else:
            outcomes = sum(
                (
                    _decimal(delivery.qualifying_outcomes.value) or Decimal(0)
                    for delivery in deliveries
                ),
                Decimal(0),
            )
            primary_text = f"{outcomes:g} confirmed qualifying outcomes"

        secondary = [delivery.secondary for delivery in deliveries]
        if all(
            metric.status == "confirmed"
            and _decimal(metric.numerator) is not None
            and _decimal(metric.denominator) is not None
            and _decimal(metric.denominator) > 0
            for metric in secondary
        ):
            numerator = sum(
                (_decimal(metric.numerator) or Decimal(0) for metric in secondary),
                Decimal(0),
            )
            denominator = sum(
                (_decimal(metric.denominator) or Decimal(0) for metric in secondary),
                Decimal(0),
            )
            secondary_text = f", protected metric {_percent(numerator, denominator)}"
        else:
            secondary_text = ", protected metric not confirmed"
        arm_guardrails_pass[arm.arm_id] = bool(secondary) and all(
            metric.status == "confirmed" and metric.meets_limit is True
            for metric in secondary
        )
        arm_summaries[arm.arm_id] = primary_text + secondary_text

    evidence_lines = []
    for arm in comparison.arms:
        if arm.arm_id in arm_summaries:
            evidence_lines.append(
                f"arm {arm.arm_id} ({', '.join(arm_ads[arm.arm_id])}): "
                f"{arm_summaries[arm.arm_id]}"
            )
    if len(arm_summaries) != 2:
        return None, {}, False
    design_is_consistent = (
        len({arm.assignment_method for arm in comparison.arms}) == 1
        and len({arm.changed_element for arm in comparison.arms}) == 1
        and len({arm.held_fixed for arm in comparison.arms}) == 1
    )
    comparison_supports_baseline = (
        design_is_consistent
        and all(len(arm_ads[arm_id]) == 1 for arm_id in arm_summaries)
        and all(arm_guardrails_pass.get(arm_id, False) for arm_id in arm_summaries)
    )
    return (
        f"Recorded comparison {comparison.comparison_id} observed "
        + "; ".join(evidence_lines)
        + ". Differences are descriptive and do not establish that the changed "
        "creative element caused the outcome.",
        arm_ads,
        comparison_supports_baseline,
    )


def analyze_creative_intelligence(
    request: Mapping[str, str],
    evidence_bundle: EvidenceBundle,
    metrics: CampaignMetricAnalysis | None = None,
) -> CreativeIntelligenceAnalysis:
    """Analyze verified ad, delivery, and video evidence without opening assets.

    Recommendations are test hypotheses, never observed outcomes. Image and video
    files are referenced by catalog metadata only; no visual inspection is performed.
    """
    required = (
        "case_id",
        "campaign_id",
        "as_of",
        "objective",
        "success_event",
        "secondary_metric",
        "secondary_operator",
        "secondary_limit_pct",
    )
    missing = [field for field in required if not request.get(field)]
    if missing:
        raise ValueError(f"Request is missing required fields: {', '.join(missing)}")
    case_id = request["case_id"]
    campaign_id = request["campaign_id"]
    as_of = request["as_of"]
    objective = request["objective"]
    if objective not in {"cost_per_outcome", "max_confirmed_outcomes", "net_value"}:
        raise ValueError(f"Unsupported objective: {objective}")
    if (
        evidence_bundle.case_id != case_id
        or evidence_bundle.campaign_id != campaign_id
        or evidence_bundle.as_of != as_of
    ):
        raise ValueError("Request and evidence bundle must identify the same case")
    if metrics is None:
        metrics = analyze_campaign_metrics(request, evidence_bundle)
    if metrics is not None and (
        metrics.case_id != case_id
        or metrics.campaign_id != campaign_id
        or metrics.as_of != as_of
        or metrics.objective != objective
    ):
        raise ValueError("Request and campaign metrics must identify the same case")

    items = tuple(
        item
        for item in evidence_bundle.evidence
        if item.campaign_id == campaign_id
        or (
            item.source == "dataset/case_scopes.sqlite"
            and item.metric_name == "scope_eligibility"
        )
    )
    scopes = {
        item.scope_id: item
        for item in items
        if item.source == "dataset/case_scopes.sqlite"
        and item.metric_name == "scope_eligibility"
        and item.scope_id is not None
        and item.eligibility_status == "eligible"
        and item.metric_value == "eligible"
    }
    audience_by_scope = {
        scope_id: label
        for scope_id, item in scopes.items()
        if (label := _audience_label(item)) is not None
    }

    ad_items: dict[str, EvidenceItem] = {}
    for item in items:
        if (
            item.source == "dataset/ads.sqlite"
            and item.metric_name == "ad_creative"
            and item.ad_id is not None
            and item.campaign_id == campaign_id
            and item.details.get("ad_source") == "campaign"
        ):
            ad_items[item.ad_id] = item

    issues: list[CreativeIntelligenceIssue] = []
    if not ad_items:
        issues.append(
            CreativeIntelligenceIssue(
                code="campaign_creatives_missing",
                message="No client campaign creative records were found in the evidence bundle.",
            )
        )

    delivery_data_by_ad = {
        ad_id: _delivery_observations(items, ad_id)
        for ad_id in ad_items
    }
    video_data_by_ad = {
        ad_id: _video_observations(items, ad_id)
        for ad_id in ad_items
    }

    comparison_info: dict[str, list[tuple[str, set[str], bool]]] = defaultdict(list)
    comparisons = metrics.comparisons
    for comparison in comparisons:
        design_items = [
            item
            for item in items
            if item.metric_name == "ab_test_design"
            and item.details.get("comparison_id") == comparison.comparison_id
        ]
        summary, arm_ads, supports_baseline = _comparison_summary(
            comparison, objective
        )
        if summary is None:
            issues.append(
                CreativeIntelligenceIssue(
                    code="comparison_performance_unconfirmed",
                    message=(
                        f"Comparison {comparison.comparison_id} lacks confirmed "
                        "primary results for both arms."
                    ),
                    evidence_refs=tuple(sorted(item.evidence_id for item in design_items)),
                )
            )
            continue
        design_refs = {item.evidence_id for item in design_items}
        design_text = next(
            (
                (
                    f" design: {item.details.get('assignment_method', 'not recorded')}; "
                    f"changed element: {item.details.get('changed_element', item.metric_value)!s}; "
                    f"held fixed: {item.details.get('held_fixed', 'not recorded')}."
                )
                for item in design_items
            ),
            "",
        )
        summary += design_text
        for arm_id, arm_ad_ids in arm_ads.items():
            refs_for_arm = {
                item.evidence_id
                for item in design_items
                if item.details.get("arm_id") == arm_id
            }
            for ad_id in arm_ad_ids:
                comparison_info[ad_id].append(
                    (summary, design_refs | refs_for_arm, supports_baseline)
                )

    insights: list[CreativeInsight] = []
    for ad_id, ad_item in sorted(ad_items.items()):
        ad_evidence: list[str] = []
        evidence_refs: set[str] = {ad_item.evidence_id}
        limitations: set[str] = set()
        asset_refs = tuple(
            sorted(
                item.source
                for item in items
                if item.ad_id == ad_id
                and item.metric_name == "creative_asset_metadata"
                and item.campaign_id == campaign_id
            )
        )
        asset_items = [
            item
            for item in items
            if item.ad_id == ad_id
            and item.metric_name == "creative_asset_metadata"
            and item.campaign_id == campaign_id
        ]
        evidence_refs.update(item.evidence_id for item in asset_items)
        if asset_refs:
            extensions = sorted(
                {
                    str(item.metric_value)
                    for item in asset_items
                    if isinstance(item.metric_value, str)
                }
            )
            ad_evidence.append(
                "Catalog references asset(s) "
                + ", ".join(asset_refs)
                + (
                    f" with file type(s) {', '.join(extensions)}; "
                    "asset contents were not visually inspected."
                    if extensions
                    else "; file metadata is unavailable."
                )
            )
            limitations.add(
                "Image/video contents were not visually inspected; asset references and file metadata only."
            )
            if any(item.quality == "unavailable" for item in asset_items):
                limitations.add("At least one referenced media file is unavailable.")
        else:
            ad_evidence.append("No linked image/video asset metadata is available.")
            limitations.add("No inspectable asset metadata is linked to this ad.")

        copy = ad_item.metric_value if isinstance(ad_item.metric_value, str) else None
        cta_value = ad_item.details.get("cta")
        cta = cta_value if isinstance(cta_value, str) else None
        if copy:
            ad_evidence.append(f"Catalog ad copy: {copy}")
        if cta:
            ad_evidence.append(f"Catalog CTA label: {cta}")
        if not copy or not cta:
            limitations.add("Catalog copy or CTA metadata is incomplete.")

        delivery_lines, rates_by_scope, delivery_refs, ad_scope_ids = (
            delivery_data_by_ad[ad_id]
        )
        ad_scope_ids.update(
            delivery.scope_id
            for delivery in metrics.deliveries
            if delivery.ad_id == ad_id and delivery.campaign_id == campaign_id
        )
        ad_evidence.extend(delivery_lines)
        evidence_refs.update(delivery_refs)
        if delivery_lines:
            limitations.add(
                "Impressions, clicks, and interactions are upstream response measures, not the campaign's qualifying outcome."
            )

        video_lines, video_patterns, video_refs = video_data_by_ad[ad_id]
        ad_evidence.extend(video_lines)
        evidence_refs.update(video_refs)

        primary_lines: list[str] = []
        matching_metrics = [
            delivery
            for delivery in metrics.deliveries
            if delivery.ad_id == ad_id and delivery.campaign_id == campaign_id
        ]
        primary_confirmed = any(
            delivery.primary.status == "confirmed" and delivery.primary.value is not None
            for delivery in matching_metrics
        )
        confirmed_primary_and_guardrail = bool(matching_metrics) and all(
            delivery.primary.status == "confirmed"
            and delivery.primary.value is not None
            and delivery.secondary.status == "confirmed"
            and delivery.secondary.meets_limit is True
            for delivery in matching_metrics
        )
        for delivery in matching_metrics:
            delivery_primary_confirmed = (
                delivery.primary.status == "confirmed"
                and delivery.primary.value is not None
            )
            if delivery_primary_confirmed:
                primary_confirmed = True
                primary_lines.append(
                    f"delivery {delivery.delivery_id}: confirmed "
                    f"{delivery.primary.name}={delivery.primary.value} "
                    f"{delivery.primary.unit}."
                )
            else:
                primary_lines.append(
                    f"delivery {delivery.delivery_id}: primary metric "
                    f"{delivery.primary.status} ({delivery.primary.reason or 'no confirmed value'})."
                )
            if (
                delivery.secondary.status == "confirmed"
                and delivery.secondary.meets_limit is not None
            ):
                primary_lines.append(
                    f"delivery {delivery.delivery_id}: protected metric "
                    f"{delivery.secondary.value} {delivery.secondary.unit}, "
                    f"meets limit={delivery.secondary.meets_limit}."
                )
            evidence_refs.update(delivery.primary.evidence_refs)
            evidence_refs.update(delivery.secondary.evidence_refs)
        ad_evidence.extend(primary_lines)
        if not primary_confirmed:
            limitations.add(
                "No confirmed objective metric is available for this ad by the request cutoff."
            )

        comparison_lines = [
            summary for summary, _, _ in comparison_info.get(ad_id, [])
        ]
        for _, refs, _ in comparison_info.get(ad_id, []):
            evidence_refs.update(refs)
        comparison_supports_baseline = any(
            supports_baseline
            for _, _, supports_baseline in comparison_info.get(ad_id, [])
        )
        ad_evidence.extend(comparison_lines)

        peer_rates: list[tuple[str, Decimal]] = []
        for scope_id in rates_by_scope:
            for other_ad in ad_items:
                if other_ad == ad_id:
                    continue
                _, other_rates, _, _ = delivery_data_by_ad[other_ad]
                if scope_id in other_rates:
                    peer_rates.append((scope_id, other_rates[scope_id][0] / other_rates[scope_id][1]))
        relative_pattern: list[str] = []
        for scope_id in sorted({scope for scope, _ in peer_rates}):
            other_values = [value for scope, value in peer_rates if scope == scope_id]
            own = rates_by_scope.get(scope_id)
            if not own or not other_values or own[1] <= 0:
                continue
            evidence_refs.update(
                item.evidence_id
                for item in items
                if item.source == "dataset/delivery_report.sqlite"
                and item.ad_id != ad_id
                and item.scope_id == scope_id
                and item.metric_name in {"impressions", "clicks"}
                and item.quality == "observed"
                and item.details.get("ad_source") == "campaign"
            )
            own_rate = own[0] / own[1]
            comparison_rates = ", ".join(f"{value * 100:.2f}%" for value in sorted(other_values))
            relation = (
                "above"
                if own_rate > max(other_values)
                else "below"
                if own_rate < min(other_values)
                else "within"
            )
            relative_pattern.append(
                f"In eligible scope {scope_id}, this ad's observed CTR "
                f"({_percent(own[0], own[1])}) was {relation} other campaign "
                f"creative observation(s) ({comparison_rates}); this is descriptive, "
                "not evidence that the creative caused the difference."
            )
        evidence_refs.update(
            item.evidence_id
            for item in items
            if item.source == "dataset/case_scopes.sqlite"
            and item.scope_id in ad_scope_ids
        )

        patterns = [*relative_pattern, *video_patterns, *comparison_lines]
        if patterns:
            identified_pattern = " ".join(patterns)
        else:
            identified_pattern = (
                "No comparable creative-performance pattern is established from "
                "the available evidence."
            )
        if not delivery_lines and not video_lines and not primary_lines and not comparison_lines:
            ad_evidence.append(
                "No in-scope delivery or objective-performance metrics are available for this ad."
            )
            limitations.add("Creative performance evidence is missing or insufficient.")

        target_audiences = tuple(
            sorted(
                {
                    audience_by_scope[scope_id]
                    for scope_id in ad_scope_ids
                    if scope_id in audience_by_scope
                }
            )
        )
        evidence_refs.update(
            item.evidence_id
            for item in items
            if item.source == "dataset/case_scopes.sqlite"
            and item.scope_id in ad_scope_ids
        )
        if not target_audiences:
            limitations.add(
                "No verified delivery links this creative to an eligible audience."
            )

        if video_patterns:
            recommendation = (
                "AI-generated test hypothesis: keep this video as the control and "
                "test a shorter opening with the existing CTA introduced earlier. "
                f"Evaluate {request['success_event']} for the {objective} objective "
                f"and protect {request['secondary_metric']}; segment views and CTA "
                "clicks are diagnostic only. "
            )
            reasoning = (
                "The reported video segments show lower later-segment playback "
                "retention. Segment metrics do not reveal what is visually shown, "
                "so the edit is a test suggestion rather than a description of the asset."
            )
            recommendation_type: RecommendationType = "ai_generated_test_hypothesis"
        elif relative_pattern:
            if any(" was below " in pattern for pattern in relative_pattern):
                recommendation = (
                    "AI-generated test hypothesis: keep this ad as a control and "
                    "test one alternative copy or CTA treatment in the same eligible "
                    f"audience; judge it on {request['success_event']} for the "
                    f"{objective} objective and protect {request['secondary_metric']}, "
                    "not CTR alone. "
                )
            else:
                recommendation = (
                    "Keep this ad as a descriptive baseline; do not attribute its "
                    "observed response rate to the creative without a controlled test. "
                    f"Judge variants by {request['success_event']} and "
                    f"{request['secondary_metric']}, not CTR alone. "
                )
            reasoning = (
                "The same-scope delivery records show descriptive CTR differences, "
                "but delivery dates and other factors may differ."
            )
            recommendation_type = (
                "ai_generated_test_hypothesis"
                if any(" was below " in pattern for pattern in relative_pattern)
                else "evidence_based_baseline"
            )
        elif confirmed_primary_and_guardrail:
            recommendation = (
                "Retain this creative as a baseline and, if testing is warranted, "
                "change one copy/CTA element while holding the eligible audience and "
                f"offer fixed; evaluate {request['success_event']} for the "
                f"{objective} objective and protect {request['secondary_metric']}. "
            )
            reasoning = (
                "Settled primary and protected-metric results exist, but without an "
                "isolated comparison they do not establish which creative element "
                "accounts for performance."
            )
            recommendation_type = "ai_generated_test_hypothesis"
        else:
            recommendation = (
                "Do not select a creative winner yet. Keep this ad as a reference and "
                f"collect matched delivery plus settled {request['success_event']} "
                f"and {request['secondary_metric']} evidence; if testing, vary one "
                "creative element at a time."
            )
            reasoning = (
                "The available evidence does not establish a creative-specific "
                "relationship to the campaign objective and guardrail."
            )
            recommendation_type = "evidence_gap"

        audience_note = (
            " Relevant eligible audience(s): " + "; ".join(target_audiences) + "."
            if target_audiences
            else ""
        )
        recommendation = recommendation.strip() + audience_note
        if relative_pattern:
            limitations.add(
                "Cross-ad CTR differences may reflect audience, timing, placement, or other factors; no causal effect is inferred."
            )
        if comparison_lines:
            limitations.add(
                "Comparison-arm differences are reported descriptively; no statistical significance or creative causation is claimed."
            )
        if not ad_evidence:
            ad_evidence.append("No observed creative or performance evidence is available.")

        if confirmed_primary_and_guardrail and comparison_supports_baseline:
            confidence: CreativeConfidence = "moderate"
        elif delivery_lines or video_lines or comparison_lines or primary_confirmed:
            confidence = "low"
        else:
            confidence = "unavailable"
        insights.append(
            CreativeInsight(
                creative_reference=ad_id,
                campaign_id=campaign_id,
                ad_id=ad_id,
                target_audiences=target_audiences,
                asset_references=asset_refs,
                observed_evidence=tuple(ad_evidence),
                identified_pattern=identified_pattern,
                recommendation=recommendation,
                recommendation_type=recommendation_type,
                reasoning=reasoning,
                confidence=confidence,
                limitations=tuple(sorted(limitations)),
                evidence_refs=tuple(sorted(evidence_refs)),
            )
        )

    return CreativeIntelligenceAnalysis(
        case_id=case_id,
        campaign_id=campaign_id,
        as_of=as_of,
        objective=objective,
        insights=tuple(insights),
        issues=tuple(issues),
    )
