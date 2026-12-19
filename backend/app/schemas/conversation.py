from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.schemas.rag import Question, Source


DEFAULT_TITLE = "新对话"


class DocumentScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: Literal["ask", "compare"]
    ids: list[UUID] = Field(min_length=2, max_length=4)

    @model_validator(mode="after")
    def distinct_ids(self):
        if len(set(self.ids)) != len(self.ids):
            raise ValueError("Select distinct documents")
        return self


class ConversationQuestion(Question):
    mode: Literal["auto", "chat"] = "auto"
    document_id: UUID | None = None
    replay_from: UUID | None = None
    scope: DocumentScope | None = None

    @model_validator(mode="after")
    def validate_scope(self):
        if self.scope and (self.mode == "chat" or self.document_id is not None):
            raise ValueError("Multi-document scope requires document mode without document_id")
        return self


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(default=DEFAULT_TITLE, min_length=1, max_length=100, pattern=r"^[^\x00\r\n]+$")


class ConversationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[^\x00\r\n]+$")
    pinned: StrictBool | None = None

    @model_validator(mode="after")
    def validate_patch(self):
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("Supply a title or pinned status")
        return self


class FeedbackUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feedback: Literal["helpful", "unhelpful"] | None


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    knowledge_base_id: UUID
    title: str
    pinned: bool
    message_count: int
    created_at: datetime
    updated_at: datetime


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    position: int
    role: Literal["user", "assistant"]
    content: str
    answered: bool | None
    bookmark_id: UUID | None = None
    feedback: Literal["helpful", "unhelpful"] | None
    mode: Literal["auto", "chat"] | None
    document_id: UUID | None
    scope: DocumentScope | None
    citations: list[Source]
    created_at: datetime


class TurnResponse(BaseModel):
    question: MessageResponse
    answer: MessageResponse
