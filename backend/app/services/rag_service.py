import re
from time import monotonic
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Integer, case, cast, false, func, literal, or_, select, true, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Document, DocumentChunk, KnowledgeBase
from app.schemas.rag import Answer, IndexProgress, Question, Source
from app.services import model_client, reading_service
from app.services.knowledge_base_service import get_knowledge_base
from app.services.lexical import SPACING, analyze, code_pattern
from app.services.measurements import checked_answer, supports_measure as supports_measure


# Bound synchronous work per request. A successful batch survives retries.
INDEX_SECONDS = 30
BATCH_SIZE = 2
MAX_KEYWORD_BONUS = 0.08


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


def _ranked_chunks(scope, query_vector, question: str, balanced: bool):
    """Rank the whole authorized scope before the limit, including weak vector hits."""
    query = analyze(question)
    distance = DocumentChunk.embedding.cosine_distance(query_vector)
    # Calculate vector scores and normalize text once per eligible chunk. Only IDs
    # and scores leave this stage; source text is fetched verbatim for finalists.
    code = code_pattern(question)
    if code:
        # A near-identical equipment code is not evidence for a literal lookup.
        scope = (*scope, func.lower(DocumentChunk.content).regexp_match(code))
    # Case folding cannot affect an all-Han match. Strip the same characters as
    # lexical.normalize, using PostgreSQL's fast substring search for each one.
    body = DocumentChunk.content
    if not all(re.fullmatch(r"[\u3400-\u9fff]+", t) for t in (*query.phrases, *query.terms)):
        body = func.lower(body)
    for char in SPACING:
        body = func.replace(body, char, "")
    candidates = select(
        DocumentChunk.id, DocumentChunk.document_id,
        (1.0 - distance).label("similarity"),
        body.label("body"),
    ).where(*scope).cte("candidates").prefix_with("MATERIALIZED")
    c = candidates.c
    exact = true() if code else or_(false(), *(func.strpos(c.body, p) > 0 for p in query.phrases))
    hits = sum((cast(func.strpos(c.body, t) > 0, Integer) for t in query.terms), literal(0))
    # Never discard exact hits. For all other chunks even full coverage
    # cannot bridge a gap larger than the maximum possible bonus.
    threshold = get_settings().rag_min_similarity
    possible = (c.similarity + MAX_KEYWORD_BONUS >= threshold) | exact
    scored = select(
        c.id, c.document_id, c.similarity, exact.label("exact"), hits.label("hits"),
    ).where(possible).cte("scored").prefix_with("MATERIALIZED")
    s = scored.c
    # At least three distinct matches and 2/3 coverage are needed for any
    # relaxation. The API continues to expose the original cosine similarity.
    count = max(len(query.terms), 1)
    coverage = s.hits * (1.0 / count)
    strong = (s.hits >= 3) & (s.hits * 3 >= count * 2)
    bonus = case((strong, MAX_KEYWORD_BONUS * coverage), else_=0.0)
    eligible = s.exact | (s.similarity + bonus >= threshold)
    order = (s.exact.desc(), (s.similarity + 0.12 * coverage).desc(), s.id)
    if balanced:
        rank = func.row_number().over(partition_by=s.document_id, order_by=order)
        order = (rank, *order)
    return (
        select(
            s.id.label("chunk_id"), s.document_id, Document.filename,
            DocumentChunk.page_number, DocumentChunk.chunk_index,
            DocumentChunk.content.label("text"), s.similarity,
        )
        .select_from(scored)
        .join(DocumentChunk, DocumentChunk.id == s.id)
        .join(Document, Document.id == s.document_id)
        .where(eligible)
        .order_by(*order)
    )


def search(db: Session, owner_id: UUID, base_id: UUID, request: Question,
           document_id: UUID | None = None, *, document_ids: list[UUID] | None = None) -> list[Source]:
    # Index only the same sources we will search, including single-document reading.
    selected = [document_id] if document_id is not None else document_ids
    progress = index_chunks(db, owner_id, base_id, only=selected)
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
    ranked = _ranked_chunks(scope, query_vector, request.question, balanced=bool(document_ids))
    rows = db.execute(ranked.limit(max(request.top_k, len(document_ids or [])))).mappings().all()
    db.commit()
    return [Source.model_validate(row) for row in rows]


def insufficient_answer() -> Answer:
    return Answer(answer="当前知识库中没有找到足够的原文依据。", answered=False, citations=[])


# A typesetter may break immediately before a number or its Chinese unit.
# Never stitch separate digits together into a new number.
_PDF_WRAP = re.compile(
    r"(?<=[\u3400-\u9fff])[ \t　]*\r?\n[ \t　]*(?=[\u3400-\u9fff0-9])|"
    r"(?<=[0-9])[ \t　]*\r?\n[ \t　]*(?=[\u3400-\u9fff])"
)


def _citation(quote: str, sources: list[Source]) -> Source | None:
    if not quote.strip():
        return None
    for source in sources:
        if quote in source.text and (len(quote) >= 4 or quote == source.text):
            return source.model_copy(update={"text": quote})

    # A PDF renderer may wrap a Chinese sentence mid-word. Only recover whole
    # sentences. Map back to the original span, including every original newline.
    if not quote.endswith(("。", "！", "？")) or len(quote) < 4:
        return None
    for source in sources:
        if not source.filename.lower().endswith(".pdf") or "\n" not in source.text:
            continue
        wraps = {i for m in _PDF_WRAP.finditer(source.text) for i in range(*m.span())}
        offsets = [i for i in range(len(source.text)) if i not in wraps]
        joined = "".join(source.text[i] for i in offsets)
        start = joined.find(quote)
        if start < 0 or (start and joined[start - 1] not in "。！？\n"):
            continue
        original = source.text[offsets[start]:offsets[start + len(quote) - 1] + 1]
        return source.model_copy(update={"text": original})
    return None


def grounded_answer(result: model_client.ModelAnswer, sources: list[Source], question: str = "") -> Answer:
    # Only PostgreSQL supplies source metadata. Accept exact quotes from this
    # request's retrieved chunks, never file names or page IDs from the model.
    if not result.answer or not result.quotes or re.search(r"\[\d+\]|【\d+】", result.answer):
        return insufficient_answer()
    citations = []
    for quote in dict.fromkeys(result.quotes):
        citation = _citation(quote, sources)
        if citation is None:
            return insufficient_answer()
        citations.append(citation)
    quotes = [source.text for source in citations]
    answer = checked_answer(question, result.answer, quotes)
    if answer is None:
        return insufficient_answer()
    evidence = " ".join(quotes)
    numbers = set(re.findall(r"\d+(?:\.\d+)?", answer))
    if not numbers.issubset(re.findall(r"\d+(?:\.\d+)?", evidence)) or re.fullmatch(r"[\d.,%]+", answer):
        # Keep units and avoid silently substituting model-generated numbers.
        answer = evidence
    return Answer(answer=answer, answered=True, citations=citations)


def ask(db: Session, owner_id: UUID, base_id: UUID, request: Question) -> Answer:
    sources = search(db, owner_id, base_id, request)
    return reading_service.lookup_answer(request.question, sources) or answer_from_sources(request.question, sources)


def answer_from_sources(question: str, sources: list[Source]) -> Answer:
    if not sources:
        return insufficient_answer()
    result = model_client.generate_answer(question, [item.text for item in sources])
    return grounded_answer(result, sources, question)
