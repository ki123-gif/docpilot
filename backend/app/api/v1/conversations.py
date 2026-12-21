import re
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.conversation import (
    ConversationCreate,
    ConversationQuestion,
    ConversationResponse,
    ConversationUpdate,
    FeedbackUpdate,
    MessageResponse,
    TurnResponse,
)
from app.schemas.rag import Answer
from app.services import conversation_service as service
from app.services import model_client, rag_service


router = APIRouter(prefix="/knowledge-bases/{knowledge_base_id}/conversations", tags=["Conversations"])
CurrentUser = Annotated[User, Depends(get_current_user)]
Database = Annotated[Session, Depends(get_db)]
Offset = Annotated[int, Query(ge=0, le=2_147_483_647)]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
def create_conversation(
    knowledge_base_id: UUID, data: ConversationCreate, user: CurrentUser, db: Database
):
    """用 {} 新建对话，首个问题将成为默认标题。也可以提供 title。"""
    return service.create_conversation(db, user.id, knowledge_base_id, data)


@router.get("", response_model=list[ConversationResponse])
def list_conversations(
    knowledge_base_id: UUID, user: CurrentUser, db: Database, offset: Offset = 0, limit: Limit = 20,
    q: Annotated[str, Query(max_length=100, pattern=r"^[^\x00]*$")] = "",
):
    """按标题和消息正文搜索当前知识库，置顶优先，组内按更新时间倒序。"""
    return service.list_conversations(db, user.id, knowledge_base_id, offset, limit, q.strip())


@router.get("/{conversation_id}", response_model=ConversationResponse)
def get_conversation(knowledge_base_id: UUID, conversation_id: UUID, user: CurrentUser, db: Database):
    return service.get_conversation(db, user.id, knowledge_base_id, conversation_id)


@router.patch("/{conversation_id}", response_model=ConversationResponse)
def update_conversation(
    knowledge_base_id: UUID, conversation_id: UUID, data: ConversationUpdate, user: CurrentUser, db: Database
):
    """修改标题或置顶状态。"""
    return service.update_conversation(db, user.id, knowledge_base_id, conversation_id, data)


@router.patch("/{conversation_id}/messages/{message_id}/feedback", response_model=MessageResponse)
def update_feedback(
    knowledge_base_id: UUID, conversation_id: UUID, message_id: UUID, data: FeedbackUpdate,
    user: CurrentUser, db: Database,
):
    """评价自己对话中的一条回答，传 null 取消评价。"""
    return service.update_feedback(db, user.id, knowledge_base_id, conversation_id, message_id, data)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(knowledge_base_id: UUID, conversation_id: UUID, user: CurrentUser, db: Database):
    """删除对话及其全部消息和引用快照。"""
    service.delete_conversation(db, user.id, knowledge_base_id, conversation_id)


@router.get("/{conversation_id}/messages", response_model=list[MessageResponse])
def list_messages(
    knowledge_base_id: UUID, conversation_id: UUID, user: CurrentUser, db: Database,
    offset: Offset = 0, limit: Limit = 50, latest: bool = False,
):
    """按时间正序返回消息。latest=true 时从末尾计算分页范围，页内仍是正序。"""
    return service.list_messages(db, user.id, knowledge_base_id, conversation_id, offset, limit, latest)


def _prepare(
    http_request: Request,
    knowledge_base_id: UUID, conversation_id: UUID, request: ConversationQuestion, user: CurrentUser, db: Database
) -> service.Turn:
    # An already-open browser tab must not silently switch to cloud processing.
    expected = http_request.headers.get("X-DocPilot-Model")
    if expected is not None and expected != model_client.generation_id():
        raise HTTPException(409, "Generation model changed")
    # Authorize and retrieve before sending any SSE headers, preserving HTTP errors.
    return service.prepare_turn(
        db, user.id, knowledge_base_id, conversation_id, request, chat=request.mode == "chat",
        document_id=request.document_id, replay_from=request.replay_from, scope=request.scope,
    )


PreparedTurn = Annotated[service.Turn, Depends(_prepare)]


@router.post("/{conversation_id}/messages", response_model=TurnResponse, status_code=status.HTTP_201_CREATED)
def send_message(turn: PreparedTurn, db: Database):
    """同步提问，返回已保存的问题、回答和原文引用。"""
    if turn.direct is not None:
        result = turn.direct
    elif turn.chat_history is not None:
        text = model_client.generate_chat(turn.question, turn.chat_history)
        result = Answer(answer=text, answered=True, citations=[])
    else:
        result = rag_service.answer_from_sources(turn.query, turn.sources)
    return service.save_turn(db, turn, result)


@router.post("/{conversation_id}/messages/stream", response_class=EventSourceResponse)
async def stream_message(turn: PreparedTurn, db: Database) -> AsyncIterator[ServerSentEvent]:
    """使用带 Bearer 令牌的 POST 读取 SSE。start 表示已准备好回答，delta.text 为增量预览。

    done 返回已保存的 question 和 answer（含 citations），客户端以此替换预览。
    error 表示本轮失败，应丢弃预览。连接中断后请重新获取历史，避免重复发送。
    """
    yield ServerSentEvent(event="start", data={"conversation_id": str(turn.conversation_id)})
    try:
        emitted = ""
        result = rag_service.insufficient_answer()
        if turn.direct is not None:
            result = turn.direct
        elif turn.chat_history is not None:
            async for fragment in model_client.stream_chat(turn.question, turn.chat_history):
                emitted += fragment
                yield ServerSentEvent(event="delta", data={"text": fragment})
            result = Answer(answer=emitted, answered=True, citations=[])
        elif turn.sources:
            passages = [source.text for source in turn.sources]
            async for item, final in model_client.stream_answer(turn.query, passages):
                checked = rag_service.grounded_answer(item, turn.sources, turn.query)
                if final:
                    result = checked
                    continue
                # Don't expose raw JSON, invented references or unfinished numbers.
                if not checked.answered or checked.answer != item.answer:
                    continue
                preview = re.split(r"\[|【", checked.answer, maxsplit=1)[0]
                preview = re.sub(r"\d+(?:\.\d*)?$", "", preview)
                if preview.startswith(emitted) and len(preview) > len(emitted):
                    yield ServerSentEvent(event="delta", data={"text": preview[len(emitted):]})
                    emitted = preview

        saved = await run_in_threadpool(service.save_turn, db, turn, result)
        if result.answer.startswith(emitted) and len(result.answer) > len(emitted):
            yield ServerSentEvent(event="delta", data={"text": result.answer[len(emitted):]})
        yield ServerSentEvent(event="done", data=saved)
    except HTTPException as exc:
        yield ServerSentEvent(event="error", data={"status": exc.status_code, "detail": exc.detail})
    except SQLAlchemyError:
        yield ServerSentEvent(event="error", data={"status": 503, "detail": "Could not save messages"})
