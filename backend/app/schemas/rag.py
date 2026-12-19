from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=600, pattern=r"^[^\x00]+$")
    top_k: int = Field(default=4, ge=1, le=6)


class IndexProgress(BaseModel):
    indexed: int
    remaining: int


class Source(BaseModel):
    chunk_id: UUID
    document_id: UUID
    filename: str
    page_number: int
    chunk_index: int
    similarity: float | None  # Extractive summaries do not use cosine similarity.
    text: str


class Answer(BaseModel):
    answer: str
    answered: bool
    citations: list[Source]
