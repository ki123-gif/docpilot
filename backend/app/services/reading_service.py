"""Read authorized documents and answer locally from their original passages."""
import re
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk, KnowledgeBase
from app.schemas.document import Digest
from app.schemas.rag import Answer, Source
from app.services.document_service import get_document
from app.services.lexical import analyze, code_pattern, normalize, wording_lookup
from app.services.reading_digest import extract

_SUMMARY = re.compile(
    r"(?:请|麻烦)?(?:你)?(?:帮我|给我)?(?:简要|简单|详细)?"
    r"(?:(?:总结|概括|概述|梳理|提炼)(?:一下|下)?(?:这[份篇个]|本篇|本)?"
    r"(?:文章|材料|文档|论文|报告|全文|pdf)?(?:的)?(?:主要内容|内容|要点|重点|大意)?|"
    r"(?:这[份篇个]|本篇|本)?(?:文章|材料|文档|论文|报告|全文|pdf)"
    r"(?:的)?(?:主要|都)?(?:讲了什么|讲的是什么|说了什么|内容是什么|要点是什么|摘要|总结)|"
    r"全文总结|文档摘要|summarize(?:this|the)?(?:pdf|document))"
)


def wants_summary(question: str) -> bool:
    return bool(_SUMMARY.fullmatch(re.sub(r"\s+", "", question.lower()).strip("，。！？?!.")))


def supported_questions(proposed: list[str], digest: Digest) -> list[str]:
    """Keep AI suggestions only when a searchable subject occurs in a reviewed excerpt."""
    verified = []
    for question in proposed:
        query = analyze(question)
        if query.phrases and all(any(phrase in normalize(p.text) for p in digest.points)
                                 for phrase in query.phrases):
            verified.append(question)
    if len(verified) < 3:
        verified.extend(digest.questions)
    return list(dict.fromkeys(verified))[:5]


def overview(db: Session, owner: UUID, base: UUID, document_id: UUID) -> Digest:
    document = get_document(db, owner, base, document_id)
    if document.status != "ready":
        raise HTTPException(409, "Document is not ready")
    chunks = db.scalars(select(DocumentChunk).where(
        DocumentChunk.document_id == document_id
    ).order_by(DocumentChunk.chunk_index)).all()
    return extract(chunks)


_ESCAPE = str.maketrans({c: "\\" + c for c in "\\`*_[]<>|~$#!&"})


def lookup_answer(question: str, sources: list[Source]) -> Answer | None:
    """Answer explicit wording lookups with a contiguous excerpt from one chunk."""
    lookup = wording_lookup(question)
    code = code_pattern(question)
    if not lookup or not (code or analyze(question).phrases):
        return None
    kind, phrase = lookup
    wanted = normalize(phrase)
    for source in sources:
        # A PDF line break may be in the middle of a word. Retain the exact
        # character span, never joining separate paragraphs, chunks or pages.
        pattern = (r"[^\r\n]+(?:\r?\n(?![ \t　]*\r?\n)[^\r\n]+)*"
                   if source.filename.lower().endswith(".pdf") else r"[^\r\n]+")
        for paragraph in re.finditer(pattern, source.text):
            body = paragraph.group()
            sentences = list(re.finditer(r"[^。！？!?；;]+[。！？!?；;]*", body))
            for i, match in enumerate(sentences):
                sentence = normalize(match.group())
                if wanted not in sentence or (code and not re.search(code, match.group().lower())):
                    continue
                if kind == "称谁为" and not re.search(r"[他她]是" + re.escape(wanted), sentence):
                    continue
                start = match.start()
                if sentence.startswith(("他", "她", "它")) or kind == "称谁为":
                    if i and len(sentences[i - 1].group().strip()) >= 4:
                        start = sentences[i - 1].start()
                    elif kind == "称谁为":
                        continue
                quote = body[start:match.end()].strip()
                # An exact sentence is enough for a verbatim lookup, not an identity.
                size = len(normalize(quote))
                if size > 320 or (size <= len(wanted) + 2 and not (
                    match.group().strip().endswith(("。", "！", "？")) and not code
                )):
                    continue
                citation = source.model_copy(update={"text": quote})
                return Answer(answer="**原文摘录**\n\n" + quote.translate(_ESCAPE),
                              answered=True, citations=[citation])
    return None


def summary_answer(db: Session, owner: UUID, base: UUID, document_id: UUID | None) -> Answer | None:
    if document_id is None:
        ids = db.scalars(select(Document.id).join(KnowledgeBase).where(
            KnowledgeBase.owner_id == owner, Document.knowledge_base_id == base,
            Document.status == "ready",
        ).limit(2)).all()
        if not ids:
            return None
        if len(ids) > 1:
            return Answer(answer="请打开「阅读与总结」，选中要总结的文档后再提问。", answered=False, citations=[])
        document_id = ids[0]
    doc = get_document(db, owner, base, document_id)
    digest = overview(db, owner, base, document_id)
    sources = [Source(document_id=doc.id, filename=doc.filename, similarity=None,
                      **p.model_dump(exclude={"topic"})) for p in digest.points]
    # Keep Markdown syntax embedded in the original PDF literal.
    unit = "页" if doc.filename.lower().endswith(".pdf") else "段"
    lines = [f"- 第 {p.page_number} {unit} · {p.text.translate(_ESCAPE)}" for p in digest.points]
    return Answer(
        answer=f"**全文要点** · 已分析 {digest.readable_pages} {unit}文字\n\n" + "\n".join(lines),
        answered=True, citations=sources,
    )
