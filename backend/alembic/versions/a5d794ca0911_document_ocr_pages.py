"""Record physical pages that yielded OCR text without altering existing chunks."""
from alembic import op
import sqlalchemy as sa

revision = "a5d794ca0911"
down_revision = "f42c08b571ae"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("documents", sa.Column("ocr_pages", sa.ARRAY(sa.Integer),
                                         server_default="{}", nullable=False))


def downgrade():
    op.drop_column("documents", "ocr_pages")
