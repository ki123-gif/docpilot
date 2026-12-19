import json
from uuid import UUID

from app.core.request_logging import logger


def test_access_events_are_correlated_and_redacted(client, caplog, monkeypatch):
    monkeypatch.setattr(logger, "handlers", [caplog.handler])
    private = "secret-canary-129"
    headers = {"X-Request-ID": private, "Authorization": f"Bearer {private}"}
    responses = [
        client.get(f"/health?token={private}", headers=headers),
        client.get(f"/api/v1/knowledge-bases/{private}", headers=headers),
        client.post("/api/v1/auth/login", data={"username": private, "password": private}),
        client.get(f"/{private}"),
    ]
    lines = [rec.getMessage() for rec in caplog.records if rec.name == logger.name]
    assert len(lines) == len(responses)
    assert private not in "".join(lines)
    events = [json.loads(line) for line in lines]
    assert events[1]["route"].endswith("/knowledge-bases/{knowledge_base_id}")
    assert events[-1]["route"] == "<unmatched>"
    assert len({e["request_id"] for e in events}) == len(events)
    for event, response in zip(events, responses, strict=True):
        assert event["request_id"] == response.headers["x-request-id"]
        assert UUID(event["request_id"]).version == 4
        assert event["status"] == response.status_code
        assert event["duration_ms"] >= 0
        assert event["completed"] is True
