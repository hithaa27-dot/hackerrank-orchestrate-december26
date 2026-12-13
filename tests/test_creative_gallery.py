import io
import json
import unittest
from pathlib import Path

from meraki.api.web import create_web_app


_ROOT = Path(__file__).resolve().parents[1]
_DATASET = _ROOT / "dataset"


class CreativeGalleryAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_web_app(frontend_dir=_ROOT / "frontend")

    def call(
        self,
        method: str,
        path: str,
        query: str = "",
    ) -> tuple[str, dict[str, str], bytes]:
        status = ""
        headers: dict[str, str] = {}

        def start_response(
            response_status: str,
            response_headers: list[tuple[str, str]],
        ) -> None:
            nonlocal status
            status = response_status
            headers.update(response_headers)

        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_LENGTH": "0",
            "wsgi.input": io.BytesIO(),
            "wsgi.errors": io.StringIO(),
        }
        body = b"".join(self.app(environ, start_response))
        return status, headers, body

    def test_catalog_contains_real_client_ads_and_existing_media_only(self) -> None:
        status, _, body = self.call("GET", "/creatives")
        self.assertTrue(status.startswith("200 "))
        catalog = json.loads(body)
        self.assertEqual(catalog["count"], 207)
        self.assertEqual(catalog["valid_asset_ad_count"], 199)
        self.assertEqual(catalog["unavailable_asset_count"], 8)

        creative = next(item for item in catalog["creatives"] if item["ad_id"] == "ad_01")
        self.assertEqual(creative["campaign_id"], "campaign_01")
        self.assertEqual(creative["campaign_name"], "IKEA · Get the free wall-anchoring kit")
        self.assertEqual(len(creative["assets"]), 1)
        self.assertEqual(
            creative["assets"][0]["dataset_reference"],
            "dataset/media/ikea/free-kit-family-context-1336231831609815.jpg",
        )
        self.assertEqual(creative["assets"][0]["format"], "image")
        self.assertIn("Facebook", creative["platforms_observed"])
        self.assertIsNone(creative["performance_context"])

    def test_case_metrics_are_scoped_to_eligible_evidence_and_cutoff(self) -> None:
        status, _, body = self.call("GET", "/creatives", "case_id=case_36")
        self.assertTrue(status.startswith("200 "))
        catalog = json.loads(body)
        self.assertEqual(catalog["performance_context"]["case_id"], "case_36")
        self.assertEqual(catalog["performance_context"]["as_of"], "2026-12-16")
        self.assertEqual(catalog["performance_context"]["objective"], "net_value")

        with_performance = [
            item for item in catalog["creatives"]
            if item["performance_by_delivery"]
        ]
        self.assertTrue(with_performance)
        for creative in with_performance:
            self.assertEqual(creative["campaign_id"], "campaign_02")
            for record in creative["performance_by_delivery"]:
                self.assertLessEqual(record["reporting_period"], "2026-12-16")
                self.assertTrue(record["delivery_id"])
                self.assertIn("impressions", record["delivery_metrics"])
                self.assertIn(record["primary"]["status"], {
                    "confirmed", "pending", "unavailable", "partial_window", "projected",
                })
                self.assertTrue(
                    record["delivery_metric_evidence_refs"]["impressions"].startswith(
                        "dataset/delivery_report.sqlite::"
                    )
                )

    def test_media_route_serves_the_dataset_file_and_blocks_traversal(self) -> None:
        status, headers, body = self.call(
            "GET",
            "/media/ikea/free-kit-family-context-1336231831609815.jpg",
        )
        expected = (
            _DATASET / "media" / "ikea" /
            "free-kit-family-context-1336231831609815.jpg"
        ).read_bytes()
        self.assertTrue(status.startswith("200 "))
        self.assertEqual(headers["Content-Type"], "image/jpeg")
        self.assertEqual(body, expected)

        status, _, _ = self.call("GET", "/media/../README.md")
        self.assertTrue(status.startswith("404 "))

    def test_unknown_case_is_not_replaced_with_unscoped_metrics(self) -> None:
        status, _, body = self.call("GET", "/creatives", "case_id=not_a_case")
        self.assertTrue(status.startswith("404 "))
        self.assertEqual(json.loads(body)["error"]["code"], "not_found")


if __name__ == "__main__":
    unittest.main()
