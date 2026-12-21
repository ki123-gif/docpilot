from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    knowledge_base_id: UUID
    filename: str
    size_bytes: int
    status: Literal["processing", "ready", "failed"]
    task: Literal["queued", "parsing", "indexing", "retry_wait", "failed", "cancelled", "completed"] | None
    indexed_chunks: int
    retry_count: int
    error_message: str | None
    ocr_pages: list[int]
    page_count: int
    chunk_count: int
    created_at: datetime
    updated_at: datetime


class ChunkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    chunk_index: int
    page_number: int
    content: str


class Passage(BaseModel):
    chunk_id: UUID
    chunk_index: int
    page_number: int
    topic: str
    text: str


class Section(BaseModel):
    title: str
    page_number: int


class Digest(BaseModel):
    overview: str
    outline: list[Section]
    readable_pages: int
    points: list[Passage]
    questions: list[str]


class Synthesis(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str
    questions: list[str]
