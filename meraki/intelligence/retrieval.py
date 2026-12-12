"""Deterministic retrieval of request-scoped campaign evidence."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TypeAlias

from meraki.config import DATASET_DIR
from meraki.data.database import connect_readonly, execute_readonly_query
from meraki.data.loader import load_campaign_briefs


MetricValue: TypeAlias = str | int | float | None
Row: TypeAlias = dict[str, object]


@dataclass(frozen=True)
class EvidenceItem:
    """One retrieved fact with its provenance and evidence quality."""

    evidence_id: str
    source: str
    campaign_id: str | None
    ad_id: str | None
    metric_name: str | None
    metric_value: MetricValue
    reporting_period: str | None
    reporting_date: str | None
    eligibility_status: str
    source_reference: str
    quality: str
    scope_id: str | None = None
    details: Mapping[str, object] = field(default_factory=dict)
    delivery_id: str | None = None


@dataclass(frozen=True)
class EvidenceIssue:
    """A missing, incomplete, excluded, or contradictory evidence condition."""

    code: str
    message: str
    source_references: tuple[str, ...] = ()
    severity: str = "warning"


@dataclass(frozen=True)
class EvidenceBundle:
    """All permitted evidence and retrieval diagnostics for one request."""

    case_id: str
    campaign_id: str
    as_of: str
    evidence: tuple[EvidenceItem, ...]
    issues: tuple[EvidenceIssue, ...]


def _reference(database: str, table: str, key: str, value: object) -> str:
    return f"dataset/{database}::{table}.{key}={value}"


def _record_reference(
    database: str, table: str, row: Mapping[str, object], key: str
) -> str:
    if table == "ab_tests":
        value = "/".join(
            str(row[name]) for name in ("comparison_id", "arm_id", "delivery_id")
        )
        return f"dataset/{database}::{table}.{value}"
    value = row.get(key)
    return _reference(database, table, key, value)


def _read_rows(
    dataset_dir: Path,
    database: str,
    query: str,
    parameters: Sequence[object],
    issues: list[EvidenceIssue],
) -> list[Row]:
    path = dataset_dir / database
    try:
        connection = connect_readonly(path)
    except FileNotFoundError:
        issues.append(
            EvidenceIssue(
                code="database_unavailable",
                message=f"Evidence database is missing: {path.name}.",
                source_references=(f"dataset/{path.name}",),
            )
        )
        return []

    try:
        return [
            dict(row)
            for row in execute_readonly_query(connection, query, parameters)
        ]
    finally:
        connection.close()


def _database_rows(
    dataset_dir: Path,
    database: str,
    table: str,
    issues: list[EvidenceIssue],
    where: str = "",
    parameters: Sequence[object] = (),
) -> list[Row]:
    query = f"SELECT * FROM {table}"
    if where:
        query += f" WHERE {where}"
    query += f" ORDER BY rowid"
    return _read_rows(dataset_dir, database, query, parameters, issues)


def _in_clause(values: Sequence[str]) -> str:
    return ",".join("?" for _ in values)


def _eligibility(value: object) -> str:
    if value == 1:
        return "eligible"
    if value == 0:
        return "ineligible"
    return "unknown"


def _quality(value: object, settles_on: object, cutoff: str) -> str:
    if value is None:
        if isinstance(settles_on, str) and settles_on > cutoff:
            return "pending"
        return "incomplete"
    if isinstance(settles_on, str):
        return "settled" if settles_on <= cutoff else "pending"
    return "reported"


def _brief_evidence(
    dataset_dir: Path,
    campaign_id: str,
    evidence: list[EvidenceItem],
    issues: list[EvidenceIssue],
) -> None:
    try:
        briefs = load_campaign_briefs(dataset_dir)
    except FileNotFoundError:
        issues.append(
            EvidenceIssue(
                code="campaign_briefs_unavailable",
                message="Campaign brief directory is missing.",
                source_references=("dataset/campaign_briefs",),
            )
        )
        return

    matches: list[tuple[str, str]] = []
    for brief_name, text in briefs.items():
        match = re.search(
            r"\*\*Campaign ID\*\*\s+`?([A-Za-z0-9_-]+)", text
        )
        if match and match.group(1) == campaign_id:
            matches.append((brief_name, text))

    if not matches:
        issues.append(
            EvidenceIssue(
                code="campaign_brief_missing",
                message=f"No campaign brief declares {campaign_id}.",
                source_references=("dataset/campaign_briefs",),
            )
        )
        return

    if len(matches) > 1:
        issues.append(
            EvidenceIssue(
                code="campaign_brief_conflict",
                message=f"Multiple briefs declare {campaign_id}.",
                source_references=tuple(
                    f"dataset/campaign_briefs/{brief_name}.md"
                    for brief_name, _ in matches
                ),
            )
        )

    for brief_name, text in matches:
        reference = f"dataset/campaign_briefs/{brief_name}.md"
        evidence.append(
            EvidenceItem(
                evidence_id=f"brief:{campaign_id}:{brief_name}",
                source=reference,
                campaign_id=campaign_id,
                ad_id=None,
                metric_name="campaign_brief",
                metric_value=text,
                reporting_period=None,
                reporting_date=None,
                eligibility_status="not_applicable",
                source_reference=reference,
                quality="available",
            )
        )


def _media_paths(raw_path: object) -> list[str]:
    if not isinstance(raw_path, str) or not raw_path.strip():
        return []
    return [line.strip() for line in raw_path.splitlines() if line.strip()]


def _add_ad_evidence(
    dataset_dir: Path,
    ad: Mapping[str, object],
    scope_status: str,
    evidence: list[EvidenceItem],
    issues: list[EvidenceIssue],
    benchmark_only: bool = False,
) -> None:
    ad_id = str(ad["ad_id"])
    campaign_id = str(ad["campaign_id"])
    reference = _reference("ads.sqlite", "ads", "ad_id", ad_id)
    raw_paths = _media_paths(ad.get("media_path"))
    creative_quality = (
        "observed"
        if ad.get("ad_copy") and ad.get("cta")
        else "incomplete"
    )
    quality = "peer_benchmark_only" if benchmark_only else creative_quality
    evidence.append(
        EvidenceItem(
            evidence_id=f"ad:{ad_id}",
            source="dataset/ads.sqlite",
            campaign_id=campaign_id,
            ad_id=ad_id,
            metric_name="ad_creative",
            metric_value=ad.get("ad_copy") if isinstance(ad.get("ad_copy"), str) else None,
            reporting_period=None,
            reporting_date=None,
            eligibility_status=scope_status,
            source_reference=reference,
            quality=quality,
            details={
                "ad_source": ad.get("ad_source"),
                "brand": ad.get("brand"),
                "cta": ad.get("cta"),
                "media_paths": tuple(raw_paths),
                "creative_quality": creative_quality,
            },
        )
    )

    if not ad.get("ad_copy") or not ad.get("cta"):
        issues.append(
            EvidenceIssue(
                code="creative_text_incomplete",
                message=f"Ad copy or CTA is unavailable for {ad_id}.",
                source_references=(reference,),
            )
        )

    if not raw_paths:
        issues.append(
            EvidenceIssue(
                code="creative_asset_unavailable",
                message=f"No media path is supplied for {ad_id}.",
                source_references=(reference,),
            )
        )
        return

    media_root = (dataset_dir / "media").resolve()
    for raw_path in raw_paths:
        asset_path = (dataset_dir / Path(raw_path)).resolve()
        try:
            relative_path = asset_path.relative_to(media_root)
        except ValueError:
            issues.append(
                EvidenceIssue(
                    code="creative_asset_path_invalid",
                    message=f"Media path for {ad_id} is outside dataset/media.",
                    source_references=(reference, raw_path),
                )
            )
            continue

        asset_reference = f"dataset/media/{relative_path.as_posix()}"
        if not asset_path.is_file():
            issues.append(
                EvidenceIssue(
                    code="creative_asset_missing",
                    message=f"Referenced media file is unavailable for {ad_id}.",
                    source_references=(reference, asset_reference),
                )
            )
            evidence.append(
                EvidenceItem(
                    evidence_id=f"asset:{ad_id}:{relative_path.as_posix()}",
                    source=asset_reference,
                    campaign_id=campaign_id,
                    ad_id=ad_id,
                    metric_name="creative_asset_metadata",
                    metric_value=None,
                    reporting_period=None,
                    reporting_date=None,
                    eligibility_status=scope_status,
                    source_reference=asset_reference,
                    quality="unavailable",
                )
            )
            continue

        evidence.append(
            EvidenceItem(
                evidence_id=f"asset:{ad_id}:{relative_path.as_posix()}",
                source=asset_reference,
                campaign_id=campaign_id,
                ad_id=ad_id,
                metric_name="creative_asset_metadata",
                metric_value=asset_path.suffix.lower(),
                reporting_period=None,
                reporting_date=None,
                eligibility_status=scope_status,
                source_reference=asset_reference,
                quality="metadata_only",
                details={"size_bytes": asset_path.stat().st_size},
            )
        )


def _add_report_evidence(
    database: str,
    table: str,
    rows: Sequence[Row],
    key_fields: Sequence[str],
    value_fields: Sequence[str],
    value_field: str,
    cutoff: str,
    delivery_dates: Mapping[str, str],
    campaign_ids: Mapping[str, str],
    ad_ids: Mapping[str, str],
    scope_ids: Mapping[str, str],
    peer_delivery_ids: set[str],
    evidence: list[EvidenceItem],
    issues: list[EvidenceIssue],
) -> None:
    groups: dict[tuple[object, ...], list[Row]] = defaultdict(list)
    future_references: list[str] = []
    for row in rows:
        reference = _record_reference(database, table, row, "report_id")
        reported_on = row.get("reported_on")
        if not isinstance(reported_on, str) or reported_on > cutoff:
            future_references.append(reference)
            continue
        groups[tuple(row[field] for field in key_fields)].append(row)

    if future_references:
        issues.append(
            EvidenceIssue(
                code="future_report_excluded",
                message=f"Excluded {len(future_references)} {table} report(s) after as_of.",
                source_references=tuple(sorted(future_references)),
            )
        )

    for key in sorted(groups, key=lambda group: tuple(str(value) for value in group)):
        snapshots = groups[key]
        latest_date = max(str(row["reported_on"]) for row in snapshots)
        latest = [row for row in snapshots if row["reported_on"] == latest_date]
        earlier = [row for row in snapshots if row["reported_on"] != latest_date]
        if earlier:
            issues.append(
                EvidenceIssue(
                    code="report_snapshots_superseded",
                    message=(
                        f"Selected the latest available {table} snapshot for "
                        f"{key}; earlier snapshots are not added."
                    ),
                    source_references=tuple(
                        sorted(
                            _record_reference(database, table, row, "report_id")
                            for row in snapshots
                        )
                    ),
                )
            )

        signatures = {
            tuple(row.get(field) for field in value_fields) for row in latest
        }
        conflicting = len(signatures) > 1
        if conflicting:
            issues.append(
                EvidenceIssue(
                    code="report_snapshot_conflict",
                    message=f"Latest {table} snapshots disagree for {key}.",
                    source_references=tuple(
                        sorted(
                            _record_reference(database, table, row, "report_id")
                            for row in latest
                        )
                    ),
                    severity="error",
                )
            )

        for row in sorted(
            latest,
            key=lambda item: _record_reference(database, table, item, "report_id"),
        ):
            delivery_id = str(row["delivery_id"])
            reference = _record_reference(database, table, row, "report_id")
            value = row.get(value_field)
            quality = (
                "conflicting"
                if conflicting
                else _quality(value, row.get("settles_on"), cutoff)
            )
            details = {
                field: row.get(field)
                for field in value_fields
                if field != value_field
            }
            details["settles_on"] = row.get("settles_on")
            details["stage"] = row.get("stage")
            report_quality = quality
            if delivery_id in peer_delivery_ids:
                details["report_quality"] = report_quality
                quality = "peer_benchmark_only"
            evidence.append(
                EvidenceItem(
                    evidence_id=f"{table}:{row['report_id']}",
                    source=f"dataset/{database}",
                    campaign_id=campaign_ids.get(delivery_id),
                    ad_id=ad_ids.get(delivery_id),
                    metric_name=str(row.get("event") or row.get("metric")),
                    metric_value=value if isinstance(value, (str, int, float)) else None,
                    reporting_period=delivery_dates.get(delivery_id),
                    reporting_date=str(row["reported_on"]),
                    eligibility_status="eligible",
                    source_reference=reference,
                    quality=quality,
                    scope_id=scope_ids.get(delivery_id),
                    details=details,
                    delivery_id=delivery_id,
                )
            )


def retrieve_evidence(
    request: Mapping[str, str],
    dataset_dir: str | Path | None = None,
) -> EvidenceBundle:
    """Retrieve eligible evidence for one request without opening media contents."""
    required = ("case_id", "campaign_id", "as_of", "success_event", "secondary_metric")
    missing = [field for field in required if not request.get(field)]
    if missing:
        raise ValueError(f"Request is missing required fields: {', '.join(missing)}")

    case_id = request["case_id"]
    campaign_id = request["campaign_id"]
    as_of = request["as_of"]
    try:
        date.fromisoformat(as_of)
    except ValueError as exc:
        raise ValueError(f"Request as_of must be an ISO date: {as_of}") from exc

    root = Path(dataset_dir or DATASET_DIR).expanduser().resolve()
    evidence: list[EvidenceItem] = []
    issues: list[EvidenceIssue] = []
    request_reference = f"request:case_id={case_id}"
    evidence.append(
        EvidenceItem(
            evidence_id=f"request:{case_id}",
            source="request",
            campaign_id=campaign_id,
            ad_id=None,
            metric_name="request",
            metric_value=case_id,
            reporting_period=None,
            reporting_date=as_of,
            eligibility_status="not_applicable",
            source_reference=request_reference,
            quality="available",
            details={
                field: value
                for field, value in request.items()
                if field in {
                    "question", "objective", "success_event", "secondary_metric",
                    "secondary_operator", "secondary_limit_pct", "budget_usd",
                    "decision_deadline",
                }
            },
        )
    )
    _brief_evidence(root, campaign_id, evidence, issues)

    scopes = _database_rows(
        root,
        "case_scopes.sqlite",
        "case_scopes",
        issues,
        "case_id = ?",
        (case_id,),
    )
    if not scopes:
        issues.append(
            EvidenceIssue(
                code="request_scopes_missing",
                message=f"No request-specific scopes exist for {case_id}.",
                source_references=(
                    _reference("case_scopes.sqlite", "case_scopes", "case_id", case_id),
                ),
            )
        )

    scope_statuses: dict[str, str] = {}
    eligible_scopes: list[str] = []
    for scope in scopes:
        scope_id = str(scope["scope_id"])
        status = _eligibility(scope.get("eligible"))
        scope_statuses[scope_id] = status
        evidence.append(
            EvidenceItem(
                evidence_id=f"scope:{scope_id}",
                source="dataset/case_scopes.sqlite",
                campaign_id=campaign_id,
                ad_id=None,
                metric_name="scope_eligibility",
                metric_value=status,
                reporting_period=None,
                reporting_date=as_of,
                eligibility_status=status,
                source_reference=_reference(
                    "case_scopes.sqlite", "case_scopes", "scope_id", scope_id
                ),
                quality=(
                    "incomplete"
                    if status != "ineligible" and scope.get("max_spend_usd") is None
                    else "observed"
                ),
                scope_id=scope_id,
                details={
                    field: scope.get(field)
                    for field in (
                        "country", "region", "audience", "platform", "channel",
                        "device", "os", "language", "age_band", "max_spend_usd",
                    )
                },
            )
        )
        if status == "eligible":
            eligible_scopes.append(scope_id)
        elif status == "unknown":
            issues.append(
                EvidenceIssue(
                    code="scope_eligibility_unknown",
                    message=f"Scope {scope_id} has no affirmative eligibility value.",
                    source_references=(
                        _reference("case_scopes.sqlite", "case_scopes", "scope_id", scope_id),
                    ),
                )
            )
        else:
            issues.append(
                EvidenceIssue(
                    code="ineligible_scope_excluded",
                    message=f"Performance evidence for ineligible scope {scope_id} was excluded.",
                    source_references=(
                        _reference("case_scopes.sqlite", "case_scopes", "scope_id", scope_id),
                    ),
                )
            )
        if status != "ineligible" and scope.get("max_spend_usd") is None:
            issues.append(
                EvidenceIssue(
                    code="scope_cap_unavailable",
                    message=f"Scope {scope_id} has no numeric spend cap.",
                    source_references=(
                        _reference("case_scopes.sqlite", "case_scopes", "scope_id", scope_id),
                    ),
                )
            )
    if scopes and not eligible_scopes:
        issues.append(
            EvidenceIssue(
                code="no_eligible_scopes",
                message=f"No scope for {case_id} is affirmatively eligible.",
                source_references=tuple(
                    _reference(
                        "case_scopes.sqlite", "case_scopes", "scope_id", scope["scope_id"]
                    )
                    for scope in scopes
                ),
            )
        )

    ads = _database_rows(root, "ads.sqlite", "ads", issues)
    ads_by_id = {str(ad["ad_id"]): ad for ad in ads}
    campaign_ads = {
        ad_id: ad
        for ad_id, ad in ads_by_id.items()
        if ad.get("campaign_id") == campaign_id and ad.get("ad_source") == "campaign"
    }
    if not campaign_ads:
        issues.append(
            EvidenceIssue(
                code="campaign_ads_missing",
                message=f"No client campaign ads are listed for {campaign_id}.",
                source_references=(
                    _reference("ads.sqlite", "ads", "campaign_id", campaign_id),
                ),
            )
        )
    for ad in campaign_ads.values():
        _add_ad_evidence(root, ad, "not_applicable", evidence, issues)

    deliveries: list[Row] = []
    if eligible_scopes:
        deliveries = _database_rows(
            root,
            "delivery_report.sqlite",
            "delivery_report",
            issues,
            f"scope_id IN ({_in_clause(eligible_scopes)})",
            eligible_scopes,
        )

    included_deliveries: list[Row] = []
    future_delivery_refs: list[str] = []
    peer_ads_added: set[str] = set()
    for delivery in deliveries:
        delivery_id = str(delivery["delivery_id"])
        if str(delivery["delivery_date"]) > as_of:
            future_delivery_refs.append(
                _reference("delivery_report.sqlite", "delivery_report", "delivery_id", delivery_id)
            )
            continue
        ad_id = str(delivery["ad_id"])
        ad = ads_by_id.get(ad_id)
        if ad is None:
            issues.append(
                EvidenceIssue(
                    code="delivery_ad_missing",
                    message=f"Delivery {delivery_id} refers to an unknown ad.",
                    source_references=(
                        _reference(
                            "delivery_report.sqlite", "delivery_report",
                            "delivery_id", delivery_id
                        ),
                        _reference("ads.sqlite", "ads", "ad_id", ad_id),
                    ),
                )
            )
            continue
        is_campaign_ad = ad_id in campaign_ads
        is_peer = ad.get("ad_source") == "peer"
        if not is_campaign_ad and not is_peer:
            issues.append(
                EvidenceIssue(
                    code="out_of_campaign_ad_excluded",
                    message=f"Non-campaign, non-peer delivery {delivery_id} was excluded.",
                    source_references=(
                        _reference(
                            "delivery_report.sqlite", "delivery_report",
                            "delivery_id", delivery_id
                        ),
                        _reference("ads.sqlite", "ads", "ad_id", ad_id),
                    ),
                )
            )
            continue
        if is_peer and ad_id not in peer_ads_added:
            _add_ad_evidence(
                root,
                ad,
                "not_applicable",
                evidence,
                issues,
                benchmark_only=True,
            )
            peer_ads_added.add(ad_id)
        included_deliveries.append(delivery)

    if future_delivery_refs:
        issues.append(
            EvidenceIssue(
                code="future_delivery_excluded",
                message=(
                    f"Excluded {len(future_delivery_refs)} delivery record(s) "
                    "after as_of."
                ),
                source_references=tuple(sorted(future_delivery_refs)),
            )
        )
    if eligible_scopes and not included_deliveries:
        issues.append(
            EvidenceIssue(
                code="eligible_delivery_missing",
                message="No in-window delivery evidence exists for eligible scopes.",
                source_references=tuple(
                    _reference(
                        "case_scopes.sqlite", "case_scopes", "scope_id", scope_id
                    )
                    for scope_id in sorted(eligible_scopes)
                ),
            )
        )

    delivery_dates: dict[str, str] = {}
    delivery_campaigns: dict[str, str] = {}
    delivery_ads: dict[str, str] = {}
    delivery_scopes: dict[str, str] = {}
    target_delivery_ids: list[str] = []
    peer_delivery_ids: set[str] = set()
    for delivery in included_deliveries:
        delivery_id = str(delivery["delivery_id"])
        ad_id = str(delivery["ad_id"])
        ad = ads_by_id[ad_id]
        delivery_dates[delivery_id] = str(delivery["delivery_date"])
        delivery_campaigns[delivery_id] = str(ad["campaign_id"])
        delivery_ads[delivery_id] = ad_id
        delivery_scopes[delivery_id] = str(delivery["scope_id"])
        if ad_id in campaign_ads:
            target_delivery_ids.append(delivery_id)
        else:
            peer_delivery_ids.add(delivery_id)

        for metric in (
            "impressions", "clicks", "interactions", "video_starts", "spend_usd"
        ):
            value = delivery.get(metric)
            reference = _reference(
                "delivery_report.sqlite", "delivery_report",
                "delivery_id", delivery_id
            )
            metric_quality = "observed" if value is not None else "incomplete"
            is_peer = ad_id not in campaign_ads
            evidence.append(
                EvidenceItem(
                    evidence_id=f"delivery:{delivery_id}:{metric}",
                    source="dataset/delivery_report.sqlite",
                    campaign_id=str(ad["campaign_id"]),
                    ad_id=ad_id,
                    metric_name=metric,
                    metric_value=value if isinstance(value, (int, float)) else None,
                    reporting_period=str(delivery["delivery_date"]),
                    reporting_date=str(delivery["delivery_date"]),
                    eligibility_status="eligible",
                    source_reference=reference,
                    quality="peer_benchmark_only" if is_peer else metric_quality,
                    scope_id=str(delivery["scope_id"]),
                    delivery_id=delivery_id,
                    details={
                        "ad_source": ad.get("ad_source"),
                        "metric_quality": metric_quality,
                    },
                )
            )
            if value is None:
                issues.append(
                    EvidenceIssue(
                        code="delivery_metric_incomplete",
                        message=f"{metric} is unavailable for {delivery_id}.",
                        source_references=(reference,),
                    )
                )

    if included_deliveries:
        delivery_ids = sorted(delivery_dates)
        marks = _in_clause(delivery_ids)
        outcomes = _database_rows(
            root,
            "outcome_reports.sqlite",
            "outcome_reports",
            issues,
            f"delivery_id IN ({marks})",
            delivery_ids,
        )
        secondary = _database_rows(
            root,
            "secondary_reports.sqlite",
            "secondary_reports",
            issues,
            f"delivery_id IN ({marks})",
            delivery_ids,
        )
        ab_tests = _database_rows(
            root,
            "ab_tests.sqlite",
            "ab_tests",
            issues,
            f"delivery_id IN ({marks})",
            delivery_ids,
        )
        video_metrics = _database_rows(
            root,
            "video_segment_metrics.sqlite",
            "video_segment_metrics",
            issues,
            f"delivery_id IN ({marks})",
            delivery_ids,
        )

        _add_report_evidence(
            "outcome_reports.sqlite",
            "outcome_reports",
            outcomes,
            ("delivery_id", "event", "stage"),
            ("count", "settles_on", "measurement_definition"),
            "count",
            as_of,
            delivery_dates,
            delivery_campaigns,
            delivery_ads,
            delivery_scopes,
            peer_delivery_ids,
            evidence,
            issues,
        )
        _add_report_evidence(
            "secondary_reports.sqlite",
            "secondary_reports",
            secondary,
            ("delivery_id", "metric"),
            ("numerator", "denominator", "window_days", "settles_on"),
            "numerator",
            as_of,
            delivery_dates,
            delivery_campaigns,
            delivery_ads,
            delivery_scopes,
            peer_delivery_ids,
            evidence,
            issues,
        )

        qualifying_deliveries: set[str] = set()
        secondary_deliveries: set[str] = set()
        for row in outcomes:
            if (
                str(row["delivery_id"]) in target_delivery_ids
                and row.get("event") == request["success_event"]
                and row.get("stage") == "outcome"
                and isinstance(row.get("reported_on"), str)
                and str(row["reported_on"]) <= as_of
            ):
                qualifying_deliveries.add(str(row["delivery_id"]))
        for row in secondary:
            if (
                str(row["delivery_id"]) in target_delivery_ids
                and row.get("metric") == request["secondary_metric"]
                and isinstance(row.get("reported_on"), str)
                and str(row["reported_on"]) <= as_of
            ):
                secondary_deliveries.add(str(row["delivery_id"]))
        for delivery_id in target_delivery_ids:
            if delivery_id not in qualifying_deliveries:
                issues.append(
                    EvidenceIssue(
                        code="qualifying_outcome_missing",
                        message=(
                            f"No exact outcome-stage report for "
                            f"{request['success_event']} is available for {delivery_id}."
                        ),
                        source_references=(
                            _reference(
                                "delivery_report.sqlite", "delivery_report",
                                "delivery_id", delivery_id
                            ),
                        ),
                    )
                )
            if delivery_id not in secondary_deliveries:
                issues.append(
                    EvidenceIssue(
                        code="secondary_metric_missing",
                        message=(
                            f"No report for {request['secondary_metric']} is "
                            f"available for {delivery_id}."
                        ),
                        source_references=(
                            _reference(
                                "delivery_report.sqlite", "delivery_report",
                                "delivery_id", delivery_id
                            ),
                        ),
                    )
                )

        for row in ab_tests:
            reference = _record_reference(
                "ab_tests.sqlite", "ab_tests", row, "comparison_id"
            )
            reported_on = str(row["reported_on"])
            if reported_on > as_of:
                issues.append(
                    EvidenceIssue(
                        code="future_comparison_excluded",
                        message="Excluded an A/B record reported after as_of.",
                        source_references=(reference,),
                    )
                )
                continue
            delivery_id = str(row["delivery_id"])
            evidence.append(
                EvidenceItem(
                    evidence_id=(
                        f"ab_tests:{row['comparison_id']}:{row['arm_id']}:{delivery_id}"
                    ),
                    source="dataset/ab_tests.sqlite",
                    campaign_id=delivery_campaigns[delivery_id],
                    ad_id=delivery_ads[delivery_id],
                    metric_name="ab_test_design",
                    metric_value=str(row["changed_element"]),
                    reporting_period=delivery_dates[delivery_id],
                    reporting_date=reported_on,
                    eligibility_status="eligible",
                    source_reference=reference,
                    quality=(
                        "peer_benchmark_only"
                        if delivery_id in peer_delivery_ids
                        else "observed"
                    ),
                    scope_id=delivery_scopes[delivery_id],
                    delivery_id=delivery_id,
                    details={
                        "comparison_id": row["comparison_id"],
                        "arm_id": row["arm_id"],
                        "assignment_method": row["assignment_method"],
                        "held_fixed": row["held_fixed"],
                    },
                )
            )

        for row in video_metrics:
            reference = _record_reference(
                "video_segment_metrics.sqlite",
                "video_segment_metrics",
                row,
                "segment_report_id",
            )
            reported_on = str(row["reported_on"])
            if reported_on > as_of:
                issues.append(
                    EvidenceIssue(
                        code="future_video_metric_excluded",
                        message="Excluded a video segment report after as_of.",
                        source_references=(reference,),
                    )
                )
                continue
            delivery_id = str(row["delivery_id"])
            evidence.append(
                EvidenceItem(
                    evidence_id=f"video_segment:{row['segment_report_id']}",
                    source="dataset/video_segment_metrics.sqlite",
                    campaign_id=delivery_campaigns[delivery_id],
                    ad_id=delivery_ads[delivery_id],
                    metric_name="video_segment_engagement",
                    metric_value=(
                        row.get("cta_clicks")
                        if isinstance(row.get("cta_clicks"), (int, float))
                        else None
                    ),
                    reporting_period=delivery_dates[delivery_id],
                    reporting_date=reported_on,
                    eligibility_status="eligible",
                    source_reference=reference,
                    quality=(
                        "peer_benchmark_only"
                        if delivery_id in peer_delivery_ids
                        else (
                            "observed"
                            if row.get("cta_clicks") is not None
                            else "incomplete"
                        )
                    ),
                    scope_id=delivery_scopes[delivery_id],
                    delivery_id=delivery_id,
                    details={
                        "segment_start_ms": row["segment_start_ms"],
                        "segment_end_ms": row["segment_end_ms"],
                        "playbacks_at_start": row["playbacks_at_start"],
                        "playbacks_at_end": row["playbacks_at_end"],
                        "metric_quality": (
                            "observed"
                            if row.get("cta_clicks") is not None
                            else "incomplete"
                        ),
                    },
                )
            )
            if row.get("cta_clicks") is None:
                issues.append(
                    EvidenceIssue(
                        code="video_segment_metric_incomplete",
                        message=f"CTA click count is unavailable for {row['segment_report_id']}.",
                        source_references=(reference,),
                    )
                )

    if eligible_scopes and campaign_ads:
        scope_marks = _in_clause(eligible_scopes)
        ad_ids = sorted(campaign_ads)
        ad_marks = _in_clause(ad_ids)
        limit_rows = _database_rows(
            root,
            "ad_limits.sqlite",
            "ad_limits",
            issues,
            f"scope_id IN ({scope_marks}) AND ad_id IN ({ad_marks})",
            [*eligible_scopes, *ad_ids],
        )
        limit_groups: dict[tuple[str, str], list[Row]] = defaultdict(list)
        for row in limit_rows:
            pair = (str(row["scope_id"]), str(row["ad_id"]))
            if pair[1] in campaign_ads and pair[0] in scope_statuses:
                limit_groups[pair].append(row)

        for scope_id in sorted(eligible_scopes):
            for ad_id in ad_ids:
                pair_rows = [
                    row
                    for row in limit_groups.get((scope_id, ad_id), [])
                    if str(row["reported_on"]) <= as_of
                    and str(row["effective_on"]) <= as_of
                ]
                excluded_rows = [
                    row
                    for row in limit_groups.get((scope_id, ad_id), [])
                    if str(row["reported_on"]) > as_of
                    or str(row["effective_on"]) > as_of
                ]
                if excluded_rows:
                    issues.append(
                        EvidenceIssue(
                            code="future_ad_limit_excluded",
                            message=f"Excluded future limit revision for {scope_id}/{ad_id}.",
                            source_references=tuple(
                                sorted(
                                    _record_reference(
                                        "ad_limits.sqlite", "ad_limits", row, "limit_id"
                                    )
                                    for row in excluded_rows
                                )
                            ),
                        )
                    )
                if not pair_rows:
                    issues.append(
                        EvidenceIssue(
                            code="ad_limit_missing",
                            message=f"No applicable ad limit found for {scope_id}/{ad_id}.",
                            source_references=(
                                _reference(
                                    "ad_limits.sqlite", "ad_limits", "scope_id", scope_id
                                ),
                                _reference("ads.sqlite", "ads", "ad_id", ad_id),
                            ),
                        )
                    )
                    continue
                latest_key = max(
                    (str(row["effective_on"]), str(row["reported_on"]))
                    for row in pair_rows
                )
                latest = [
                    row
                    for row in pair_rows
                    if (str(row["effective_on"]), str(row["reported_on"])) == latest_key
                ]
                superseded = [row for row in pair_rows if row not in latest]
                if superseded:
                    issues.append(
                        EvidenceIssue(
                            code="ad_limit_revisions_superseded",
                            message=(
                                f"Selected the latest applicable ad-limit revision "
                                f"for {scope_id}/{ad_id}."
                            ),
                            source_references=tuple(
                                sorted(
                                    _record_reference(
                                        "ad_limits.sqlite", "ad_limits", row, "limit_id"
                                    )
                                    for row in [*superseded, *latest]
                                )
                            ),
                        )
                    )
                conflicting = len(
                    {
                        (
                            row.get("max_spend_usd"),
                            row.get("remaining_capacity"),
                            row.get("reason"),
                        )
                        for row in latest
                    }
                ) > 1
                if conflicting:
                    issues.append(
                        EvidenceIssue(
                            code="ad_limit_conflict",
                            message=f"Latest ad-limit records disagree for {scope_id}/{ad_id}.",
                            source_references=tuple(
                                sorted(
                                    _record_reference(
                                        "ad_limits.sqlite", "ad_limits", row, "limit_id"
                                    )
                                    for row in latest
                                )
                            ),
                            severity="error",
                        )
                    )
                for row in latest:
                    reference = _record_reference(
                        "ad_limits.sqlite", "ad_limits", row, "limit_id"
                    )
                    for metric in ("max_spend_usd", "remaining_capacity"):
                        evidence.append(
                            EvidenceItem(
                                evidence_id=f"ad_limit:{row['limit_id']}:{metric}",
                                source="dataset/ad_limits.sqlite",
                                campaign_id=campaign_id,
                                ad_id=ad_id,
                                metric_name=metric,
                                metric_value=(
                                    row.get(metric)
                                    if isinstance(row.get(metric), (int, float))
                                    else None
                                ),
                                reporting_period=str(row["effective_on"]),
                                reporting_date=str(row["reported_on"]),
                                eligibility_status="eligible",
                                source_reference=reference,
                                quality=(
                                    "conflicting"
                                    if conflicting
                                    else (
                                        "observed"
                                        if row.get(metric) is not None
                                        else "incomplete"
                                    )
                                ),
                                scope_id=scope_id,
                                details={"reason": row.get("reason")},
                            )
                        )
                        if row.get(metric) is None:
                            issues.append(
                                EvidenceIssue(
                                    code=f"{metric}_unavailable",
                                    message=f"{metric} is unavailable for {scope_id}/{ad_id}.",
                                    source_references=(reference,),
                                )
                            )

    evidence.sort(key=lambda item: (item.source_reference, item.evidence_id))
    issues.sort(key=lambda issue: (issue.code, issue.message, issue.source_references))
    return EvidenceBundle(
        case_id=case_id,
        campaign_id=campaign_id,
        as_of=as_of,
        evidence=tuple(evidence),
        issues=tuple(issues),
    )
