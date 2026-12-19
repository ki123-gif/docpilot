"""Extractive document overview. No network calls for reading or summarizing locally."""
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from math import sqrt
import re
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk, KnowledgeBase
from app.schemas.document import Digest, Passage, Section
from app.schemas.rag import Answer, Source
from app.services.document_service import get_document

# Full sentences or bounded exact subspans. Never join across a page or invent a page number.
_SENTENCES = re.compile(r"[^\n。！？!?；;]{1,160}?(?:[。！？!?；;]+|(?<=\.)(?=\s)|(?=\n|$))|[^\n。！？!?；;]{1,160}")
_TERMS = re.compile(r"[\u3400-\u9fff]{2,}|[a-zA-Z0-9]{2,}")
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


def _terms(text: str):
    for word in _TERMS.findall(text.lower()):
        if word[0].isascii():
            yield word
        else:
            for i in range(len(word) - 1):
                yield word[i:i + 2]


def _topic(text: str) -> str:
    text = re.sub(r"^(?:第[一二三四五六七八九十\d]+[章节条]|\d+[、.])\s*", "", text)
    text = re.sub(r"^(?:本页|本文|本章|本节)(?:主要)?(?:介绍|讨论|说明|阐述)(?:了)?", "", text) or text
    head = re.split(r"[，,：:。；;（(]|应当|必须|包括|可以|不得|需要|主要|分为|是指|为\s*\d", text)[0]
    return (head.strip() or text.strip())[:20].strip()


def _questions(points: list[Passage]) -> list[str]:
    questions = []
    seen = set()
    for point in sorted(points, key=lambda p: not bool(re.search(r"\d|必须|不得|包括", p.text))):
        if point.topic in seen:
            continue
        seen.add(point.topic)
        text = point.text
        number = re.match(r"(.{2,26}?)(?:为|是|最多|不超过|共|可达|至少)\s*\d", text)
        if number:
            question = number[1] + ("是多久？" if number[1].endswith(("期限", "时长", "周期")) else "是多少？")
        elif "包括" in text:
            question = text.split("包括", 1)[0][:25] + "包括哪些内容？"
        elif "不得" in text or "必须" in text:
            question = f"关于“{point.topic}”，有哪些限制或要求？"
        else:
            question = f"文中如何描述“{point.topic}”？"
        if question not in questions:
            questions.append(question)
    topic = points[0].topic
    for q in ("这份文档主要讲了什么？", f"关于“{topic}”，文中有哪些具体信息？",
              f"第 {points[-1].page_number} 页有哪些要点？"):
        if len(questions) >= 3:
            break
        if q not in questions:
            questions.append(q)
    return questions[:5]


_HEADING = re.compile(
    r"^(?:#{1,6}\s+|第[一二三四五六七八九十百零\d]+[章篇节部]|[一二三四五六七八九十]+、|"
    r"\d+(?:\.\d+){0,3}[、. ]\s*|(?:chapter|section)\s+\d+|摘要$|结论$|引言$|abstract$|conclusion$)",
    re.IGNORECASE,
)


def _outline(chunks: Sequence[DocumentChunk]) -> list[Section]:
    sections = []
    seen = set()
    for chunk in chunks:
        for line in chunk.content.splitlines():
            title = line.strip()
            if (2 <= len(title) <= 54 and title not in seen and _HEADING.match(title)
                    and not re.search(r"[。？！；]|\.{3,}|…{2,}", title)):
                sections.append(Section(title=title, page_number=chunk.page_number))
                seen.add(title)
                if len(sections) == 80:
                    return sections
    return sections


def _preview(points: list[Passage]) -> str:
    # Keep the beginning, middle and end in the short preview of a long document.
    sample = points if len(points) <= 3 else [points[0], points[len(points) // 2], points[-1]]
    return " ".join(p.text if p.text.endswith(tuple("。！？.!?")) else p.text + "。" for p in sample)


@dataclass
class Candidate:
    chunk: DocumentChunk
    text: str
    score: float


def extract(chunks: Sequence[DocumentChunk]) -> Digest:
    """Rank by recurring terms, spread picks through the text, suppress running headers."""
    if not chunks:
        raise HTTPException(409, "Document has no readable chunks")
    counts = Counter(term for c in chunks for term in _terms(c.content))
    pages = list(dict.fromkeys(c.page_number for c in chunks))
    groups = min(8, len(pages))
    region = {page: i * groups // len(pages) for i, page in enumerate(pages)}
    candidates: list[list[Candidate]] = [[] for _ in range(groups)]
    # Keep only a handful per chunk even on the 2M character boundary.
    for chunk in chunks:
        best = []
        for match in _SENTENCES.finditer(chunk.content):
            text = match.group().strip()
            if len(text) < 4 or text.isdigit():
                continue
            terms = set(_terms(text))
            score = sum(min(counts[t], 24) for t in terms) / sqrt(max(1, len(terms)))
            if len(text) < 12 or len(text) > 130:
                score *= 0.6
            if text.endswith(("。", ".", "！", "？")):
                score *= 1.2
            best.append(Candidate(chunk, text, score))
        if not best:
            best.append(Candidate(chunk, chunk.content[:160], 0))
        candidates[region[chunk.page_number]].extend(
            sorted(best, key=lambda x: -x.score)[:6]
        )
    repeats = Counter(x.text for group in candidates for x in group)
    chosen: list[Candidate] = []

    def pick(pool):
        for item in sorted(pool, key=lambda x: -x.score / repeats[x.text]):
            if any(item.text in c.text or c.text in item.text for c in chosen):
                continue
            chosen.append(item)
            return

    for group in candidates:
        pick(group)
    pool = [x for group in candidates for x in group]
    while len(chosen) < 5:
        before = len(chosen)
        pick(pool)
        if before == len(chosen):
            break
    chosen.sort(key=lambda x: (x.chunk.chunk_index, x.chunk.content.index(x.text)))
    points = [
        Passage(chunk_id=x.chunk.id, chunk_index=x.chunk.chunk_index,
                page_number=x.chunk.page_number, text=x.text, topic=_topic(x.text))
        for x in chosen
    ]
    return Digest(readable_pages=len(pages), points=points, questions=_questions(points),
                  overview=_preview(points), outline=_outline(chunks))


def overview(db: Session, owner: UUID, base: UUID, document_id: UUID) -> Digest:
    document = get_document(db, owner, base, document_id)
    if document.status != "ready":
        raise HTTPException(409, "Document is not ready")
    chunks = db.scalars(select(DocumentChunk).where(
        DocumentChunk.document_id == document_id
    ).order_by(DocumentChunk.chunk_index)).all()
    digest = extract(chunks)
    if not document.filename.lower().endswith(".pdf"):
        digest.questions = [re.sub(r"^第 (\d+) 页", r"第 \1 段", q) for q in digest.questions]
    return digest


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
    escape = str.maketrans({c: "\\" + c for c in "\\`*_[]<>|~$"})
    unit = "页" if doc.filename.lower().endswith(".pdf") else "段"
    lines = [f"- 第 {p.page_number} {unit} · {p.text.translate(escape)}" for p in digest.points]
    return Answer(
        answer=f"**全文要点** · 已分析 {digest.readable_pages} {unit}文字\n\n" + "\n".join(lines),
        answered=True, citations=sources,
    )
