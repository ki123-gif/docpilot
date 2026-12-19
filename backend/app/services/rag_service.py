import re
from time import monotonic
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Document, DocumentChunk, KnowledgeBase
from app.schemas.rag import Answer, IndexProgress, Question, Source
from app.services import model_client
from app.services.knowledge_base_service import get_knowledge_base


# Bound synchronous work per request. A successful batch survives retries.
INDEX_SECONDS = 30
BATCH_SIZE = 2


def _documents(owner_id: UUID, base_id: UUID):
    return (
        select(Document.id)
        .join(KnowledgeBase)
        .where(
            KnowledgeBase.owner_id == owner_id,
            KnowledgeBase.id == base_id,
            Document.status == "ready",
        )
    )


def index_chunks(db: Session, owner_id: UUID, base_id: UUID,
                 only: list[UUID] | None = None) -> IndexProgress:
    if get_knowledge_base(db, owner_id, base_id) is None:
        raise HTTPException(404, "Knowledge base not found")
    space = model_client.embedding_space()
    pending = (
        DocumentChunk.document_id.in_(_documents(owner_id, base_id)),
        or_(
            DocumentChunk.embedding.is_(None),
            DocumentChunk.embedding_space.is_distinct_from(space),
        ),
    )
    if only:
        pending += (DocumentChunk.document_id.in_(only),)
    deadline = monotonic() + INDEX_SECONDS
    indexed = 0
    while True:
        batch = db.execute(
            select(DocumentChunk.id, DocumentChunk.content)
            .where(*pending)
            .order_by(DocumentChunk.id)
            .limit(BATCH_SIZE)
        ).all()
        db.commit()
        if not batch:
            return IndexProgress(indexed=indexed, remaining=0)
        vectors = model_client.embed([row.content for row in batch])
        # Recheck ownership and pending status after the model call. Never recreate
        # deleted chunks or replace a vector already stored by a concurrent request.
        for row, vector in zip(batch, vectors, strict=True):
            saved = db.scalar(
                update(DocumentChunk)
                .where(DocumentChunk.id == row.id, *pending)
                .values(embedding=vector, embedding_space=space)
                .returning(DocumentChunk.id)
                .execution_options(synchronize_session=False)
            )
            if saved is not None:
                indexed += 1
        db.commit()
        if monotonic() >= deadline:
            break
    remaining = db.scalar(select(func.count()).select_from(DocumentChunk).where(*pending))
    return IndexProgress(indexed=indexed, remaining=remaining)


def search(db: Session, owner_id: UUID, base_id: UUID, request: Question,
           document_id: UUID | None = None, *, document_ids: list[UUID] | None = None) -> list[Source]:
    progress = (index_chunks(db, owner_id, base_id, only=document_ids) if document_ids
                else index_chunks(db, owner_id, base_id))
    if progress.remaining:
        raise HTTPException(
            409, {"message": "Run POST /index again to finish indexing.", "remaining": progress.remaining}
        )
    space = model_client.embedding_space()
    scope = (
        DocumentChunk.document_id.in_(_documents(owner_id, base_id)),
        DocumentChunk.embedding_space == space,
        DocumentChunk.embedding.is_not(None),
    )
    if document_id is not None:
        scope += (DocumentChunk.document_id == document_id,)
    if document_ids:
        scope += (DocumentChunk.document_id.in_(document_ids),)
    if db.scalar(select(DocumentChunk.id).where(*scope).limit(1)) is None:
        return []
    db.commit()
    query_vector = model_client.embed([request.question])[0]
    distance = DocumentChunk.embedding.cosine_distance(query_vector)
    order = (distance, DocumentChunk.id)
    if document_ids:
        # Rank within each document before comparing distances across documents.
        rank = func.row_number().over(partition_by=DocumentChunk.document_id, order_by=order)
        order = (rank, *order)
    rows = db.execute(
        select(
            DocumentChunk.id.label("chunk_id"),
            DocumentChunk.document_id,
            Document.filename,
            DocumentChunk.page_number,
            DocumentChunk.chunk_index,
            DocumentChunk.content.label("text"),
            (1.0 - distance).label("similarity"),
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(*scope)
        .order_by(*order)
        .limit(max(request.top_k, len(document_ids or [])))
    ).mappings().all()
    db.commit()
    threshold = get_settings().rag_min_similarity
    return [Source.model_validate(row) for row in rows if row["similarity"] >= threshold]


def insufficient_answer() -> Answer:
    return Answer(answer="当前知识库中没有找到足够的原文依据。", answered=False, citations=[])


def grounded_answer(result: model_client.ModelAnswer, sources: list[Source]) -> Answer:
    # Only PostgreSQL supplies source metadata. Accept exact quotes from this
    # request's retrieved chunks, never file names or page IDs from the model.
    if not result.answer or not result.quotes or re.search(r"\[\d+\]|【\d+】", result.answer):
        return insufficient_answer()
    citations = []
    for quote in dict.fromkeys(result.quotes):
        match = next((item for item in sources if quote in item.text), None)
        if match is None or not quote.strip() or (len(quote) < 4 and quote != match.text):
            return insufficient_answer()
        citations.append(match.model_copy(update={"text": quote}))
    answer = result.answer
    evidence = " ".join(source.text for source in citations)
    numbers = set(re.findall(r"\d+(?:\.\d+)?", answer))
    if not numbers.issubset(re.findall(r"\d+(?:\.\d+)?", evidence)) or re.fullmatch(r"[\d.,%]+", answer):
        # Keep units and avoid silently substituting model-generated numbers.
        answer = evidence
    return Answer(answer=answer, answered=True, citations=citations)


def ask(db: Session, owner_id: UUID, base_id: UUID, request: Question) -> Answer:
    return answer_from_sources(request.question, search(db, owner_id, base_id, request))


def answer_from_sources(question: str, sources: list[Source]) -> Answer:
    if not sources:
        return insufficient_answer()
    result = model_client.generate_answer(question, [item.text for item in sources])
    return grounded_answer(result, sources)
