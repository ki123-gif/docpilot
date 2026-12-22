"""Shared scope for notebook entries and dashboard counts."""
from uuid import UUID

from sqlalchemy import select

from app.models import Conversation, Document, KnowledgeBase, Message, SavedItem


def visible_items(owner_id: UUID):
    # Independent foreign keys do not guarantee the source belongs to this library.
    library = select(KnowledgeBase.id).where(KnowledgeBase.owner_id == owner_id)
    answer = (
        select(Message.id).join(Conversation)
        .where(Message.id == SavedItem.message_id, Message.role == "assistant",
               Conversation.knowledge_base_id == SavedItem.knowledge_base_id)
        .correlate(SavedItem).exists()
    )
    document = (
        select(Document.id)
        .where(Document.id == SavedItem.document_id,
               Document.knowledge_base_id == SavedItem.knowledge_base_id)
        .correlate(SavedItem).exists()
    )
    # Notes retain their snapshot when deleting the source sets document_id to NULL.
    return (
        SavedItem.knowledge_base_id.in_(library)
        & (SavedItem.message_id.is_(None) | (SavedItem.document_id.is_(None) & answer))
        & (SavedItem.document_id.is_(None) | document)
    )
