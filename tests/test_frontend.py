import io
import unittest
from pathlib import Path

from meraki.api.web import create_web_app


_ROOT = Path(__file__).resolve().parents[1]


class FrontendServingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_web_app(frontend_dir=_ROOT / "frontend")

    def call(self, method: str, path: str) -> tuple[str, dict[str, str], bytes]:
        response_status = ""
        response_headers: dict[str, str] = {}

        def start_response(status: str, headers: list[tuple[str, str]]) -> None:
            nonlocal response_status
            response_status = status
            response_headers.update(headers)

        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "CONTENT_LENGTH": "0",
            "wsgi.input": io.BytesIO(),
            "wsgi.errors": io.StringIO(),
        }
        response = b"".join(self.app(environ, start_response))
        return response_status, response_headers, response

    def test_root_and_assets_are_served_with_safe_same_origin_headers(self) -> None:
        status, headers, body = self.call("GET", "/")
        self.assertTrue(status.startswith("200 "))
        self.assertIn(b"merAkI", body)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

        for path, content_type in (
            ("/app.js", "text/javascript; charset=utf-8"),
            ("/styles.css", "text/css; charset=utf-8"),
        ):
            with self.subTest(path=path):
                status, headers, body = self.call("GET", path)
                self.assertTrue(status.startswith("200 "))
                self.assertEqual(headers["Content-Type"], content_type)
                self.assertTrue(body)

    def test_api_routes_are_delegated_and_head_omits_static_body(self) -> None:
        status, headers, body = self.call("GET", "/health")
        self.assertTrue(status.startswith("200 "))
        self.assertIn(b'"service":"meraki"', body)
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")

        status, headers, body = self.call("HEAD", "/styles.css")
        self.assertTrue(status.startswith("200 "))
        self.assertEqual(body, b"")
        self.assertGreater(int(headers["Content-Length"]), 0)


if __name__ == "__main__":
    unittest.main()
