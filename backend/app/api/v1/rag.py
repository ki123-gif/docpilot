from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.rag import Answer, IndexProgress, Question, Source
from app.services import rag_service


router = APIRouter(prefix="/knowledge-bases/{knowledge_base_id}", tags=["RAG"])
CurrentUser = Annotated[User, Depends(get_current_user)]
Database = Annotated[Session, Depends(get_db)]


@router.post("/index", response_model=IndexProgress)
def index_knowledge_base(knowledge_base_id: UUID, user: CurrentUser, db: Database):
    """分批为待处理片段建立向量。约 30 秒后返回进度，remaining 大于 0 时可继续调用。"""
    return rag_service.index_chunks(db, user.id, knowledge_base_id)


@router.post("/search", response_model=list[Source])
def search_knowledge_base(
    knowledge_base_id: UUID, request: Question, user: CurrentUser, db: Database
):
    """检索当前知识库的原文片段。若返回 409，请先用 /index 补齐向量。"""
    return rag_service.search(db, user.id, knowledge_base_id, request)


@router.post("/ask", response_model=Answer)
def ask_knowledge_base(
    knowledge_base_id: UUID, request: Question, user: CurrentUser, db: Database
):
    """按文档回答，返回已核对的原文引用。依据不足时 answered 为 false。"""
    return rag_service.ask(db, user.id, knowledge_base_id, request)
