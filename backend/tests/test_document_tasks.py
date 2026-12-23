from dataclasses import replace
from datetime import timedelta
import math

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk
from app.services import document_worker as jobs

BASE = "/api/v1/knowledge-bases"


def library(client, headers):
    r = client.post(BASE, headers=headers, json={"name": "Documents"})
    return f"{BASE}/{r.json()['id']}/documents"


def upload(client, url, headers, data=b"Background processing", name="draft.txt", code=202):
    r = client.post(url + "?background=true", headers=headers, files={"file": (name, data, "text/plain")})
    assert r.status_code == code, r.text
    return r.json()


def step(connection):
    # Each worker pass starts with no in-memory state from the last batch.
    with Session(connection) as db:
        return jobs.run_one(db)


def expire(connection):
    connection.execute(update(Document).values(task_due=func.now()))
    connection.commit()


def vectors(texts):
    return [[1.0] + [0.0] * 1023 for _ in texts]


def test_upload_identity_and_scope(client, connection, owner, other, tmp_path):
    h = owner[1]
    url = library(client, h)
    first = upload(client, url, h)
    assert first["task"] == "queued" and first["status"] == "processing"
    assert not {"content_sha256", "task_token", "task_due"}.intersection(first)
    info = upload(client, url, h, name="renamed.txt", code=409)["detail"]
    assert info == {"code": "duplicate", "filename": "draft.txt", "document_id": first["id"]}
    connection.execute(update(Document).values(content_sha256=None))
    connection.commit()
    assert upload(client, url, h, code=409)["detail"]["document_id"] == first["id"]
    assert len(list(tmp_path.iterdir())) == 1
    upload(client, url, h, data=b"different")
    upload(client, url, other[1], code=404)
    upload(client, library(client, other[1]), other[1])
    control = url + "/" + first["id"] + "/task"
    assert client.post(control + "?action=cancel", headers=other[1]).status_code == 404
    assert client.post(control + "?action=cancel", headers=h).json()["task"] == "cancelled"
    assert client.post(control + "?action=cancel", headers=h).status_code == 409
    assert client.post(control + "?action=retry", headers=other[1]).status_code == 404
    assert client.post(control + "?action=retry", headers=h).json()["task"] == "queued"


def test_resume_committed_batches_and_ignore_cancelled_result(client, owner, connection, monkeypatch):
    h = owner[1]
    path = library(client, h)
    doc = upload(client, path, h, data=b"x" * 3000)
    url = path + "/" + doc["id"]
    def read():
        return client.get(url, headers=h).json()
    monkeypatch.setattr(jobs.model_client, "embed", vectors)
    assert step(connection) and read()["task"] == "indexing"
    assert step(connection) and read()["indexed_chunks"] == 2
    with Session(connection) as db:
        old = jobs.claim(db)
    assert not step(connection)
    assert client.post(url + "/task?action=cancel", headers=h).status_code == 200
    assert not step(connection)
    assert client.post(url + "/task?action=retry", headers=h).status_code == 200
    with Session(connection) as db:
        assert not jobs.renew(db, old)
        jobs.embed_batch(db, old)
    assert read()["indexed_chunks"] == 2
    calls = []
    def embed(texts):
        calls.extend(texts)
        return vectors(texts)
    monkeypatch.setattr(jobs.model_client, "embed", embed)
    for _ in range(5):
        if not step(connection):
            break
    result = read()
    assert result["status"] == "ready" and result["task"] == "completed"
    assert result["indexed_chunks"] == result["chunk_count"] == 2 + len(calls)
    assert client.post(url + "/task?action=cancel", headers=h).status_code == 409


def test_expired_lease_and_deleted_result(client, owner, connection, monkeypatch):
    h = owner[1]
    path = library(client, h)
    doc = upload(client, path, h)
    with Session(connection) as db:
        old = jobs.claim(db)
    assert not step(connection)
    expire(connection)
    assert step(connection)
    with Session(connection) as db:
        jobs.parse(db, old)
        work = jobs.claim(db)
        assert work.indexing and work.token != old.token
    monkeypatch.setattr(jobs.model_client, "embed", vectors)
    url = path + "/" + doc["id"]
    assert len(client.get(url + "/chunks", headers=h).json()) == 1
    assert client.delete(url, headers=h).status_code == 204
    with Session(connection) as db:
        jobs.fail(db, work, "stale", True)
    assert not step(connection)
    assert connection.scalar(select(func.count(DocumentChunk.id))) == 0
    connection.rollback()
    upload(client, path, h)


def test_renewal_window_ends_at_deadline(client, owner, connection, monkeypatch):
    path = library(client, owner[1])
    upload(client, path, owner[1])
    with Session(connection) as db:
        # With this CI start time, subtracting it from the deadline rounds below 90 s.
        work = replace(jobs.claim(db), started=92.711209797)
        deadline = work.started + jobs.RENEW_WINDOW
        monkeypatch.setattr(jobs, "monotonic", lambda: math.nextafter(deadline, -math.inf))
        assert jobs.renew(db, work)
        monkeypatch.setattr(jobs, "monotonic", lambda: deadline)
        assert not jobs.renew(db, work)
        monkeypatch.setattr(jobs, "monotonic", lambda: math.nextafter(deadline, math.inf))
        assert not jobs.renew(db, work)


def test_only_current_live_lease_can_renew(client, owner, connection):
    path = library(client, owner[1])
    upload(client, path, owner[1])
    with Session(connection) as db:
        work = jobs.claim(db)
        db.execute(update(Document).values(task_due=func.now() + timedelta(seconds=5)))
        db.commit()
        before = db.execute(select(Document.task_due, Document.updated_at)).one()
        assert jobs.renew(db, work)
        after = db.execute(select(Document.task_due, Document.updated_at)).one()
        assert after.task_due > before.task_due and after.updated_at == before.updated_at
        db.commit()
        expire(connection)
        assert not jobs.renew(db, work)
        replacement = jobs.claim(db)
        assert replacement.token != work.token
        assert not jobs.renew(db, work)
        assert jobs.renew(db, replacement)


def test_crash_limit_does_not_delay_other_work(client, owner, connection):
    path = library(client, owner[1])
    first = upload(client, path, owner[1])
    with Session(connection) as db:
        old = jobs.claim(db)
        db.execute(update(Document).values(task_due=func.now() - timedelta(seconds=5),
                                           retry_count=len(jobs.DELAYS)))
        db.commit()
    second = upload(client, path, owner[1], b"Another document")
    with Session(connection) as db:
        assert str(jobs.claim(db).id) == second["id"]
        assert not jobs.renew(db, old)
    assert client.get(path + "/" + first["id"], headers=owner[1]).json()["status"] == "failed"


def test_queue_notifications_and_active_lease(client, owner, connection, monkeypatch):
    path = library(client, owner[1])
    monkeypatch.setattr(jobs, "_wake", jobs.Event())
    url = path + "/" + upload(client, path, owner[1])["id"] + "/task"
    assert jobs._wake.is_set()
    jobs._wake.clear()
    assert client.post(url + "?action=cancel", headers=owner[1]).status_code == 200
    assert not jobs._wake.is_set()
    assert client.post(url + "?action=retry", headers=owner[1]).status_code == 200
    assert jobs._wake.is_set()
    active = jobs.ActiveLease()
    with Session(connection) as db:
        def embed(items):
            assert active.work.indexing and not db.in_transaction()
            return vectors(items)

        monkeypatch.setattr(jobs.model_client, "embed", embed)
        assert jobs.run_one(db, active) and active.work is None
        assert jobs.run_one(db, active) and active.work is None
        assert db.scalar(select(Document.status)) == "ready"


def test_bounded_model_retries_and_manual_recovery(client, owner, connection, monkeypatch):
    h = owner[1]
    path = library(client, h)
    url = path + "/" + upload(client, path, h)["id"]
    def unavailable(texts):
        raise HTTPException(503, "private diagnostics")
    monkeypatch.setattr(jobs.model_client, "embed", unavailable)
    assert step(connection)
    for expected in (1, 2):
        assert step(connection) and not step(connection)
        item = client.get(url, headers=h).json()
        assert item["task"] == "retry_wait" and item["retry_count"] == expected
        assert "private" not in item["error_message"]
        expire(connection)
    assert step(connection) and not step(connection)
    assert client.get(url, headers=h).json()["status"] == "failed"
    monkeypatch.setattr(jobs.model_client, "embed", vectors)
    assert client.post(url + "/task?action=retry", headers=h).status_code == 200
    assert step(connection)
    assert client.get(url, headers=h).json()["task"] == "completed"


def test_changed_original_stops_before_parsing(client, owner, connection, tmp_path, monkeypatch):
    path = library(client, owner[1])
    doc = upload(client, path, owner[1], data=b"original")
    (tmp_path / f"{doc['id']}.txt").write_bytes(b"modified")
    calls = []
    monkeypatch.setattr(jobs, "prepare_chunks", lambda *args: calls.append(args))
    assert step(connection) and not step(connection)
    info = client.get(path + "/" + doc["id"], headers=owner[1]).json()
    assert info["task"] == "failed" and info["retry_count"] == 0
    assert info["error_message"] == "Stored file does not match the uploaded document."
    assert calls == [] and info["chunk_count"] == 0


def test_bad_file_does_not_block_next_upload(client, owner, connection, monkeypatch):
    h = owner[1]
    path = library(client, h)
    url = path + "/" + upload(client, path, h, b"  \n ")["id"]
    assert step(connection) and not step(connection)
    result = client.get(url, headers=h).json()
    assert result["task"] == "failed" and result["retry_count"] == 0
    good = path + "/" + upload(client, path, h)["id"]
    monkeypatch.setattr(jobs.model_client, "embed", vectors)
    assert step(connection) and step(connection)
    assert client.get(good, headers=h).json()["status"] == "ready"
