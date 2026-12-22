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


def test_validation_response_omits_values_and_private_responses_are_not_cached(client, owner):
    password = "p7test"
    marker = "private-example-field"
    response = client.post("/api/v1/auth/register", json={"email": marker, "password": password})
    assert response.status_code == 422
    details = response.json()["detail"]
    assert any(entry["loc"] == ["body", "password"] for entry in details)
    assert all(set(entry) == {"loc", "type", "msg"} for entry in details)
    assert password not in response.text and marker not in response.text
    invalid = client.patch("/api/v1/auth/me", headers=owner[1], json={marker: marker})
    assert invalid.status_code == 422 and marker not in invalid.text
    for result in (response, invalid, client.get("/api/v1/auth/me"),
                   client.get("/api/v1/auth/me", headers=owner[1])):
        assert "no-store" in result.headers["cache-control"]
        assert result.headers["x-content-type-options"] == "nosniff"


def test_unhandled_database_error_is_correlated_without_parameters(client, owner, monkeypatch, caplog):
    from sqlalchemy.exc import OperationalError
    from app.services import document_service
    from app.db.session import get_engine

    marker = "private-test-parameter"
    assert get_engine().hide_parameters
    monkeypatch.setattr(logger, "handlers", [caplog.handler])

    def unavailable(*args):
        raise OperationalError("private-sql", {"data": marker}, RuntimeError(marker))

    monkeypatch.setattr(document_service, "list_documents", unavailable)
    response = client.get(f"/api/v1/knowledge-bases/{UUID(int=1)}/documents", headers=owner[1])
    assert response.status_code == 503
    event = json.loads(next(record.getMessage() for record in caplog.records if record.name == logger.name))
    assert event["request_id"] == response.headers["x-request-id"]
    assert event["database_error"] == "OperationalError"
    assert event["completed"] and event["status"] == 503
    assert marker not in response.text + caplog.text and "private-sql" not in caplog.text
