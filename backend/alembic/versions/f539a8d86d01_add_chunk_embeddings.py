"""add chunk embeddings

Revision ID: f539a8d86d01
Revises: 6cf3a36110fa
Create Date: 2026-12-17 17:15:50.159736

"""
from typing import Sequence, Union

from alembic import op
from pgvector.sqlalchemy import Vector
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f539a8d86d01'
down_revision: Union[str, Sequence[str], None] = '6cf3a36110fa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
    op.add_column('document_chunks', sa.Column('embedding', Vector(), nullable=True))
    op.add_column('document_chunks', sa.Column('embedding_space', sa.String(length=64), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # The extension may be shared with other tables.
    op.drop_column('document_chunks', 'embedding_space')
    op.drop_column('document_chunks', 'embedding')
