"""Access events without request bodies, raw paths, query strings or credentials."""

import json
import logging
import time
from datetime import UTC, datetime
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("docpilot.access")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())


class RequestLogging:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        started = time.monotonic()
        request_id = uuid4().hex
        status = 500
        completed = False

        async def forward(message: Message) -> None:
            nonlocal status, completed
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["x-request-id"] = request_id
                if scope["path"].startswith("/api/v1/"):
                    headers["cache-control"] = "private, no-store"
                    headers["x-content-type-options"] = "nosniff"
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                completed = True

        try:
            await self.app(scope, receive, forward)
        finally:
            method = scope["method"]
            event = {
                "time": datetime.now(UTC).isoformat(),
                "request_id": request_id,
                "method": method if method in {
                    "GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"
                } else "OTHER",
                "route": getattr(scope.get("route"), "path", "<unmatched>"),
                "status": status,
                "completed": completed,
                "duration_ms": round((time.monotonic() - started) * 1000, 2),
            }
            if error := scope.get("state", {}).get("database_error"):
                event["database_error"] = error
            logger.info(json.dumps(event, separators=(",", ":")))
