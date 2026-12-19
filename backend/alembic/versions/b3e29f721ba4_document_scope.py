"""Keep the document selection of each multi-document question."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "b3e29f721ba4"
down_revision = "48c4d6a910a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("scope", JSONB(none_as_null=True), nullable=True))
    op.create_check_constraint("ck_message_multi", "messages",
        "scope IS NULL OR (role = 'user' AND mode = 'auto' AND document_id IS NULL)")


def downgrade() -> None:
    op.drop_constraint("ck_message_multi", "messages", type_="check")
    op.drop_column("messages", "scope")
