import sqlite3
import tempfile
import unittest
from pathlib import Path

from meraki.config import DATASET_DIR
from meraki.data.loader import load_marketing_requests, load_sample_marketing_requests
from meraki.intelligence import analyze_campaign_metrics, retrieve_evidence


def _create_database(
    root: Path,
    filename: str,
    schema: str,
    rows: list[tuple[object, ...]],
) -> None:
    with sqlite3.connect(root / filename) as connection:
        connection.execute(schema)
        if rows:
            table = filename.removesuffix(".sqlite")
            columns = {
                "case_scopes": (
                    "scope_id,case_id,country,region,audience,platform,channel,device,"
                    "os,language,age_band,eligible,max_spend_usd"
                ),
                "ads": "ad_id,campaign_id,ad_copy,cta,media_path,ad_source,brand",
                "delivery_report": (
                    "delivery_id,scope_id,delivery_date,impressions,clicks,"
                    "interactions,video_starts,spend_usd,ad_id"
                ),
                "outcome_reports": (
                    "report_id,delivery_id,event,stage,count,reported_on,settles_on,"
                    "measurement_definition"
                ),
                "secondary_reports": (
                    "report_id,delivery_id,metric,numerator,denominator,window_days,"
                    "reported_on,settles_on"
                ),
                "ad_limits": (
                    "limit_id,scope_id,ad_id,max_spend_usd,remaining_capacity,"
                    "effective_on,reported_on,reason"
                ),
                "ab_tests": (
                    "comparison_id,arm_id,delivery_id,assignment_method,"
                    "changed_element,held_fixed,reported_on"
                ),
                "video_segment_metrics": (
                    "segment_report_id,delivery_id,segment_start_ms,segment_end_ms,"
                    "playbacks_at_start,playbacks_at_end,cta_clicks,reported_on"
                ),
            }[table]
            placeholders = ",".join("?" for _ in rows[0])
            connection.executemany(
                f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
                rows,
            )


def _make_dataset(root: Path) -> None:
    (root / "campaign_briefs").mkdir()
    (root / "media").mkdir()
    (root / "campaign_briefs" / "test.md").write_text(
        "# Test\n- **Campaign ID** `campaign_test`\n", encoding="utf-8"
    )
    (root / "media" / "creative.png").write_bytes(b"test-media")

    schemas_and_rows = {
        "case_scopes.sqlite": (
            "CREATE TABLE case_scopes (scope_id TEXT,case_id TEXT,country TEXT,"
            "region TEXT,audience TEXT,platform TEXT,channel TEXT,device TEXT,os TEXT,"
            "language TEXT,age_band TEXT,eligible INTEGER,max_spend_usd REAL)",
            [
                ("scope_ok", "case_test", "US", "CA", "testers", "mobile", "paid",
                 "phone", "ios", "en", "18+", 1, 80.0),
                ("scope_no", "case_test", "US", "CA", "other", "mobile", "paid",
                 "phone", "ios", "en", "18+", 0, 100.0),
                ("scope_unknown", "case_test", "US", "CA", "unknown", "mobile", "paid",
                 "phone", "ios", "en", "18+", None, None),
            ],
        ),
        "ads.sqlite": (
            "CREATE TABLE ads (ad_id TEXT,campaign_id TEXT,ad_copy TEXT,cta TEXT,"
            "media_path TEXT,ad_source TEXT,brand TEXT)",
            [
                ("ad_test", "campaign_test", "Client copy", "Shop", "media/creative.png",
                 "campaign", "Test"),
                ("ad_peer", "campaign_other", "Peer copy", "Learn", "", "peer", "Other"),
                ("ad_other", "campaign_other", "Other copy", "Visit", "", "campaign", "Other"),
            ],
        ),
        "delivery_report.sqlite": (
            "CREATE TABLE delivery_report (delivery_id TEXT,scope_id TEXT,"
            "delivery_date TEXT,impressions INTEGER,clicks INTEGER,interactions INTEGER,"
            "video_starts INTEGER,spend_usd REAL,ad_id TEXT)",
            [
                ("delivery_ok", "scope_ok", "2026-06-01", 100, 8, None, 10, 10.0, "ad_test"),
                ("delivery_bad_scope", "scope_no", "2026-06-01", 200, 12, 14, 20, 20.0, "ad_test"),
                ("delivery_unknown_scope", "scope_unknown", "2026-06-01", 150, 10, 11, 18, 12.0, "ad_test"),
                ("delivery_peer", "scope_ok", "2026-06-02", 90, 7, 9, 15, 5.0, "ad_peer"),
                ("delivery_other", "scope_ok", "2026-06-01", 80, 5, 6, 8, 7.0, "ad_other"),
                ("delivery_future", "scope_ok", "2026-06-06", 70, 4, 5, 7, 6.0, "ad_test"),
            ],
        ),
        "outcome_reports.sqlite": (
            "CREATE TABLE outcome_reports (report_id TEXT,delivery_id TEXT,event TEXT,"
            "stage TEXT,count INTEGER,reported_on TEXT,settles_on TEXT,"
            "measurement_definition TEXT)",
            [
                ("outcome_old", "delivery_ok", "signup", "outcome", 3, "2026-06-02",
                 None, "Earlier snapshot"),
                ("outcome_new_a", "delivery_ok", "signup", "outcome", 4, "2026-06-04",
                 None, "Latest snapshot"),
                ("outcome_new_b", "delivery_ok", "signup", "outcome", 5, "2026-06-04",
                 None, "Conflicting latest snapshot"),
                ("outcome_funnel", "delivery_ok", "signup", "funnel", 100, "2026-06-04",
                 None, "Funnel only"),
                ("outcome_future", "delivery_ok", "signup", "outcome", 99, "2026-06-06",
                 None, "Future report"),
                ("outcome_peer", "delivery_peer", "signup", "outcome", 7, "2026-06-04",
                 None, "Peer benchmark"),
            ],
        ),
        "secondary_reports.sqlite": (
            "CREATE TABLE secondary_reports (report_id TEXT,delivery_id TEXT,metric TEXT,"
            "numerator INTEGER,denominator INTEGER,window_days INTEGER,reported_on TEXT,"
            "settles_on TEXT)",
            [
                ("secondary_old", "delivery_ok", "uninstall", 1, 20, 7, "2026-06-02", None),
                ("secondary_pending", "delivery_ok", "uninstall", None, 20, 7,
                 "2026-06-04", "2026-06-08"),
            ],
        ),
        "ad_limits.sqlite": (
            "CREATE TABLE ad_limits (limit_id TEXT,scope_id TEXT,ad_id TEXT,"
            "max_spend_usd REAL,remaining_capacity INTEGER,effective_on TEXT,"
            "reported_on TEXT,reason TEXT)",
            [
                ("limit_old", "scope_ok", "ad_test", 50.0, None, "2026-06-01",
                 "2026-06-01", "Old"),
                ("limit_current", "scope_ok", "ad_test", 20.0, None, "2026-06-03",
                 "2026-06-03", "Current"),
                ("limit_current_conflict", "scope_ok", "ad_test", 25.0, None,
                 "2026-06-03", "2026-06-03", "Conflicting current approval"),
                ("limit_future", "scope_ok", "ad_test", 0.0, None, "2026-06-06",
                 "2026-06-06", "Future"),
                ("limit_ineligible", "scope_no", "ad_test", 0.0, None, "2026-06-01",
                 "2026-06-01", "Ineligible scope"),
            ],
        ),
        "ab_tests.sqlite": (
            "CREATE TABLE ab_tests (comparison_id TEXT,arm_id TEXT,delivery_id TEXT,"
            "assignment_method TEXT,changed_element TEXT,held_fixed TEXT,reported_on TEXT)",
            [
                ("comparison_ok", "arm_a", "delivery_ok", "random", "opening", "audience",
                 "2026-06-04"),
                ("comparison_future", "arm_b", "delivery_ok", "random", "offer", "audience",
                 "2026-06-06"),
            ],
        ),
        "video_segment_metrics.sqlite": (
            "CREATE TABLE video_segment_metrics (segment_report_id TEXT,delivery_id TEXT,"
            "segment_start_ms INTEGER,segment_end_ms INTEGER,playbacks_at_start INTEGER,"
            "playbacks_at_end INTEGER,cta_clicks INTEGER,reported_on TEXT)",
            [
                ("video_ok", "delivery_ok", 0, 3000, 100, 50, 2, "2026-06-04"),
                ("video_future", "delivery_ok", 3000, 6000, 50, 25, 1, "2026-06-06"),
            ],
        ),
    }
    for filename, (schema, rows) in schemas_and_rows.items():
        _create_database(root, filename, schema, rows)


class EvidenceRetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary_directory = tempfile.TemporaryDirectory()
        cls.dataset_dir = Path(cls.temporary_directory.name)
        _make_dataset(cls.dataset_dir)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary_directory.cleanup()

    def setUp(self) -> None:
        self.request = {
            "case_id": "case_test",
            "campaign_id": "campaign_test",
            "as_of": "2026-06-05",
            "objective": "cost_per_outcome",
            "success_event": "signup",
            "secondary_metric": "uninstall",
        }

    def test_scope_and_campaign_filtering_and_cutoff(self) -> None:
        bundle = retrieve_evidence(self.request, self.dataset_dir)
        delivery_ids = {
            item.evidence_id.split(":")[1]
            for item in bundle.evidence
            if item.evidence_id.startswith("delivery:")
        }
        self.assertIn("delivery_ok", delivery_ids)
        self.assertIn("delivery_peer", delivery_ids)
        self.assertNotIn("delivery_bad_scope", delivery_ids)
        self.assertNotIn("delivery_unknown_scope", delivery_ids)
        self.assertNotIn("delivery_other", delivery_ids)
        self.assertNotIn("delivery_future", delivery_ids)

        future_issue_refs = {
            ref for issue in bundle.issues for ref in issue.source_references
        }
        self.assertTrue(
            any("delivery_future" in reference for reference in future_issue_refs)
        )
        self.assertTrue(
            any(issue.code == "future_report_excluded" for issue in bundle.issues)
        )
        self.assertTrue(
            any(issue.code == "future_comparison_excluded" for issue in bundle.issues)
        )
        self.assertTrue(
            any(issue.code == "future_video_metric_excluded" for issue in bundle.issues)
        )
        self.assertTrue(
            any(issue.code == "scope_eligibility_unknown" for issue in bundle.issues)
        )
        for item in bundle.evidence:
            if item.reporting_date:
                self.assertLessEqual(item.reporting_date, bundle.as_of)

    def test_latest_conflicts_and_pending_evidence_are_preserved(self) -> None:
        bundle = retrieve_evidence(self.request, self.dataset_dir)
        outcome_items = [
            item for item in bundle.evidence
            if item.ad_id == "ad_test"
            and item.metric_name == "signup"
            and item.details.get("stage") == "outcome"
        ]
        self.assertEqual({item.metric_value for item in outcome_items}, {4, 5})
        self.assertTrue(all(item.quality == "conflicting" for item in outcome_items))
        self.assertFalse(any("outcome_old" in item.evidence_id for item in bundle.evidence))

        pending = [
            item for item in bundle.evidence
            if item.metric_name == "uninstall"
        ]
        self.assertEqual(len(pending), 1)
        self.assertIsNone(pending[0].metric_value)
        self.assertEqual(pending[0].quality, "pending")
        self.assertTrue(
            any(issue.code == "report_snapshot_conflict" for issue in bundle.issues)
        )
        self.assertTrue(
            any(issue.code == "report_snapshots_superseded" for issue in bundle.issues)
        )

    def test_limits_media_metadata_and_peer_quality(self) -> None:
        bundle = retrieve_evidence(self.request, self.dataset_dir)
        limits = [
            item for item in bundle.evidence
            if item.metric_name == "max_spend_usd"
        ]
        self.assertEqual({item.metric_value for item in limits}, {20.0, 25.0})
        self.assertTrue(all(item.quality == "conflicting" for item in limits))
        self.assertTrue(
            any(issue.code == "ad_limit_conflict" for issue in bundle.issues)
        )
        self.assertTrue(
            any(issue.code == "future_ad_limit_excluded" for issue in bundle.issues)
        )
        media = [
            item for item in bundle.evidence
            if item.metric_name == "creative_asset_metadata"
        ]
        self.assertEqual(len(media), 1)
        self.assertEqual(media[0].metric_value, ".png")
        self.assertEqual(media[0].details["size_bytes"], len(b"test-media"))
        self.assertNotIn("bytes", media[0].details)
        peer_items = [
            item for item in bundle.evidence
            if item.ad_id == "ad_peer" and item.metric_name != "scope_eligibility"
        ]
        self.assertTrue(peer_items)
        self.assertTrue(
            all(item.quality == "peer_benchmark_only" for item in peer_items)
        )

    def test_delivery_ids_are_preserved_on_linked_evidence(self) -> None:
        bundle = retrieve_evidence(self.request, self.dataset_dir)
        evidence_by_id = {item.evidence_id: item for item in bundle.evidence}
        linked_evidence_ids = (
            "delivery:delivery_ok:spend_usd",
            "outcome_reports:outcome_new_a",
            "secondary_reports:secondary_pending",
            "ab_tests:comparison_ok:arm_a:delivery_ok",
            "video_segment:video_ok",
        )

        for evidence_id in linked_evidence_ids:
            with self.subTest(evidence_id=evidence_id):
                self.assertEqual(evidence_by_id[evidence_id].delivery_id, "delivery_ok")

    def test_missing_scope_and_invalid_request_are_explicit(self) -> None:
        missing_case = dict(self.request, case_id="not_a_case")
        bundle = retrieve_evidence(missing_case, self.dataset_dir)
        self.assertTrue(
            any(issue.code == "request_scopes_missing" for issue in bundle.issues)
        )
        missing_metrics = dict(
            self.request,
            success_event="missing_event",
            secondary_metric="missing_metric",
        )
        missing_bundle = retrieve_evidence(missing_metrics, self.dataset_dir)
        self.assertTrue(
            any(
                issue.code == "qualifying_outcome_missing"
                for issue in missing_bundle.issues
            )
        )
        self.assertTrue(
            any(
                issue.code == "secondary_metric_missing"
                for issue in missing_bundle.issues
            )
        )
        with self.assertRaisesRegex(ValueError, "as_of"):
            retrieve_evidence(dict(self.request, as_of="not-a-date"), self.dataset_dir)
        with self.assertRaisesRegex(ValueError, "success_event"):
            retrieve_evidence(
                {key: value for key, value in self.request.items() if key != "success_event"},
                self.dataset_dir,
            )


class SuppliedDatasetRetrievalTests(unittest.TestCase):
    def test_multiple_request_objectives_and_scopes(self) -> None:
        requests = {
            request["case_id"]: request
            for request in (
                load_marketing_requests() + load_sample_marketing_requests()
            )
        }
        expected = {
            "case_01": ("campaign_03", "cost_per_outcome"),
            "case_03": ("campaign_02", "max_confirmed_outcomes"),
            "case_36": ("campaign_02", "net_value"),
        }
        for case_id, (campaign_id, objective) in expected.items():
            with self.subTest(case_id=case_id):
                request = requests[case_id]
                bundle = retrieve_evidence(request, DATASET_DIR)
                self.assertEqual(bundle.campaign_id, campaign_id)
                analysis = analyze_campaign_metrics(request, bundle)
                self.assertEqual(analysis.objective, objective)
                self.assertTrue(analysis.deliveries)
                self.assertTrue(
                    all(delivery.delivery_id for delivery in analysis.deliveries)
                )
                request_item = next(
                    item for item in bundle.evidence
                    if item.evidence_id == f"request:{case_id}"
                )
                self.assertEqual(request_item.details["objective"], objective)
                eligible_scopes = {
                    item.scope_id for item in bundle.evidence
                    if item.metric_name == "scope_eligibility"
                    and item.eligibility_status == "eligible"
                }
                for item in bundle.evidence:
                    if item.source.endswith("delivery_report.sqlite"):
                        self.assertIn(item.scope_id, eligible_scopes)
                    self.assertTrue(item.source_reference)


if __name__ == "__main__":
    unittest.main()
