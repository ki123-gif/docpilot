"""Add saved answers and personal notes."""
import sqlalchemy as sa
from alembic import op

revision = "d1905b34a781"
down_revision = "b3e29f721ba4"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "saved_items",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("knowledge_base_id", sa.Uuid, sa.ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message_id", sa.Uuid, sa.ForeignKey("messages.id", ondelete="CASCADE"), unique=True),
        sa.Column("document_id", sa.Uuid, sa.ForeignKey("documents.id", ondelete="SET NULL")),
        sa.Column("filename", sa.String(255)),
        sa.Column("page", sa.Integer),
        sa.Column("quote", sa.Text),
        sa.Column("body", sa.Text),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("(message_id IS NULL AND body IS NOT NULL AND length(body) > 0) OR "
                           "(message_id IS NOT NULL AND body IS NULL AND filename IS NULL)",
                           name="ck_saved_items_kind"),
    )
    op.create_index("ix_saved_items_recent", "saved_items", ["knowledge_base_id", "updated_at", "id"])


def downgrade():
    op.drop_table("saved_items")
