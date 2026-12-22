"""Personal notebook. The server resolves all source references within an owned library."""
from datetime import datetime
import re
import unicodedata
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models import Conversation, Document, DocumentChunk, KnowledgeBase, Message, SavedItem, User
from app.services.notebook_service import visible_items

router = APIRouter(prefix="/notebook", tags=["Notebook"])


class SourceSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    document_id: UUID
    page: int = Field(ge=1, le=100000)
    quote: str = Field(min_length=1, max_length=1200, pattern=r"^[^\x00]+$")


class Note(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    body: str = Field(min_length=1, max_length=5000, pattern=r"^[^\x00]+$")


class NewNote(Note):
    knowledge_base_id: UUID
    source: SourceSelection | None = None


class EditNote(Note):
    version: int = Field(ge=1)


class Bookmark(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: UUID


class Entry(BaseModel):
    id: UUID
    knowledge_base_id: UUID
    message_id: UUID | None
    conversation_id: UUID | None
    question: str | None
    document_id: UUID | None
    filename: str | None
    page: int | None
    quote: str | None
    body: str
    version: int
    updated_at: datetime


@router.get("")
def entries(user: User = Depends(get_current_user), db: Session = Depends(get_db),
            offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
            item: UUID | None = None) -> list[Entry]:
    question = aliased(Message)
    query = (select(SavedItem, Message.content, Message.conversation_id, question.content)
             .outerjoin(Message, Message.id == SavedItem.message_id)
             .outerjoin(question, (question.conversation_id == Message.conversation_id)
                        & (question.position == Message.position - 1))
             .where(visible_items(user.id)).order_by(SavedItem.updated_at.desc(), SavedItem.id))
    if item:
        query = query.where(SavedItem.id == item)
    return [Entry(id=row.id, knowledge_base_id=row.knowledge_base_id, message_id=row.message_id,
                  conversation_id=thread, question=prompt, document_id=row.document_id,
                  filename=row.filename, page=row.page, quote=row.quote, body=row.body or answer,
                  version=row.version, updated_at=row.updated_at)
            for row, answer, thread, prompt in db.execute(query.offset(offset).limit(limit))]


def normalize(text):
    return re.sub(r"[\s\u00ad\u200b\ufeff]", "", unicodedata.normalize("NFKC", text))


def attach(db, row, source):
    doc = db.scalar(select(Document).where(Document.id == source.document_id,
                    Document.knowledge_base_id == row.knowledge_base_id, Document.status == "ready")
                    .with_for_update(read=True))
    if not doc:
        raise HTTPException(404, "Document not found")
    chunks = db.scalars(select(DocumentChunk.content).where(
        DocumentChunk.document_id == doc.id, DocumentChunk.page_number == source.page
    ).order_by(DocumentChunk.chunk_index))
    # PDF.js and the text extractor can disagree about whitespace. Match across
    # adjoining chunks too, removing the overlap introduced by page_chunks.
    target = normalize(source.quote)
    tail = ""
    for chunk in chunks:
        part = normalize(chunk)
        overlap = min(len(tail), len(part), 150)
        while overlap and not tail.endswith(part[:overlap]):
            overlap -= 1
        if target and (target in part or target in tail + part[overlap:]):
            row.document_id, row.filename = doc.id, doc.filename
            row.page, row.quote = source.page, source.quote
            return
        tail = (tail + part[overlap:])[-1300:]
    raise HTTPException(422, "Selection does not match source")


@router.post("", status_code=201)
def save(data: NewNote | Bookmark, user: User = Depends(get_current_user),
         db: Session = Depends(get_db)) -> dict[str, UUID]:
    if isinstance(data, Bookmark):
        # Serialize duplicate saves of a single answer, including across tabs.
        base_id = db.scalar(select(Conversation.knowledge_base_id).join(Message)
                            .join(KnowledgeBase, Conversation.knowledge_base_id == KnowledgeBase.id)
                            .where(Message.id == data.message_id, Message.role == "assistant",
                                   KnowledgeBase.owner_id == user.id).with_for_update(of=Message))
        if not base_id:
            raise HTTPException(404, "Answer not found")
        previous = db.execute(select(SavedItem.id, SavedItem.knowledge_base_id, SavedItem.document_id)
                              .where(SavedItem.message_id == data.message_id)).one_or_none()
        if previous:
            if previous.knowledge_base_id != base_id or previous.document_id is not None:
                raise HTTPException(409, "Bookmark source mismatch")
            return {"id": previous.id}
        row = SavedItem(knowledge_base_id=base_id, message_id=data.message_id)
    else:
        base_id = db.scalar(select(KnowledgeBase.id).where(KnowledgeBase.id == data.knowledge_base_id,
                            KnowledgeBase.owner_id == user.id).with_for_update(read=True))
        if not base_id:
            raise HTTPException(404, "Library not found")
        row = SavedItem(knowledge_base_id=base_id, body=data.body)
        if data.source:
            attach(db, row, data.source)
    db.add(row)
    db.flush()
    result = {"id": row.id}
    db.commit()
    return result


@router.patch("/{item_id}", status_code=204)
def edit(item_id: UUID, data: EditNote, user: User = Depends(get_current_user),
         db: Session = Depends(get_db)):
    row = db.scalar(select(SavedItem).where(visible_items(user.id), SavedItem.id == item_id,
                    SavedItem.message_id.is_(None)).with_for_update())
    if not row:
        raise HTTPException(404, "Note not found")
    if row.version != data.version:
        raise HTTPException(409, "Note changed")
    row.body = data.body
    row.version += 1
    db.commit()


@router.delete("/{item_id}", status_code=204)
def remove(item_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(SavedItem).where(visible_items(user.id), SavedItem.id == item_id).with_for_update())
    if not row:
        raise HTTPException(404, "Item not found")
    db.delete(row)
    db.commit()
