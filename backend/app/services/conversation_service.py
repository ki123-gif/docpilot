import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased, with_expression

from app.models.saved_item import SavedItem

from app.models import Conversation, Document, DocumentChunk, KnowledgeBase, Message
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
from app.services import document_service, model_client, multi_document, rag_service, reading_service
from app.services.lexical import wording_lookup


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
        .outerjoin(SavedItem, SavedItem.message_id == Message.id)
        .options(with_expression(Message.bookmark_id, SavedItem.id))
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.position.desc() if latest else Message.position)
        .offset(offset)
        .limit(limit)
    ).all()
    return rows[::-1] if latest else rows


def direct_reply(question: str) -> str | None:
    # Match entire utterances only: a greeting followed by a PDF question needs retrieval.
    text = re.sub(r"\s+", "", question.casefold()).strip("。！!？?，,～~.")
    if re.fullmatch(r"你好[呀啊吗]?|您好|嗨|哈[喽啰]|在吗|早上好|早安|下午好|晚上好|hi|hello|hey", text):
        return "你好，我是 DocPilot。你可以问我文档里的内容，或切换到「自由聊天」聊聊其他话题。"
    if re.fullmatch(r"谢谢[你啦]?|多谢|感谢[你啦]?|thanks|thankyou", text):
        return "不客气！还有什么想了解的，随时问我。"
    text = re.sub(r"^(?:你好|您好|嗨|哈喽)[，,！!。]?", "", text).removeprefix("请问")
    if re.fullmatch(
        r"(?:你|您)?(?:现在|当前|目前)?(?:是|用的?是?|使用的?是?|基于|搭载的?是?)"
        r"(?:什么|哪[个款种])(?:大语言|大|语言|ai)?模型[呀啊呢]?|"
        r"(?:(?:你|您)(?:当前|现在)?的?|当前|现在)(?:底层|基础|生成)?模型(?:是(?:什么|哪个|哪款))?|"
        r"你是谁|介绍一下你自己|自我介绍一下|whoareyou|whatmodelareyou(?:using)?", text,
    ):
        return f"我是 DocPilot，目前使用 {model_client.model_name()} 生成回答。"
    if re.fullmatch(r"你(?:能|可以|会)(?:帮我)?做(?:些什么|什么)|你有什么功能|你能干什么|whatcanyoudo", text):
        return "我可以检索 PDF、Word、TXT、Markdown 和图片，标出原文位置，也能对比多份文档。切换到「自由聊天」后，也可以和我讨论想法、写作或翻译。"
    return None


def _recent_pairs(db: Session, record: Conversation, context_end: int):
    # Only successful replies without citations are non-document turns.
    reply = aliased(Message)
    return db.execute(
        select(Message.content, reply.content, reply.answered, reply.citations != [],
               Message.document_id, Message.scope)
        .join(reply, (reply.conversation_id == Message.conversation_id)
              & (reply.position == Message.position + 1))
        .where(
            Message.conversation_id == record.id,
            Message.role == "user",
            reply.position <= context_end,
        )
        .order_by(Message.position.desc())
        .limit(2)
    )


def _chat_history(db: Session, record: Conversation, context_end: int) -> list[dict[str, str]]:
    history = []
    for question, answer, answered, citations, _, _ in _recent_pairs(db, record, context_end):
        # Never send a document question, refusal, excerpt or earlier model identity.
        if not answered or citations or direct_reply(question) is not None:
            break
        history[:0] = [
            {"role": "user", "content": question},
            {"role": "assistant", "content": answer[:1000]},
        ]
    return history


# Scope short references to this thread. Never use earlier answers as evidence.
_REFERENCE = re.compile(
    r"^(?:那|它|[他她](?!人)|这(?:个|些|项|条|种|里|是|要|有|能|怎么|[份篇](?:文档|材料|文章))|"
    r"上述|上面|上次|刚才|具体|再说|还有|(?:请)?再(?:详细|解释|说明|举例)|"
    r"(?:文中|为什么说|为什么|请问|关于|请介绍一下|请介绍)(?:提到的)?[他她它](?!人)|"
    r"能否再|能再|what about\b|how about\b|and\b|they\b|it\b)",
    re.IGNORECASE,
)
_ELLIPSIS = re.compile(
    r"(?:(?:请问)?(?:最多|最少|一次)?(?:还|能|可以|能否|是否可以|需要|要|是|有){0,2}"
    r"(?:续借|延长|延期|多少钱|多久|多长时间|几天|多少天|借阅?(?:几|多少)[本册台件套次张份辆](?:图书|书)?|"
    r"哪些(?:要求|条件|限制|例外)|为什么|怎么[办做])(?:吗|呢)?|"
    r"[^，。！？,!?]{1,12}呢|how (?:much|long)(?: is it)?|why)",
    re.IGNORECASE,
)


def _is_follow_up(question: str) -> bool:
    text = question.strip().rstrip("？?!！。")
    if not text or len(text) > 180 or wording_lookup(text):
        return False
    if _REFERENCE.search(text):
        return True
    # A complete question ending in 呢 is often a new topic, unlike “正式员工呢”.
    if text.endswith("呢") and re.search(r"什么|怎么|如何|多少|多久|哪[些里个]", text):
        text = text[:-1]
    return bool(_ELLIPSIS.fullmatch(text))


def _contextualize(db: Session, record: Conversation, question: str, context_end: int,
                   document_id: UUID | None = None, scope: DocumentScope | None = None) -> str:
    if not context_end or not _is_follow_up(question):
        return question
    context = []
    expected_scope = scope.model_dump(mode="json") if scope else None
    for prior, _, answered, citations, doc, selection in _recent_pairs(db, record, context_end):
        if doc != document_id or selection != expected_scope or (answered and not citations):
            break
        context.append(prior[:180])
        if not _is_follow_up(prior):
            break
    if not context:
        return question
    return "上个问题：" + " / ".join(reversed(context)) + "\n本次追问：" + question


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
        query = _contextualize(db, record, request.question, context_end, scope=scope)
        result = multi_document.answer(db, owner_id, base_id, scope, query, request.top_k)
        db.commit()
        return turn(query, [], direct=result)
    reply = direct_reply(request.question)
    if reply or chat:
        direct = Answer(answer=reply, answered=True, citations=[]) if reply else None
        history = None if reply else _chat_history(db, record, context_end)
        db.commit()
        return turn(request.question, [], direct=direct, chat_history=history)
    if reading_service.wants_summary(request.question):
        summary = reading_service.summary_answer(db, owner_id, base_id, document_id)
        db.commit()
        return turn(request.question, [], direct=summary or rag_service.insufficient_answer())
    if document_id is not None:
        document_service.get_document(db, owner_id, base_id, document_id)
    query = _contextualize(db, record, request.question, context_end, document_id=document_id)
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
