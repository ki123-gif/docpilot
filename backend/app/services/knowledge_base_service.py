from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Document, KnowledgeBase
from app.services.document_storage import remove_documents
from app.schemas.knowledge_base import (
    KnowledgeBaseCreate,
    KnowledgeBaseResponse,
    KnowledgeBaseUpdate,
)


def create_knowledge_base(
    db: Session, owner_id: UUID, data: KnowledgeBaseCreate
) -> KnowledgeBaseResponse:
    record = KnowledgeBase(owner_id=owner_id, name=data.name, description=data.description)
    db.add(record)
    db.flush()
    result = KnowledgeBaseResponse.model_validate(record)
    db.commit()
    return result


def list_knowledge_bases(
    db: Session, owner_id: UUID, *, offset: int, limit: int
) -> Sequence[KnowledgeBase]:
    statement = (
        select(KnowledgeBase)
        .where(KnowledgeBase.owner_id == owner_id)
        .order_by(KnowledgeBase.created_at.desc(), KnowledgeBase.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return db.scalars(statement).all()


def get_knowledge_base(
    db: Session, owner_id: UUID, knowledge_base_id: UUID
) -> KnowledgeBase | None:
    return db.scalar(
        select(KnowledgeBase).where(
            KnowledgeBase.owner_id == owner_id, KnowledgeBase.id == knowledge_base_id
        )
    )


def update_knowledge_base(
    db: Session, owner_id: UUID, knowledge_base_id: UUID, data: KnowledgeBaseUpdate
) -> KnowledgeBaseResponse | None:
    statement = (
        update(KnowledgeBase)
        .where(KnowledgeBase.owner_id == owner_id, KnowledgeBase.id == knowledge_base_id)
        .values(**data.model_dump(exclude_unset=True))
        .returning(KnowledgeBase)
    )
    record = db.scalar(statement)
    if record is None:
        return None
    result = KnowledgeBaseResponse.model_validate(record)
    db.commit()
    return result


def delete_knowledge_base(db: Session, owner_id: UUID, knowledge_base_id: UUID) -> bool:
    base = db.scalar(
        select(KnowledgeBase)
        .where(KnowledgeBase.owner_id == owner_id, KnowledgeBase.id == knowledge_base_id)
        .with_for_update()
    )
    if base is None:
        return False
    documents = db.execute(
        select(Document.id, Document.filename).where(Document.knowledge_base_id == base.id).with_for_update()
    ).all()
    with remove_documents(documents):
        db.delete(base)
        db.commit()
    return True
