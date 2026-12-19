import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, query_expression

from app.db.base import Base


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        Index("ix_conversations_kb_updated", "knowledge_base_id", "updated_at", "id"),
        CheckConstraint("message_count >= 0 AND mod(message_count, 2) = 0", name="ck_conversation_pairs"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(String(100))
    pinned: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    message_count: Mapped[int] = mapped_column(default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("scope IS NULL OR (role = 'user' AND mode = 'auto' AND document_id IS NULL)",
                        name="ck_message_multi"),
        UniqueConstraint("conversation_id", "position", name="uq_message_position"),
        CheckConstraint("feedback IS NULL OR (role = 'assistant' AND feedback IN ('helpful', 'unhelpful'))",
                        name="ck_message_feedback"),
        CheckConstraint("(mode IS NULL OR (role = 'user' AND mode IN ('chat', 'auto'))) AND "
                        "(context_end IS NULL OR (context_end >= 0 AND context_end < position AND mod(context_end, 2) = 0))",
                        name="ck_message_scope"),
        CheckConstraint(
            "position > 0 AND ((role = 'user' AND mod(position, 2) = 1 AND answered IS NULL) "
            "OR (role = 'assistant' AND mod(position, 2) = 0 AND answered IS NOT NULL))",
            name="ck_message_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    position: Mapped[int]
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    bookmark_id: Mapped[uuid.UUID | None] = query_expression()
    feedback: Mapped[str | None] = mapped_column(String(12))
    mode: Mapped[str | None] = mapped_column(String(8))
    document_id: Mapped[uuid.UUID | None] = mapped_column()
    context_end: Mapped[int | None] = mapped_column()
    scope: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    answered: Mapped[bool | None]
    # Snapshot verified excerpts so history stays readable after a PDF is removed.
    citations: Mapped[list[dict]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
