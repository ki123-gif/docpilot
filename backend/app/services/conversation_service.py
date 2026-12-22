from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, with_expression

from app.models import Conversation, Document, DocumentChunk, KnowledgeBase, Message
from app.models.saved_item import SavedItem
from app.schemas.conversation import (
    DEFAULT_TITLE,
    ConversationCreate,
    ConversationResponse,
    ConversationUpdate,
    DocumentScope,
    FeedbackUpdate,
    MessageResponse,
    TurnResponse,
)
from app.schemas.rag import Answer, Question, Source
from app.services import conversation_context, document_service, multi_document, rag_service, reading_service


@dataclass(frozen=True)
class Turn:
    owner_id: UUID
    base_id: UUID
    conversation_id: UUID
    previous_count: int
    question: str
    query: str
    sources: list[Source]
    mode: str
    document_id: UUID | None
    context_end: int
    scope: DocumentScope | None = None
    direct: Answer | None = None
    chat_history: list[dict[str, str]] | None = None


def _require_base(db: Session, owner_id: UUID, base_id: UUID, *, lock: bool = False):
    statement = select(KnowledgeBase.id).where(
        KnowledgeBase.id == base_id, KnowledgeBase.owner_id == owner_id
    )
    if lock:
        statement = statement.with_for_update(read=True)
    if db.scalar(statement) is None:
        raise HTTPException(404, "Knowledge base not found")


def create_conversation(
    db: Session, owner_id: UUID, base_id: UUID, data: ConversationCreate
) -> ConversationResponse:
    _require_base(db, owner_id, base_id, lock=True)
    record = Conversation(knowledge_base_id=base_id, title=data.title)
    db.add(record)
    db.flush()
    result = ConversationResponse.model_validate(record)
    db.commit()
    return result


def list_conversations(
    db: Session, owner_id: UUID, base_id: UUID, offset: int, limit: int, q: str = ""
) -> Sequence[Conversation]:
    _require_base(db, owner_id, base_id)
    statement = select(Conversation).where(Conversation.knowledge_base_id == base_id)
    if q:
        matches = select(Message.id).where(
            Message.conversation_id == Conversation.id,
            Message.content.icontains(q, autoescape=True),
        ).exists()
        statement = statement.where(Conversation.title.icontains(q, autoescape=True) | matches)
    return db.scalars(
        statement.order_by(Conversation.pinned.desc(), Conversation.updated_at.desc(), Conversation.id.desc())
        .offset(offset).limit(limit)
    ).all()


def update_conversation(db: Session, owner_id: UUID, base_id: UUID, conversation_id: UUID,
                        data: ConversationUpdate) -> ConversationResponse:
    record = get_conversation(db, owner_id, base_id, conversation_id, lock=True)
    if data.title is not None:
        record.title = data.title
    if data.pinned is not None:
        record.pinned = data.pinned
    db.flush()
    result = ConversationResponse.model_validate(record)
    db.commit()
    return result


def update_feedback(db: Session, owner_id: UUID, base_id: UUID, conversation_id: UUID,
                    message_id: UUID, data: FeedbackUpdate) -> MessageResponse:
    get_conversation(db, owner_id, base_id, conversation_id, lock=True)
    answer = db.scalar(select(Message).where(
        Message.conversation_id == conversation_id, Message.id == message_id, Message.role == "assistant",
    ))
    if answer is None:
        raise HTTPException(404, "Answer not found")
    answer.feedback = data.feedback
    db.flush()
    result = MessageResponse.model_validate(answer)
    db.commit()
    return result


def get_conversation(
    db: Session, owner_id: UUID, base_id: UUID, conversation_id: UUID, *, lock: bool = False
) -> Conversation:
    statement = (
        select(Conversation)
        .join(KnowledgeBase)
        .where(
            KnowledgeBase.owner_id == owner_id,
            Conversation.knowledge_base_id == base_id,
            Conversation.id == conversation_id,
        )
    )
    if lock:
        statement = statement.with_for_update(of=Conversation).execution_options(populate_existing=True)
    record = db.scalar(statement)
    if record is None:
        raise HTTPException(404, "Conversation not found")
    return record


def delete_conversation(db: Session, owner_id: UUID, base_id: UUID, conversation_id: UUID):
    record = get_conversation(db, owner_id, base_id, conversation_id, lock=True)
    db.delete(record)
    db.commit()


def list_messages(
    db: Session, owner_id: UUID, base_id: UUID, conversation_id: UUID, offset: int, limit: int,
    latest: bool = False,
) -> Sequence[Message]:
    get_conversation(db, owner_id, base_id, conversation_id)
    rows = db.scalars(
        select(Message)
        .outerjoin(SavedItem, (SavedItem.message_id == Message.id)
                   & (SavedItem.knowledge_base_id == base_id) & SavedItem.document_id.is_(None)
                   & (Message.role == "assistant"))
        .options(with_expression(Message.bookmark_id, SavedItem.id))
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.position.desc() if latest else Message.position)
        .offset(offset)
        .limit(limit)
    ).all()
    return rows[::-1] if latest else rows


def prepare_turn(
    db: Session, owner_id: UUID, base_id: UUID, conversation_id: UUID, request: Question,
    *, chat: bool = False, document_id: UUID | None = None, replay_from: UUID | None = None,
    scope: DocumentScope | None = None,
) -> Turn:
    record = get_conversation(db, owner_id, base_id, conversation_id)
    count = record.message_count
    context_end = count
    if replay_from is not None:
        original = db.scalar(select(Message).where(
            Message.conversation_id == conversation_id, Message.id == replay_from,
            Message.role == "user", Message.position <= count,
        ))
        if original is None:
            raise HTTPException(404, "Original question not found")
        context_end = original.context_end if original.context_end is not None else original.position - 1
    if chat:
        document_id = None

    def turn(query: str, sources: list[Source], **options) -> Turn:
        return Turn(owner_id, base_id, conversation_id, count, request.question, query, sources,
                    "chat" if chat else "auto", document_id, context_end, scope=scope, **options)

    if scope:
        query = conversation_context.contextualize(db, record, request.question, context_end, scope=scope)
        result = multi_document.answer(db, owner_id, base_id, scope, query, request.top_k)
        db.commit()
        return turn(query, [], direct=result)
    reply = conversation_context.direct_reply(request.question)
    if reply or chat:
        direct = Answer(answer=reply, answered=True, citations=[]) if reply else None
        history = None if reply else conversation_context.chat_history(db, record, context_end)
        db.commit()
        return turn(request.question, [], direct=direct, chat_history=history)
    if reading_service.wants_summary(request.question):
        summary = reading_service.summary_answer(db, owner_id, base_id, document_id)
        db.commit()
        return turn(request.question, [], direct=summary or rag_service.insufficient_answer())
    if document_id is not None:
        document_service.get_document(db, owner_id, base_id, document_id)
    query = conversation_context.contextualize(db, record, request.question, context_end, document_id=document_id)
    db.commit()
    filters = {"document_id": document_id} if document_id is not None else {}
    sources = rag_service.search(db, owner_id, base_id, Question(question=query, top_k=request.top_k), **filters)
    # No open transaction or row locks during generation, including the empty-library case.
    db.commit()
    return turn(query, sources, direct=reading_service.lookup_answer(query, sources))


def save_turn(db: Session, turn: Turn, result: Answer) -> TurnResponse:
    # Hold locks only during the final write. A stale completion must never follow
    # a different turn or resurrect a conversation deleted during inference.
    with db.begin():
        _require_base(db, turn.owner_id, turn.base_id, lock=True)
        record = get_conversation(db, turn.owner_id, turn.base_id, turn.conversation_id, lock=True)
        if record.message_count != turn.previous_count:
            raise HTTPException(409, "Conversation changed. Reload messages before retrying.")
        if turn.scope:
            multi_document.documents(db, turn.owner_id, turn.base_id, turn.scope, lock=True)
        if result.citations:
            cited = {source.chunk_id for source in result.citations}
            current = db.scalars(
                select(DocumentChunk.id)
                .join(Document)
                .where(
                    DocumentChunk.id.in_(cited),
                    Document.knowledge_base_id == turn.base_id,
                    Document.status == "ready",
                )
                .with_for_update(read=True, of=Document)
            ).all()
            if set(current) != cited:
                raise HTTPException(409, "Source document changed. Please retry.")
        question = Message(
            conversation_id=record.id, role="user", position=record.message_count + 1,
            content=turn.question, answered=None, mode=turn.mode,
            document_id=turn.document_id, context_end=turn.context_end,
            scope=turn.scope.model_dump(mode="json") if turn.scope else None,
        )
        answer = Message(
            conversation_id=record.id, role="assistant", position=record.message_count + 2,
            content=result.answer, answered=result.answered,
            citations=[source.model_dump(mode="json") for source in result.citations],
        )
        if record.message_count == 0 and record.title == DEFAULT_TITLE:
            record.title = " ".join(turn.question.split())[:60]
        record.message_count += 2
        db.add_all([question, answer])
        db.flush()
        return TurnResponse(
            question=MessageResponse.model_validate(question),
            answer=MessageResponse.model_validate(answer),
        )
