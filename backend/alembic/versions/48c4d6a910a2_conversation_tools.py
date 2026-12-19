"""Persist pins, answer feedback, and the scope of repeatable questions."""

import sqlalchemy as sa
from alembic import op

revision = "48c4d6a910a2"
down_revision = "def9d2efeb2c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("pinned", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("messages", sa.Column("feedback", sa.String(12), nullable=True))
    op.add_column("messages", sa.Column("mode", sa.String(8), nullable=True))
    # A deleted PDF must not change an old question into an unrestricted query.
    op.add_column("messages", sa.Column("document_id", sa.Uuid(), nullable=True))
    op.add_column("messages", sa.Column("context_end", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_message_feedback", "messages",
        "feedback IS NULL OR (role = 'assistant' AND feedback IN ('helpful', 'unhelpful'))")
    op.create_check_constraint("ck_message_scope", "messages",
        "(mode IS NULL OR (role = 'user' AND mode IN ('chat', 'auto'))) AND "
        "(context_end IS NULL OR (context_end >= 0 AND context_end < position AND mod(context_end, 2) = 0))")


def downgrade() -> None:
    op.drop_constraint("ck_message_scope", "messages", type_="check")
    op.drop_constraint("ck_message_feedback", "messages", type_="check")
    for name in ("context_end", "document_id", "mode", "feedback"):
        op.drop_column("messages", name)
    op.drop_column("conversations", "pinned")
