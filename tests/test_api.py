import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from meraki.agent import orchestrate_request
from meraki.api import DecisionService, create_app
from meraki.data import load_sample_marketing_requests


_ROOT = Path(__file__).resolve().parents[1]


class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.request = next(
            row
            for row in load_sample_marketing_requests()
            if row["case_id"] == "case_01"
        )

    def setUp(self) -> None:
        self.app = create_app(
            DecisionService(dataset_dir=_ROOT / "dataset")
        )

    def call(
        self,
        method: str,
        path: str,
        payload: object | None = None,
        *,
        content_type: str = "application/json",
    ) -> tuple[int, dict[str, str], dict[str, object]]:
        body = b"" if payload is None else json.dumps(payload).encode("utf-8")
        status_code = 0
        response_headers: list[tuple[str, str]] = []

        def start_response(status: str, headers: list[tuple[str, str]]) -> None:
            nonlocal status_code
            status_code = int(status.split(" ", 1)[0])
            response_headers.extend(headers)

        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "CONTENT_TYPE": content_type,
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
            "wsgi.errors": io.StringIO(),
        }
        response = b"".join(self.app(environ, start_response))
        return (
            status_code,
            dict(response_headers),
            json.loads(response),
        )

    def test_real_engine_submission_and_retrieval_resources(self) -> None:
        request = dict(self.request)
        request["case_id"] = "case_api_integration"
        request["question_reviewed"] = True
        status, headers, created = self.call("POST", "/requests", request)

        self.assertEqual(status, 201)
        self.assertEqual(headers["Location"], "/decisions/case_api_integration")
        self.assertEqual(created["case_id"], "case_api_integration")
        self.assertEqual(
            created["decision"]["reasoning_mode"], "deterministic"
        )

        status, _, retrieved = self.call(
            "GET", "/decisions/case_api_integration"
        )
        self.assertEqual(status, 200)
        self.assertEqual(retrieved["case_id"], "case_api_integration")
        self.assertTrue(retrieved["decision"]["validation"]["passed"])

        for resource in ("evidence", "reasoning", "analysis"):
            with self.subTest(resource=resource):
                status, _, body = self.call(
                    "GET", f"/decisions/case_api_integration/{resource}"
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["case_id"], "case_api_integration")
                if resource == "evidence":
                    self.assertIn("evidence", body)
                    self.assertIn("issues", body)
                elif resource == "reasoning":
                    self.assertIn("statements", body)
                    self.assertIn("validation", body)
                else:
                    self.assertIn("metrics", body)
                    self.assertIn("creative", body)

        duplicate_status, _, duplicate = self.call("POST", "/requests", request)
        self.assertEqual(duplicate_status, 409)
        self.assertEqual(duplicate["error"]["code"], "decision_conflict")

    def test_health_and_missing_dataset_status(self) -> None:
        status, _, body = self.call("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ready")

        with TemporaryDirectory() as directory:
            empty_app = create_app(DecisionService(dataset_dir=directory))
            self.app = empty_app
            status, _, body = self.call("GET", "/health")
        self.assertEqual(status, 503)
        self.assertEqual(body["status"], "degraded")

    def test_transport_and_request_validation_errors(self) -> None:
        status, _, body = self.call(
            "POST", "/requests", self.request, content_type="text/plain"
        )
        self.assertEqual(status, 415)
        self.assertEqual(body["error"]["code"], "unsupported_media_type")

        status, _, body = self.call("POST", "/requests", {})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"]["code"], "invalid_request")
        self.assertTrue(body["error"]["issues"])

        status, _, body = self.call("GET", "/missing")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["code"], "not_found")

        status, headers, body = self.call("PUT", "/requests", self.request)
        self.assertEqual(status, 405)
        self.assertEqual(headers["Allow"], "GET, POST")
        self.assertEqual(body["error"]["code"], "method_not_allowed")

    def test_request_catalog_and_decision_list_use_real_backend_data(self) -> None:
        status, _, catalog = self.call("GET", "/requests")
        self.assertEqual(status, 200)
        self.assertEqual(catalog["count"], 500)
        self.assertEqual(len(catalog["requests"]), 500)
        self.assertEqual(
            len({item["case_id"] for item in catalog["requests"]}),
            500,
        )

        status, _, empty = self.call("GET", "/decisions")
        self.assertEqual(status, 200)
        self.assertEqual(empty, {"count": 0, "decisions": []})

        request = dict(self.request)
        request["case_id"] = "case_api_list"
        status, _, _ = self.call("POST", "/requests", request)
        self.assertEqual(status, 201)
        status, _, decisions = self.call("GET", "/decisions")
        self.assertEqual(status, 200)
        self.assertEqual(decisions["count"], 1)
        self.assertEqual(decisions["decisions"][0]["case_id"], "case_api_list")

    def test_batch_is_atomic_when_a_later_engine_call_fails(self) -> None:
        calls = 0

        def fail_second(request, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError("failure details must not reach the client")
            return orchestrate_request(request, **kwargs)

        service = DecisionService(
            dataset_dir=_ROOT / "dataset",
            orchestrator=fail_second,
        )
        self.app = create_app(service)
        first = dict(self.request)
        first["case_id"] = "case_api_batch_1"
        second = dict(self.request)
        second["case_id"] = "case_api_batch_2"

        status, _, body = self.call(
            "POST", "/requests/batch", {"requests": [first, second]}
        )

        self.assertEqual(status, 500)
        self.assertEqual(body["error"]["code"], "decision_processing_failed")
        self.assertNotIn("failure details", json.dumps(body))
        self.assertIsNone(service.get("case_api_batch_1"))
        self.assertIsNone(service.get("case_api_batch_2"))

    def test_batch_rejects_duplicate_case_ids_before_processing(self) -> None:
        request = dict(self.request)
        status, _, body = self.call(
            "POST", "/requests/batch", {"requests": [request, request]}
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["error"]["code"], "invalid_request")
        self.assertIsNone(self.app.service.get(request["case_id"]))


if __name__ == "__main__":
    unittest.main()
