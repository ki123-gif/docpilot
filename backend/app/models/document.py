import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import ARRAY, Integer, CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("knowledge_base_id", "content_sha256", name="uq_document_content"),
        Index("ix_documents_task_due", "task_due", "id", postgresql_where=text("task_due IS NOT NULL")),
        CheckConstraint("task IN ('queued','parsing','indexing','retry_wait','failed','cancelled','completed')",
                        name="ck_document_task"),
        CheckConstraint("indexed_chunks BETWEEN 0 AND chunk_count AND retry_count >= 0", name="ck_document_progress"),
        Index("ix_documents_kb_created", "knowledge_base_id", "created_at", "id"),
        CheckConstraint("status IN ('processing', 'ready', 'failed')", name="ck_document_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE")
    )
    filename: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int]
    content_sha256: Mapped[str | None] = mapped_column(String(64))
    task: Mapped[str | None] = mapped_column(String(16))
    task_due: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    task_token: Mapped[uuid.UUID | None]
    task_space: Mapped[str | None] = mapped_column(String(64))
    indexed_chunks: Mapped[int] = mapped_column(default=0, server_default="0")
    retry_count: Mapped[int] = mapped_column(default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(16), default="processing")
    error_message: Mapped[str | None] = mapped_column(String(255))
    ocr_pages: Mapped[list[int]] = mapped_column(ARRAY(Integer), server_default="{}", default=list)
    page_count: Mapped[int] = mapped_column(default=0)
    chunk_count: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_index"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE")
    )
    chunk_index: Mapped[int]
    page_number: Mapped[int]
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(), deferred=True)
    embedding_space: Mapped[str | None] = mapped_column(String(64))
