BOOK = "/api/v1/notebook"
BASE = "/api/v1/knowledge-bases"


def library(client, headers):
    return client.post(BASE, headers=headers, json={"name": "资料"}).json()["id"]


def test_saved_answers_are_private_and_idempotent(client, owner, other):
    h = owner[1]
    path = BASE + "/" + library(client, h) + "/conversations"
    thread = path + "/" + client.post(path, headers=h, json={}).json()["id"]
    pair = client.post(thread + "/messages", headers=h, json={"question": "你好"}).json()
    payload = {"message_id": pair["answer"]["id"]}
    assert client.post(BOOK, headers=other[1], json=payload).status_code == 404
    assert client.post(BOOK, headers=h, json={"message_id": pair["question"]["id"]}).status_code == 404
    key = client.post(BOOK, headers=h, json=payload).json()["id"]
    assert client.post(BOOK, headers=h, json=payload).json()["id"] == key
    assert client.get(thread + "/messages", headers=h).json()[1]["bookmark_id"] == key
    item, = client.get(BOOK, headers=h).json()
    assert item["body"] == pair["answer"]["content"] and item["question"] == "你好"
    view = client.get("/api/v1/overview", headers=h).json()
    assert view["bookmarks"] == 1 and sum(view["daily_questions"]) == 1
    assert client.get("/api/v1/overview", headers=other[1]).json()["bookmarks"] == 0
    assert client.delete(BOOK + "/" + key, headers=h).status_code == 204
    assert not client.get(thread + "/messages", headers=h).json()[1]["bookmark_id"]
    client.post(BOOK, headers=h, json=payload)
    assert client.delete(thread, headers=h).status_code == 204
    assert client.get(BOOK, headers=h).json() == []


def test_inconsistent_source_library_is_hidden(client, owner, other, connection):
    from uuid import UUID
    from sqlalchemy import update
    from app.models import SavedItem

    h = owner[1]
    base = library(client, h)
    docs = BASE + "/" + base + "/documents"
    doc = client.post(docs, headers=h, files={"file": ("note.txt", b"example", "text/plain")}).json()
    source = {"document_id": doc["id"], "page": 1, "quote": "example"}
    note = {"knowledge_base_id": base, "body": "private note", "source": source}
    note_id = client.post(BOOK, headers=h, json=note).json()["id"]
    path = BASE + "/" + base + "/conversations"
    thread = path + "/" + client.post(path, headers=h, json={}).json()["id"]
    pair = client.post(thread + "/messages", headers=h, json={"question": "你好"}).json()
    payload = {"message_id": pair["answer"]["id"]}
    saved = client.post(BOOK, headers=h, json=payload).json()["id"]
    # Simulate inconsistent foreign keys in imported data, restricted to the test tables.
    foreign = library(client, other[1])
    connection.execute(update(SavedItem).values(knowledge_base_id=UUID(foreign)))
    connection.commit()
    for headers in (h, other[1]):
        assert client.get(BOOK, headers=headers).json() == []
        view = client.get("/api/v1/overview", headers=headers).json()
        assert view["bookmarks"] == view["notes"] == 0
    assert client.delete(BOOK + "/" + saved, headers=other[1]).status_code == 404
    assert client.patch(BOOK + "/" + note_id, headers=other[1],
                        json={"body": "change", "version": 1}).status_code == 404
    assert client.get(thread + "/messages", headers=h).json()[1]["bookmark_id"] is None
    conflict = client.post(BOOK, headers=h, json=payload)
    assert conflict.status_code == 409 and saved not in conflict.text


def test_note_permissions_sources_and_revision(client, owner, other):
    h = owner[1]
    base = library(client, h)
    docs = BASE + "/" + base + "/documents"
    doc = client.post(docs, headers=h, files={"file": ("guide.txt", "借阅 28 天".encode(), "text/plain")}).json()
    source = {"document_id": doc["id"], "page": 1, "quote": "借阅 28 天"}
    payload = {"knowledge_base_id": base, "body": "期限", "source": source}
    assert client.post(BOOK, headers=other[1], json=payload).status_code == 404
    assert client.post(BOOK, headers=other[1], json={**payload, "knowledge_base_id": library(client, other[1])}).status_code == 404
    for wrong in ({"body": " "}, {"source": {**source, "page": 2}}, {"source": {**source, "quote": "35"}}):
        assert client.post(BOOK, headers=h, json={**payload, **wrong}).status_code == 422
    key = client.post(BOOK, headers=h, json=payload).json()["id"]
    path = BOOK + "/" + key
    change = {"body": "新笔记", "version": 1}
    assert client.get(BOOK + "?item=" + key, headers=other[1]).json() == []
    assert client.patch(path, headers=other[1], json=change).status_code == 404
    assert client.delete(path, headers=other[1]).status_code == 404
    assert client.patch(path, headers=h, json=change).status_code == 204
    assert client.patch(path, headers=h, json=change).status_code == 409
    assert client.delete(docs + "/" + doc["id"], headers=h).status_code == 204
    item, = client.get(BOOK, headers=h).json()
    assert not item["document_id"] and item["quote"] == source["quote"] and item["body"] == "新笔记"
    assert client.delete(BASE + "/" + base, headers=h).status_code == 204
    assert client.get(BOOK, headers=h).json() == []
