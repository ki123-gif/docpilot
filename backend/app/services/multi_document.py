"""Owner-scoped joint Q&A and local, evidence-only document comparisons."""

import re
from collections import defaultdict
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document, KnowledgeBase
from app.schemas.conversation import DocumentScope
from app.schemas.rag import Answer, Question, Source
from app.services import lexical, model_client, rag_service, reading_service


def documents(db: Session, owner: UUID, base: UUID, scope: DocumentScope, *, lock: bool = False):
    statement = select(Document.id, Document.filename).join(KnowledgeBase).where(
        KnowledgeBase.owner_id == owner, Document.knowledge_base_id == base,
        Document.status == "ready", Document.id.in_(scope.ids),
    ).order_by(Document.id)
    if lock:
        statement = statement.with_for_update(read=True, of=Document)
    found = {row.id: row.filename for row in db.execute(statement)}
    if len(found) != len(scope.ids):
        raise HTTPException(404, "Selected document not available")
    return {key: found[key] for key in scope.ids}


def _literal(text: str) -> str:
    return re.sub(r"([\\\x60*_\[\]<>|~$])", r"\\\1", " ".join(text.splitlines()))


def _summary(db: Session, owner: UUID, base: UUID, names: dict[UUID, str]):
    result = []
    for key, name in names.items():
        digest = reading_service.overview(db, owner, base, key)
        points = digest.points
        if len(points) > 3:
            points = [points[0], points[len(points) // 2], points[-1]]
        result.extend(Source(document_id=key, filename=name, similarity=None,
                             **item.model_dump(exclude={"topic"})) for item in points)
    return result


def _excerpts(query: str, sources: list[Source]) -> list[Source]:
    """Choose short verbatim sentences, preferring question terms, in each ranked excerpt."""
    terms = set(lexical.terms(query))
    seen = set()
    result = []
    for source in sources:
        candidates = [
            s for s in lexical.sentences(source.text) if s and (source.document_id, s) not in seen
        ]
        if not candidates:
            continue
        text = max(candidates, key=lambda s: (
            len(terms.intersection(lexical.terms(s))),
            bool(re.search(r"\d", s)), len(s) >= 10,
        ))
        seen.add((source.document_id, text))
        result.append(source.model_copy(update={"text": text}))
    return result


def _observations(groups: dict[UUID, list[Source]]) -> list[str]:
    # Only compare numbers with a matching label AND unit. Do not infer a
    # contradiction from unrelated measurements or from missing evidence.
    values = defaultdict(dict)
    shared = defaultdict(set)
    measure = re.compile(
        r"([\u3400-\u9fffA-Za-z]{2,32}?)(?:为|是|[:：]|=)\s*"
        r"(\d+(?:\.\d+)?)\s*(个工作日|工作日|小时|分钟|个月|万元|元|天|日|年|次|件|本|%)"
    )
    for i, items in enumerate(groups.values()):
        for source in items:
            shared[source.text].add(i)
            for label, value, unit in measure.findall(source.text):
                # Keep the subject in the evidence, align only an explicit metric after 的.
                metric = label.rsplit("的", 1)[-1]
                if len(metric) < 2 or metric in {"数量", "时间", "价格", "期限", "比例"}:
                    metric = label
                values[metric, unit].setdefault(i, set()).add(value)
    notes = []
    labels = "甲乙丙丁"
    for (label, unit), data in values.items():
        if len(data) < 2 or any(len(v) != 1 for v in data.values()):
            continue
        pairs = [(labels[i], next(iter(v))) for i, v in data.items()]
        if len({value for _, value in pairs}) == 1:
            notes.append("、".join(k for k, _ in pairs) + f"摘录中的“{label}”均为 {pairs[0][1]} {unit}。")
        else:
            notes.append(f"“{label}”的数值有差异，" + "，".join(f"{k}为 {v} {unit}" for k, v in pairs) + "。请核对各自适用条件。")
    for text, indices in shared.items():
        if len(text) >= 6 and len(indices) > 1:
            notes.append("、".join(labels[i] for i in sorted(indices)) + "均提到“" + _literal(text) + "”。")
            break
    return notes[:4]


def _table(names: dict[UUID, str], sources: list[Source], *, compare: bool) -> Answer:
    groups = {key: [s for s in sources if s.document_id == key] for key in names}
    count = sum(bool(group) for group in groups.values())
    if not count:
        return Answer(answer="所选文档中没有找到足够依据，请换个关键词。", answered=False, citations=[])
    title = "文档对比" if compare else "分文档摘录"
    lines = [f"**{title}** · {count}/{len(names)} 份有依据"]
    if count >= 2:
        notes = _observations(groups)
        if notes:
            lines += ["", *["- " + line for line in notes]]
        elif compare:
            lines += ["", "以下按文档并列相关原文，未识别到可直接比较的同名数值或相同句子。"]
    if count < len(names):
        lines += ["", "部分文档缺少匹配原文，不能据此判断其中没有相关规定。"]
    lines += ["", "| 文档 | 相关原文 |", "| --- | --- |"]
    for label, (key, name) in zip("甲乙丙丁", names.items(), strict=False):
        text = "　".join(_literal(s.text) for s in groups[key]) or "未找到足够依据"
        lines.append(f"| {label} · {_literal(name)} | {text} |")
    return Answer(answer="\n".join(lines), answered=True,
                  citations=[s for group in groups.values() for s in group])


def answer(db: Session, owner: UUID, base: UUID, scope: DocumentScope, query: str, top_k: int) -> Answer:
    names = documents(db, owner, base, scope)
    overview = re.sub(r"\s+", "", query).strip("。？！?!") in {
        "对比所选文档的主要异同", "这些文档有哪些异同", "对比分析", "对比这几份文档", "对比", "比较",
    } or reading_service.wants_summary(query)
    if scope.task == "compare" and overview:
        return _table(names, _summary(db, owner, base, names), compare=True)

    db.commit()
    request = Question(question=query, top_k=top_k)
    sources = rag_service.search(db, owner, base, request, document_ids=scope.ids)
    db.commit()
    if scope.task == "compare":
        return _table(names, _excerpts(query, sources), compare=True)

    # One joint model call. Do not include file names, ids or metadata.
    if not sources:
        return rag_service.insufficient_answer()
    prompt = "综合各份材料作答，分别逐字引用相关依据，不推断缺失的信息。\n" + query
    # "Respectively" follows the user's selection, not the retrieval scores.
    passages = [
        f"材料{label}原文\n{source.text}"
        for label, key in zip("甲乙丙丁", scope.ids, strict=False)
        for source in sources if source.document_id == key
    ]
    model = model_client.generate_answer(prompt, passages, joint=True)
    result = rag_service.grounded_answer(model, sources, query)
    cited = {s.document_id for s in result.citations}
    if result.answered and cited == set(names):
        return result

    # Never present an unverified synthesis. Recover exact sentences only when
    # both retrieval and meaningful words from the question support them.
    terms = set(lexical.terms(query)) - {
        "多少", "分别", "文档", "内容", "哪些", "问题", "什么", "如何", "要求", "规定", "the", "what",
    }
    verified = list(result.citations)
    for item in _excerpts(query, sources):
        overlap = terms.intersection(lexical.terms(item.text))
        if (item.document_id not in cited and overlap and rag_service.supports_measure(query, item.text) and
                (len(overlap) >= 2 or any(word.isascii() and len(word) >= 4 for word in overlap))):
            verified.append(item)
            cited.add(item.document_id)
    if not verified:
        return rag_service.insufficient_answer()
    evidence = _table(names, verified, compare=False)
    evidence.answer = "模型未给出可完整核验的联合回答，以下列出与问题匹配的原文。\n\n" + evidence.answer
    return evidence
