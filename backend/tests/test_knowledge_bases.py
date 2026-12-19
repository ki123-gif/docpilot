from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import update

from app.models.user import User


BASE = "/api/v1/knowledge-bases"


def create(client, headers, name, description=None):
    response = client.post(
        BASE, headers=headers, json={"name": name, "description": description}
    )
    assert response.status_code == 201
    return response.json()


def test_owner_crud_and_partial_updates(client, owner, connection):
    user_id, headers = owner
    assert client.get(BASE, headers=headers).json() == []
    record = create(client, headers, "  学习资料  ", "  文档笔记  ")
    assert record["name"] == "学习资料"
    assert record["description"] == "文档笔记"
    assert record["owner_id"] == user_id
    assert not connection.in_transaction()
    url = f"{BASE}/{record['id']}"
    assert client.get(url, headers=headers).json() == record

    renamed = client.patch(url, headers=headers, json={"name": "课程材料"})
    assert renamed.status_code == 200
    assert renamed.json()["description"] == record["description"]
    assert renamed.json()["created_at"] == record["created_at"]
    assert datetime.fromisoformat(renamed.json()["updated_at"]) > datetime.fromisoformat(
        record["updated_at"]
    )
    cleared = client.patch(url, headers=headers, json={"description": None})
    assert cleared.status_code == 200
    assert cleared.json()["description"] is None
    assert cleared.json()["name"] == "课程材料"
    assert client.get(BASE, headers=headers).json() == [cleared.json()]

    deleted = client.delete(url, headers=headers)
    assert deleted.status_code == 204 and not deleted.content
    assert client.get(url, headers=headers).status_code == 404
    assert client.delete(url, headers=headers).status_code == 404
    assert client.get(BASE, headers=headers).json() == []


def test_other_user_cannot_list_read_modify_or_delete(client, owner, other):
    _, first = owner
    second_id, second = other
    private = create(client, first, "Private", "Only the owner can read this")
    second_record = create(client, second, "Private")
    assert client.get(BASE, headers=first).json() == [private]
    assert client.get(BASE, headers=second).json() == [second_record]
    url = f"{BASE}/{private['id']}"
    missing = client.get(f"{BASE}/{uuid4()}", headers=second)
    assert missing.status_code == 404
    for response in (
        client.get(url, headers=second),
        client.patch(url, headers=second, json={"name": "Edited"}),
        client.delete(url, headers=second),
    ):
        assert response.status_code == 404
        assert response.json() == missing.json()
    assert client.get(url, headers=first).json() == private
    assert client.get(BASE, params={"owner_id": second_id}, headers=first).json() == [private]


def test_owner_cannot_be_injected_or_transferred(client, owner, other):
    _, headers = owner
    other_id, other_headers = other
    body = {"name": "Injected", "owner_id": other_id}
    assert client.post(BASE, headers=headers, json=body).status_code == 422
    record = create(client, headers, "Original")
    url = f"{BASE}/{record['id']}"
    assert client.patch(url, headers=headers, json=body).status_code == 422
    assert client.get(url, headers=headers).json() == record
    assert client.get(BASE, headers=other_headers).json() == []


def test_pagination_is_scoped_before_offset_and_limit(client, owner, other):
    _, headers = owner
    _, other_headers = other
    first = create(client, headers, "First")
    create(client, other_headers, "Other")
    last = create(client, headers, "Last")
    assert client.get(BASE, headers=headers, params={"limit": 1}).json() == [last]
    assert client.get(BASE, headers=headers, params={"offset": 1}).json() == [first]
    assert client.get(BASE, headers=headers, params={"offset": 2}).json() == []
    for params in ({"offset": -1}, {"limit": 0}, {"limit": 101}):
        assert client.get(BASE, headers=headers, params=params).status_code == 422


def test_every_route_requires_login(client):
    url = f"{BASE}/{uuid4()}"
    for response in (
        client.post(BASE, json={"name": "New"}),
        client.get(BASE),
        client.get(url),
        client.patch(url, json={"name": "Renamed"}),
        client.delete(url),
    ):
        assert response.status_code == 401


def test_disabled_owner_is_denied_with_existing_token(client, owner, connection):
    user_id, headers = owner
    record = create(client, headers, "Private")
    connection.execute(update(User).where(User.id == UUID(user_id)).values(is_active=False))
    connection.commit()
    assert client.get(BASE, headers=headers).status_code == 401
    assert client.delete(f"{BASE}/{record['id']}", headers=headers).status_code == 401


def test_reject_invalid_fields_without_changing_data(client, owner):
    _, headers = owner
    record = create(client, headers, "A" * 100, "B" * 2000)
    url = f"{BASE}/{record['id']}"
    for body in (
        {},
        {"name": "   "},
        {"name": None},
        {"name": "x" * 101},
        {"name": "a\x00b"},
        {"name": "Title", "description": "x" * 2001},
        {"name": "Title", "description": "a\x00b"},
    ):
        assert client.post(BASE, headers=headers, json=body).status_code == 422
        assert client.patch(url, headers=headers, json=body).status_code == 422
    assert client.get(f"{BASE}/invalid-id", headers=headers).status_code == 422
    assert client.get(BASE, headers=headers).json() == [record]
