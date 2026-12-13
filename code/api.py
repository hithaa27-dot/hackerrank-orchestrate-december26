"""Run the merAkI WSGI API using the Python standard library."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from wsgiref.simple_server import WSGIServer, WSGIRequestHandler, make_server

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from meraki.api.web import create_web_app


class _SafeRequestHandler(WSGIRequestHandler):
    def log_message(self, _format: str, *_args: object) -> None:
        status = next(
            (
                value
                for value in _args
                if isinstance(value, int)
                and not isinstance(value, bool)
                and 100 <= value <= 599
            ),
            None,
        )
        event = "http_server_request_completed" if _format else "http_server_event"
        logging.getLogger("meraki.api.server").info(
            "%s status=%s",
            event,
            status if status is not None else "unknown",
        )


def main() -> None:
    host = os.environ.get("MERAKI_API_HOST", "127.0.0.1")
    try:
        port = int(os.environ.get("MERAKI_API_PORT", "8000"))
    except ValueError as exc:
        raise ValueError("MERAKI_API_PORT must be an integer") from exc
    if not 0 <= port <= 65535:
        raise ValueError("MERAKI_API_PORT must be between 0 and 65535")

    logging.basicConfig(
        level=os.environ.get("MERAKI_API_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    with make_server(
        host,
        port,
        create_web_app(),
        server_class=WSGIServer,
        handler_class=_SafeRequestHandler,
    ) as server:
        logging.getLogger("meraki.api.server").info(
            "meraki_api_listening host=%s port=%d", host, server.server_port
        )
        server.serve_forever()


if __name__ == "__main__":
    main()
