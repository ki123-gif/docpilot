import secrets
from datetime import datetime, timezone
from uuid import UUID, uuid4

import jwt
import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.security import JWT_ALGORITHM, decode_access_token, verify_password
from app.models.user import User


AUTH = "/api/v1/auth"
EMAIL = "reader@example.com"
PASSWORD = "Sample-test-password-42"


def register(client, email=EMAIL):
    return client.post(
        f"{AUTH}/register",
        json={"email": email, "password": PASSWORD, "display_name": "Reader"},
    )


def login(client, email=EMAIL, password=PASSWORD):
    return client.post(f"{AUTH}/login", data={"username": email, "password": password})


def me(client, token):
    return client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {token}"})


@pytest.fixture
def account(client):
    response = register(client)
    assert response.status_code == 201
    return response.json()


def test_register_persists_argon2id_hash(connection, account):
    assert account["email"] == EMAIL
    assert account["is_active"] is True
    assert "password" not in account and "hashed_password" not in account
    assert not connection.in_transaction()
    password_hash = connection.scalar(
        select(User.hashed_password).where(User.id == UUID(account["id"]))
    )
    assert password_hash.startswith("$argon2id$")
    assert verify_password(PASSWORD, password_hash)


def test_invalid_registration_email(client):
    assert register(client, "invalid-email").status_code == 422


def test_duplicate_email_is_case_insensitive(client, account):
    assert register(client, EMAIL.upper()).status_code == 409


def test_login_and_current_user(client, account):
    response = login(client, EMAIL.upper())
    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    token = response.json()["access_token"]
    claims = decode_access_token(token)
    assert claims["sub"] == account["id"]
    assert claims["exp"] - claims["iat"] == 30 * 60
    current = me(client, token)
    assert current.status_code == 200
    assert current.json() == account


def test_wrong_password(client, account):
    assert login(client, password="wrong-password").status_code == 401


def test_unknown_email(client):
    assert login(client, email="unknown@example.com").status_code == 401


def test_missing_token(client):
    assert client.get(f"{AUTH}/me").status_code == 401


def test_malformed_token(client):
    assert me(client, "invalid-token").status_code == 401


@pytest.mark.parametrize("case", ["expired", "wrong_signature", "wrong_type", "missing_exp", "unknown_user"])
def test_reject_invalid_claims_or_signature(client, account, case):
    now = int(datetime.now(timezone.utc).timestamp())
    key = get_settings().jwt_secret_key.get_secret_value()
    claims = {"sub": account["id"], "iat": now - 120, "exp": now + 60, "type": "access"}
    if case == "expired":
        claims["exp"] = now - 60
    elif case == "wrong_signature":
        key = secrets.token_hex(32)
    elif case == "wrong_type":
        claims["type"] = "refresh"
    elif case == "missing_exp":
        del claims["exp"]
    elif case == "unknown_user":
        claims["sub"] = str(uuid4())
    token = jwt.encode(claims, key, algorithm=JWT_ALGORITHM)
    assert me(client, token).status_code == 401


def test_disabled_user_cannot_login_or_reuse_token(client, connection, account):
    token = login(client).json()["access_token"]
    connection.execute(update(User).where(User.id == UUID(account["id"])).values(is_active=False))
    connection.commit()
    assert me(client, token).status_code == 401
    assert login(client).status_code == 401
