"""Shared bounds and atomic vector writes for synchronous and queued indexing."""
from sqlalchemy import column, update, values
from sqlalchemy.orm import Session

from app.models import DocumentChunk

MAX_BATCH_SIZE = 8
# Keep at most the previous two full 800-character chunks per model call.
MAX_BATCH_CHARS = 1600


def bounded_batch(rows):
    size = 0
    for index, row in enumerate(rows):
        size += len(row.content)
        if index and (index >= MAX_BATCH_SIZE or size > MAX_BATCH_CHARS):
            return rows[:index]
    return rows


def save_vectors(db: Session, rows, vectors, space: str, *conditions) -> int:
    """One conditional UPDATE. The caller owns the checkpoint and commit."""
    chunks = DocumentChunk.__table__
    batch = values(
        column("chunk_id", chunks.c.id.type), column("vector", chunks.c.embedding.type),
        name="batch",
    ).data([(row.id, vector) for row, vector in zip(rows, vectors, strict=True)])
    # PostgreSQL resolves a VALUES column of vector literals to text.
    result = db.execute(
        update(chunks)
        .where(chunks.c.id == batch.c.chunk_id, *conditions)
        .values(embedding=batch.c.vector.cast(chunks.c.embedding.type), embedding_space=space)
        .returning(chunks.c.id)
    )
    return len(result.all())
