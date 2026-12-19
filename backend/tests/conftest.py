import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.db.session import get_db, get_engine
from app.main import app


@pytest.fixture
def connection(monkeypatch, tmp_path):
    # The application and the test client share only this local test configuration.
    monkeypatch.setitem(Settings.model_config, "env_file", PROJECT_ROOT / ".env.example")
    monkeypatch.setenv("JWT_SECRET_KEY", secrets.token_hex(32))
    monkeypatch.setenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "30")
    monkeypatch.setenv("SQLALCHEMY_ECHO", "false")
    monkeypatch.setenv("LLM_PROVIDER", "local")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    get_engine.cache_clear()
    engine = get_engine()
    try:
        if engine.url.host not in {"127.0.0.1", "localhost", "::1"}:
            pytest.fail("Authentication tests require a local PostgreSQL instance.")
        with engine.connect() as conn:
            # Copy constraints and defaults only. Commits persist across requests
            # on this connection, but no test row can reach public.users.
            conn.exec_driver_sql("CREATE TEMP TABLE users (LIKE public.users INCLUDING ALL)")
            conn.exec_driver_sql("SET search_path TO pg_temp")
            # LIKE does not copy foreign keys. Recreate them inside pg_temp.
            conn.exec_driver_sql(
                "CREATE TEMP TABLE knowledge_bases (LIKE public.knowledge_bases INCLUDING ALL, "
                "FOREIGN KEY (owner_id) REFERENCES pg_temp.users(id))"
            )
            conn.exec_driver_sql(
                "CREATE TEMP TABLE documents (LIKE public.documents INCLUDING ALL, "
                "FOREIGN KEY (knowledge_base_id) REFERENCES pg_temp.knowledge_bases(id) ON DELETE CASCADE)"
            )
            conn.exec_driver_sql(
                "CREATE TEMP TABLE document_chunks (LIKE public.document_chunks INCLUDING ALL, "
                "FOREIGN KEY (document_id) REFERENCES pg_temp.documents(id) ON DELETE CASCADE)"
            )
            conn.exec_driver_sql(
                "CREATE TEMP TABLE conversations (LIKE public.conversations INCLUDING ALL, "
                "FOREIGN KEY (knowledge_base_id) REFERENCES pg_temp.knowledge_bases(id) ON DELETE CASCADE)"
            )
            conn.exec_driver_sql(
                "CREATE TEMP TABLE messages (LIKE public.messages INCLUDING ALL, "
                "FOREIGN KEY (conversation_id) REFERENCES pg_temp.conversations(id) ON DELETE CASCADE)"
            )
            conn.exec_driver_sql(
                "CREATE TEMP TABLE saved_items (LIKE public.saved_items INCLUDING ALL, "
                "FOREIGN KEY (knowledge_base_id) REFERENCES pg_temp.knowledge_bases(id) ON DELETE CASCADE, "
                "FOREIGN KEY (message_id) REFERENCES pg_temp.messages(id) ON DELETE CASCADE, "
                "FOREIGN KEY (document_id) REFERENCES pg_temp.documents(id) ON DELETE SET NULL)"
            )
            # Expose the pgvector type and operators after isolating all application tables.
            conn.exec_driver_sql("SET search_path TO pg_temp, public")
            conn.commit()
            yield conn
    finally:
        engine.dispose()
        get_engine.cache_clear()
        get_settings.cache_clear()


@pytest.fixture
def client(connection, monkeypatch):
    def test_session():
        with Session(connection) as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, test_session)
    with TestClient(app) as test_client:
        yield test_client


def _sign_in(client, email):
    password = "Local-test-pass-42"
    registered = client.post(
        "/api/v1/auth/register", json={"email": email, "password": password}
    )
    assert registered.status_code == 201
    login = client.post("/api/v1/auth/login", data={"username": email, "password": password})
    assert login.status_code == 200
    return registered.json()["id"], {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture
def owner(client):
    return _sign_in(client, "owner@example.com")


@pytest.fixture
def other(client):
    return _sign_in(client, "other@example.com")
