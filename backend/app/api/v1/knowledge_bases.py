from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.knowledge_base import (
    KnowledgeBaseCreate,
    KnowledgeBaseResponse,
    KnowledgeBaseUpdate,
)
from app.services import knowledge_base_service as service


router = APIRouter(prefix="/knowledge-bases", tags=["Knowledge Bases"])
CurrentUser = Annotated[User, Depends(get_current_user)]
Database = Annotated[Session, Depends(get_db)]


def not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Knowledge base not found")


@router.post("", response_model=KnowledgeBaseResponse, status_code=status.HTTP_201_CREATED)
def create_knowledge_base(data: KnowledgeBaseCreate, user: CurrentUser, db: Database):
    return service.create_knowledge_base(db, user.id, data)


@router.get("", response_model=list[KnowledgeBaseResponse])
def list_knowledge_bases(
    user: CurrentUser,
    db: Database,
    offset: int = Query(default=0, ge=0, le=2_147_483_647),
    limit: int = Query(default=20, ge=1, le=100),
):
    return service.list_knowledge_bases(db, user.id, offset=offset, limit=limit)


@router.get("/{knowledge_base_id}", response_model=KnowledgeBaseResponse)
def get_knowledge_base(knowledge_base_id: UUID, user: CurrentUser, db: Database):
    record = service.get_knowledge_base(db, user.id, knowledge_base_id)
    if record is None:
        raise not_found()
    return record


@router.patch("/{knowledge_base_id}", response_model=KnowledgeBaseResponse)
def update_knowledge_base(
    knowledge_base_id: UUID, data: KnowledgeBaseUpdate, user: CurrentUser, db: Database
):
    record = service.update_knowledge_base(db, user.id, knowledge_base_id, data)
    if record is None:
        raise not_found()
    return record


@router.delete("/{knowledge_base_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_knowledge_base(knowledge_base_id: UUID, user: CurrentUser, db: Database):
    if not service.delete_knowledge_base(db, user.id, knowledge_base_id):
        raise not_found()
