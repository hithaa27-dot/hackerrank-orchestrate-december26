"""Dataset-backed creative catalog and request-scoped performance evidence."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import quote

from meraki.config import DATASET_DIR
from meraki.data import (
    connect_readonly,
    execute_readonly_query,
    load_campaign_briefs,
    load_marketing_requests,
)
from meraki.intelligence import analyze_campaign_metrics, retrieve_evidence


_CAMPAIGN_ID = re.compile(r"\*\*Campaign ID\*\*\s+`?([A-Za-z0-9_-]+)")
_SUPPORTED_MEDIA = {
    ".gif": ("image", "image/gif"),
    ".jpeg": ("image", "image/jpeg"),
    ".jpg": ("image", "image/jpeg"),
    ".png": ("image", "image/png"),
    ".webm": ("video", "video/webm"),
    ".webp": ("image", "image/webp"),
    ".mp4": ("video", "video/mp4"),
    ".mov": ("video", "video/quicktime"),
}
_AD_QUERY = (
    "SELECT ad_id, campaign_id, ad_copy, cta, media_path, ad_source, brand "
    "FROM ads WHERE ad_source = ? ORDER BY campaign_id, ad_id"
)
_DELIVERY_QUERY = (
    "SELECT DISTINCT ad_id, scope_id FROM delivery_report "
    "ORDER BY ad_id, scope_id"
)
_SCOPE_QUERY = "SELECT scope_id, platform FROM case_scopes ORDER BY scope_id"


def _read_rows(dataset_dir: Path, database: str, query: str, parameters: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    connection = connect_readonly(dataset_dir / database)
    try:
        return [
            dict(row)
            for row in execute_readonly_query(connection, query, parameters)
        ]
    finally:
        connection.close()


def _campaign_names(dataset_dir: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for brief_name, content in load_campaign_briefs(dataset_dir).items():
        match = _CAMPAIGN_ID.search(content)
        heading = re.search(r"^#\s+(.+?)\s*$", content, re.MULTILINE)
        if match and heading:
            campaign_id = match.group(1)
            campaign_name = heading.group(1).strip()
            if campaign_id in result and result[campaign_id] != campaign_name:
                raise ValueError(
                    f"Campaign {campaign_id} has conflicting brief names."
                )
            result[campaign_id] = campaign_name
    return result


def _assets_for_ad(
    dataset_dir: Path,
    ad_id: str,
    raw_media_path: object,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    media_root = (dataset_dir / "media").resolve()
    assets: list[dict[str, Any]] = []
    unavailable: list[dict[str, str]] = []
    if not isinstance(raw_media_path, str) or not raw_media_path.strip():
        return assets, [{"ad_id": ad_id, "reason": "No media path is recorded."}]

    for raw_path in raw_media_path.splitlines():
        raw_path = raw_path.strip()
        if not raw_path:
            continue
        try:
            file_path = (dataset_dir / raw_path).resolve()
            file_path.relative_to(media_root)
        except (OSError, ValueError):
            unavailable.append(
                {"ad_id": ad_id, "reason": "Media path is outside dataset/media."}
            )
            continue

        extension = file_path.suffix.lower()
        media_type = _SUPPORTED_MEDIA.get(extension)
        if media_type is None:
            unavailable.append(
                {"ad_id": ad_id, "reason": "Media format is not supported."}
            )
            continue
        if not file_path.is_file():
            unavailable.append(
                {"ad_id": ad_id, "reason": "Referenced media file is unavailable."}
            )
            continue

        relative_path = file_path.relative_to(media_root).as_posix()
        assets.append(
            {
                "dataset_reference": f"dataset/media/{relative_path}",
                "asset_url": f"/media/{quote(relative_path, safe='/')}",
                "format": media_type[0],
                "mime_type": media_type[1],
                "size_bytes": file_path.stat().st_size,
            }
        )
    return assets, unavailable


def _metric_payload(metric: Any) -> dict[str, Any]:
    return asdict(metric)


def _request_performance(
    dataset_dir: Path,
    case_id: str,
) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    requests = load_marketing_requests(dataset_dir)
    request = next(
        (item for item in requests if item["case_id"] == case_id),
        None,
    )
    if request is None:
        raise KeyError(case_id)

    bundle = retrieve_evidence(request, dataset_dir=dataset_dir)
    analysis = analyze_campaign_metrics(request, bundle)
    delivery_evidence: dict[str, dict[str, Any]] = defaultdict(dict)
    for item in bundle.evidence:
        if (
            item.source != "dataset/delivery_report.sqlite"
            or item.delivery_id is None
            or item.ad_id is None
            or item.campaign_id != request["campaign_id"]
            or item.quality != "observed"
        ):
            continue
        delivery_evidence[item.delivery_id][item.metric_name or ""] = item

    platforms = {
        item.scope_id: item.details.get("platform")
        for item in bundle.evidence
        if item.source == "dataset/case_scopes.sqlite"
        and item.metric_name == "scope_eligibility"
        and item.eligibility_status == "eligible"
        and item.scope_id
    }
    records: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for delivery in analysis.deliveries:
        raw = delivery_evidence.get(delivery.delivery_id, {})
        raw_metrics = {
            metric: raw[metric].metric_value if metric in raw else None
            for metric in ("impressions", "clicks", "interactions", "spend_usd")
        }
        source_refs = {
            metric: raw[metric].source_reference
            for metric in ("impressions", "clicks", "interactions", "spend_usd")
            if metric in raw
        }
        records[delivery.ad_id].append(
            {
                "delivery_id": delivery.delivery_id,
                "scope_id": delivery.scope_id,
                "platform": platforms.get(delivery.scope_id),
                "reporting_period": delivery.reporting_period,
                "delivery_metrics": raw_metrics,
                "delivery_metric_evidence_refs": source_refs,
                "primary": _metric_payload(delivery.primary),
                "qualifying_outcomes": _metric_payload(
                    delivery.qualifying_outcomes
                ),
                "secondary": _metric_payload(delivery.secondary),
                "spend_usd": delivery.spend_usd,
                "spend_evidence_refs": list(delivery.spend_evidence_refs),
            }
        )
    context = {
        "case_id": case_id,
        "campaign_id": request["campaign_id"],
        "objective": request["objective"],
        "success_event": request["success_event"],
        "secondary_metric": request["secondary_metric"],
        "as_of": request["as_of"],
    }
    return context, records


def load_creative_catalog(
    dataset_dir: str | Path | None = None,
    *,
    case_id: str | None = None,
) -> dict[str, Any]:
    """Return verified client creatives, assets, and optional case-scoped metrics."""
    root = (
        DATASET_DIR.resolve()
        if dataset_dir is None
        else Path(dataset_dir).expanduser().resolve()
    )
    ads = _read_rows(root, "ads.sqlite", _AD_QUERY, ("campaign",))
    platform_rows = _read_rows(root, "delivery_report.sqlite", _DELIVERY_QUERY)
    scope_rows = _read_rows(root, "case_scopes.sqlite", _SCOPE_QUERY)
    platform_by_scope = {
        row["scope_id"]: row["platform"]
        for row in scope_rows
        if isinstance(row.get("scope_id"), str)
    }
    platforms_by_ad: dict[str, set[str]] = defaultdict(set)
    for row in platform_rows:
        platform = platform_by_scope.get(row["scope_id"])
        if isinstance(platform, str) and platform:
            platforms_by_ad[str(row["ad_id"])].add(platform)

    campaign_names = _campaign_names(root)
    context: dict[str, Any] | None = None
    performance: dict[str, list[dict[str, Any]]] = {}
    if case_id is not None:
        context, scoped_records = _request_performance(root, case_id)
        performance = scoped_records

    creatives: list[dict[str, Any]] = []
    unavailable_assets: list[dict[str, str]] = []
    for ad in ads:
        ad_id = str(ad["ad_id"])
        campaign_id = str(ad["campaign_id"])
        assets, unavailable = _assets_for_ad(
            root,
            ad_id,
            ad.get("media_path"),
        )
        unavailable_assets.extend(unavailable)
        records = performance.get(ad_id, [])
        dates = sorted(
            record["reporting_period"]
            for record in records
            if record.get("reporting_period")
        )
        creatives.append(
            {
                "ad_id": ad_id,
                "campaign_id": campaign_id,
                "campaign_name": campaign_names.get(campaign_id),
                "brand": ad.get("brand"),
                "ad_copy": ad.get("ad_copy"),
                "cta": ad.get("cta"),
                "assets": assets,
                "platforms_observed": sorted(platforms_by_ad.get(ad_id, set())),
                "ad_evidence_ref": f"dataset/ads.sqlite::ads.ad_id={ad_id}",
                "performance_context": (
                    context
                    if context and context["campaign_id"] == campaign_id
                    else None
                ),
                "performance_by_delivery": records,
                "performance_period": (
                    {"from": dates[0], "to": dates[-1]} if dates else None
                ),
            }
        )

    return {
        "count": len(creatives),
        "valid_asset_ad_count": sum(bool(item["assets"]) for item in creatives),
        "unavailable_asset_count": len(unavailable_assets),
        "performance_context": context,
        "creatives": creatives,
        "unavailable_assets": unavailable_assets,
    }
