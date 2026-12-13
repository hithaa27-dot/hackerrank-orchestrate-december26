"""Same-origin static frontend wrapper for the merAkI API."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from meraki.api.app import MerakiAPI, create_app
from meraki.api.service import DecisionService
from meraki.config import DATASET_DIR


_FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
_STATIC_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}
_MEDIA_TYPES = {
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webm": "video/webm",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
}
_SECURITY_HEADERS = (
    (
        "Content-Security-Policy",
        "default-src 'self'; connect-src 'self'; style-src 'self'; "
        "script-src 'self'; img-src 'self' data:; base-uri 'self'; "
        "form-action 'self'; frame-ancestors 'none'",
    ),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
)


class FrontendApplication:
    """Serve the frontend and delegate every non-asset path to the API."""

    def __init__(
        self,
        api: MerakiAPI,
        frontend_dir: str | Path = _FRONTEND_DIR,
    ) -> None:
        self.api = api
        self.frontend_dir = Path(frontend_dir).expanduser().resolve()

    def __call__(
        self,
        environ: Mapping[str, Any],
        start_response: Callable[[str, list[tuple[str, str]]], Any],
    ) -> list[bytes]:
        path = str(environ.get("PATH_INFO", "/"))
        method = str(environ.get("REQUEST_METHOD", "GET")).upper()
        if path.startswith("/media/") and method in {"GET", "HEAD"}:
            relative = unquote(path[len("/media/") :])
            dataset_dir = self.api.service.dataset_dir or DATASET_DIR
            media_root = (dataset_dir / "media").resolve()
            try:
                media_path = (media_root / relative).resolve()
                media_path.relative_to(media_root)
            except (OSError, ValueError):
                return self.api(environ, start_response)
            content_type = _MEDIA_TYPES.get(media_path.suffix.lower())
            if content_type and media_path.is_file():
                content = media_path.read_bytes()
                headers = [
                    ("Content-Type", content_type),
                    ("Content-Length", str(len(content))),
                    ("Cache-Control", "public, max-age=3600"),
                    ("X-Content-Type-Options", "nosniff"),
                    ("Content-Disposition", "inline"),
                ]
                start_response("200 OK", headers)
                return [b"" if method == "HEAD" else content]
            return self.api(environ, start_response)

        asset = _STATIC_ASSETS.get(path)
        if asset is None or method not in {"GET", "HEAD"}:
            return self.api(environ, start_response)

        filename, content_type = asset
        content = (self.frontend_dir / filename).read_bytes()
        headers = [
            ("Content-Type", content_type),
            ("Content-Length", str(len(content))),
            ("Cache-Control", "no-cache"),
            *_SECURITY_HEADERS,
        ]
        start_response("200 OK", headers)
        return [b"" if method == "HEAD" else content]


def create_web_app(
    service: DecisionService | None = None,
    frontend_dir: str | Path = _FRONTEND_DIR,
) -> FrontendApplication:
    """Create the same-origin frontend and backend WSGI application."""
    return FrontendApplication(create_app(service), frontend_dir)
