"""Apply migrations and grant only application DML privileges to the API."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from psycopg import sql

from app.db.session import get_engine


command.upgrade(Config("alembic.ini"), "head")
with get_engine().begin() as conn:
    if not conn.exec_driver_sql(
        "SELECT 1 FROM pg_roles WHERE rolname = 'docpilot_app'"
    ).scalar():
        raw = conn.connection.driver_connection
        password = Path("/run/app-key/postgres_password").read_bytes()
        verifier = raw.pgconn.encrypt_password(password, b"docpilot_app", b"scram-sha-256")
        with raw.cursor() as cur:
            cur.execute(sql.SQL("CREATE ROLE docpilot_app LOGIN PASSWORD {}").format(
                sql.Literal(verifier.decode("ascii"))
            ))
    conn.exec_driver_sql("GRANT USAGE ON SCHEMA public TO docpilot_app")
    conn.exec_driver_sql(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON users, knowledge_bases, documents, "
        "document_chunks, conversations, messages, saved_items TO docpilot_app"
    )
