"""Persist per-document ingestion work, checkpoints and content identities."""
from alembic import op
import sqlalchemy as sa

revision = "f42c08b571ae"
down_revision = "d1905b34a781"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("documents", sa.Column("content_sha256", sa.String(64)))
    op.add_column("documents", sa.Column("task", sa.String(16)))
    op.add_column("documents", sa.Column("task_due", sa.DateTime(timezone=True)))
    op.add_column("documents", sa.Column("task_token", sa.Uuid))
    op.add_column("documents", sa.Column("task_space", sa.String(64)))
    for name in ("indexed_chunks", "retry_count"):
        op.add_column("documents", sa.Column(name, sa.Integer, nullable=False, server_default="0"))
    op.create_unique_constraint("uq_document_content", "documents", ["knowledge_base_id", "content_sha256"])
    op.create_index("ix_documents_task_due", "documents", ["task_due", "id"],
                    postgresql_where=sa.text("task_due IS NOT NULL"))
    op.create_check_constraint("ck_document_task", "documents",
        "task IN ('queued','parsing','indexing','retry_wait','failed','cancelled','completed')")
    op.create_check_constraint("ck_document_progress", "documents",
        "indexed_chunks BETWEEN 0 AND chunk_count AND retry_count >= 0")


def downgrade():
    op.drop_constraint("ck_document_progress", "documents")
    op.drop_constraint("ck_document_task", "documents")
    op.drop_index("ix_documents_task_due", table_name="documents")
    op.drop_constraint("uq_document_content", "documents")
    for name in ("retry_count", "indexed_chunks", "task_space", "task_token", "task_due", "task", "content_sha256"):
        op.drop_column("documents", name)
