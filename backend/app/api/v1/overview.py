from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models import Conversation, Document, KnowledgeBase, User
from app.schemas.conversation import ConversationResponse
from app.schemas.document import DocumentResponse


router = APIRouter(tags=["Workspace"])


class Overview(BaseModel):
    base_count: int
    document_count: int
    conversation_count: int
    recent_documents: list[DocumentResponse]
    recent_conversations: list[ConversationResponse]


@router.get("/overview", response_model=Overview)
def overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """汇总当前用户的知识库、文档与对话，并各取最近五项。"""
    owned = select(KnowledgeBase.id).where(KnowledgeBase.owner_id == user.id)
    documents = Document.knowledge_base_id.in_(owned)
    conversations = Conversation.knowledge_base_id.in_(owned)
    counts = db.execute(
        select(
            select(func.count()).select_from(owned.subquery()).scalar_subquery(),
            select(func.count(Document.id)).where(documents).scalar_subquery(),
            select(func.count(Conversation.id)).where(conversations).scalar_subquery(),
        )
    ).one()
    return Overview(
        base_count=counts[0],
        document_count=counts[1],
        conversation_count=counts[2],
        recent_documents=db.scalars(
            select(Document).where(documents).order_by(Document.created_at.desc(), Document.id).limit(5)
        ).all(),
        recent_conversations=db.scalars(
            select(Conversation).where(conversations)
            .order_by(Conversation.updated_at.desc(), Conversation.id).limit(5)
        ).all(),
    )
