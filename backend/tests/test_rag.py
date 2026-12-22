import os
import socket
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Document, DocumentChunk
from app.schemas.document import Synthesis
from app.schemas.rag import Question, Source
from app.services import model_client, rag_service
from app.services.rag_service import grounded_answer


BASE = "/api/v1/knowledge-bases"
QUESTION = {"question": "试用期员工的借阅期限是多久？"}
POLICY = "试用期员工的借阅期限为 28 天。"
local_models = pytest.mark.skipif(
    os.getenv("DOCPILOT_TEST_MODELS") != "1",
    reason="Start run_models.py and set DOCPILOT_TEST_MODELS=1 to run local inference.",
)


@pytest.fixture
def library(client, owner, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "embedding_base_url", "http://127.0.0.1:18181/v1")
    monkeypatch.setattr(settings, "llm_base_url", "http://127.0.0.1:18182/v1")
    monkeypatch.setattr(settings, "embedding_api_key", None)
    monkeypatch.setattr(settings, "llm_api_key", None)
    headers = owner[1]
    created = client.post(BASE, headers=headers, json={"name": "Library"})
    assert created.status_code == 201
    return f"{BASE}/{created.json()['id']}", headers


def seed_document(connection, path, pages, status="ready"):
    doc_id = uuid4()
    connection.execute(
        Document.__table__.insert().values(
            id=doc_id, knowledge_base_id=UUID(path.split("/")[-1]),
            filename="借阅政策.pdf", size_bytes=1200, status=status,
            page_count=len(pages), chunk_count=len(pages),
        )
    )
    connection.execute(
        DocumentChunk.__table__.insert(),
        [
            {"document_id": doc_id, "chunk_index": i, "page_number": i + 1, "content": text}
            for i, text in enumerate(pages)
        ],
    )
    connection.commit()
    return doc_id


def test_rag_requires_current_owner(client, library, other):
    path, _ = library
    for route in ("index", "search", "ask"):
        payload = {} if route == "index" else QUESTION
        assert client.post(f"{path}/{route}", json=payload).status_code == 401
        result = client.post(f"{path}/{route}", json=payload, headers=other[1])
        assert result.status_code == 404


def test_empty_or_failed_documents_cannot_answer(client, library, connection):
    path, headers = library
    seed_document(connection, path, [POLICY], status="failed")
    assert client.post(path + "/index", headers=headers).json() == {"indexed": 0, "remaining": 0}
    assert client.post(path + "/search", headers=headers, json=QUESTION).json() == []
    answer = client.post(path + "/ask", headers=headers, json=QUESTION).json()
    assert not answer["answered"] and answer["citations"] == []


def test_bulk_index_maps_vectors_and_preserves_racing_write(client, library, connection, monkeypatch):
    path, headers = library
    pages = [f"page-{i}" for i in range(9)]
    seed_document(connection, path, pages)
    batches = []

    def embed(items):
        assert not connection.in_transaction()
        batches.append(items)
        if len(batches) == 1:
            # A concurrent request has finished the first chunk during inference.
            connection.execute(update(DocumentChunk).where(DocumentChunk.content == items[0])
                               .values(embedding=[99.0, 1.0], embedding_space=model_client.embedding_space()))
            connection.commit()
        return [[float(pages.index(item)), 1.0] for item in items]

    monkeypatch.setattr(model_client, "embed", embed)
    response = client.post(path + "/index", headers=headers)
    assert response.json() == {"indexed": 8, "remaining": 0}
    assert list(map(len, batches)) == [8, 1]
    rows = connection.execute(select(DocumentChunk.content, DocumentChunk.embedding)).all()
    for content, vector in rows:
        assert vector[0] == (99 if content == batches[0][0] else pages.index(content))


def test_indexed_search_releases_connection_and_respects_empty_scope(
        client, owner, library, connection, monkeypatch):
    path, headers = library
    doc = seed_document(connection, path, [POLICY])
    args = (UUID(owner[0]), UUID(path.split("/")[-1]), Question(**QUESTION))
    calls = []

    def embed(items):
        assert not connection.in_transaction()
        calls.extend(items)
        return [[1.0, 0.0] for _ in items]

    monkeypatch.setattr(model_client, "embed", embed)
    with Session(connection) as db:
        assert rag_service.search(db, *args, document_ids=[]) == []
        assert calls == []
        assert client.post(path + "/index", headers=headers).json()["indexed"] == 1
        statements = []

        def record(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", record)
        try:
            results = rag_service.search(db, *args, document_ids=[doc])
        finally:
            event.remove(connection, "before_cursor_execute", record)
        assert len(statements) == 2
        assert calls == [POLICY, QUESTION["question"]]
        assert results[0].text == POLICY


def test_question_validation(client, library):
    path, headers = library
    for body in ({"question": "   "}, {"question": "x" * 601}, {**QUESTION, "top_k": 99},
                 {**QUESTION, "owner_id": str(uuid4())}):
        assert client.post(path + "/ask", headers=headers, json=body).status_code == 422


def test_only_verbatim_evidence_can_be_cited():
    source = Source(
        chunk_id=uuid4(), document_id=uuid4(), filename="policy.pdf", page_number=3,
        chunk_index=4, similarity=0.9, text=POLICY,
    )
    for quotes in ([], [""], ["试用期员工可以借书 99 天。"], [POLICY, "不存在的引文"]):
        result = grounded_answer(model_client.ModelAnswer(answer="99 天", quotes=quotes), [source])
        assert not result.answered and not result.citations
    corrected = grounded_answer(model_client.ModelAnswer(answer="可借 99 天", quotes=[POLICY]), [source])
    assert corrected.answer == POLICY
    assert corrected.citations == [source]


def test_index_failure_does_not_corrupt_chunks(client, library, connection, monkeypatch):
    path, headers = library
    seed_document(connection, path, [POLICY])
    with socket.socket() as offline:
        offline.bind(("127.0.0.1", 0))
        port = offline.getsockname()[1]
        monkeypatch.setattr(get_settings(), "embedding_base_url", f"http://127.0.0.1:{port}/v1")
        response = client.post(path + "/index", headers=headers)
    assert response.status_code == 503
    assert connection.scalar(select(DocumentChunk.content)) == POLICY
    assert connection.scalar(select(DocumentChunk.embedding)) is None


@local_models
def test_real_model_retrieval_answer_and_deletion(client, library, connection, other):
    path, headers = library
    doc_id = seed_document(connection, path, ["员工食堂每日供应早餐。", POLICY])
    for account in (headers, other[1]):
        second = client.post(BASE, headers=account, json={"name": "Private"}).json()
        private = f"{BASE}/{second['id']}"
        seed_document(connection, private, ["试用期员工的借阅期限为 90 天。"])
        assert client.post(private + "/index", headers=account).json()["indexed"] == 1
    hits = client.post(path + "/search", headers=headers, json=QUESTION)
    assert hits.status_code == 200, hits.text
    assert hits.json()[0]["text"] == POLICY
    assert all(hit["document_id"] == str(doc_id) for hit in hits.json())
    assert client.post(path + "/index", headers=headers).json() == {"indexed": 0, "remaining": 0}
    response = client.post(path + "/ask", headers=headers, json=QUESTION)
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["answered"] and "28" in answer["answer"] and "90" not in answer["answer"]
    citation = answer["citations"][0]
    assert citation["text"] in POLICY and citation["page_number"] == 2
    assert citation["filename"] == "借阅政策.pdf" and citation["document_id"] == str(doc_id)
    assert citation["chunk_id"] == hits.json()[0]["chunk_id"]
    assert client.delete(f"{path}/documents/{doc_id}", headers=headers).status_code == 204
    assert not client.post(path + "/ask", headers=headers, json=QUESTION).json()["answered"]


@local_models
def test_reindex_legacy_chunks_and_handle_dimension_mismatch(client, library, connection, monkeypatch):
    path, headers = library
    seed_document(connection, path, [POLICY])
    monkeypatch.setattr(get_settings(), "embedding_dimensions", 12)
    assert client.post(path + "/index", headers=headers).status_code == 502
    monkeypatch.setattr(get_settings(), "embedding_dimensions", 1024)
    assert client.post(path + "/index", headers=headers).json() == {"indexed": 1, "remaining": 0}
    assert connection.scalar(select(func.vector_dims(DocumentChunk.embedding))) == 1024
    connection.execute(update(DocumentChunk).values(embedding_space="previous-model"))
    connection.commit()
    assert client.post(path + "/index", headers=headers).json() == {"indexed": 1, "remaining": 0}
    question = {"question": "火星距离地球有多远？"}
    response = client.post(path + "/ask", headers=headers, json=question)
    assert response.status_code == 200
    assert not response.json()["answered"] and response.json()["citations"] == []


@local_models
def test_large_index_resumes_without_partial_answers(client, library, connection, monkeypatch):
    path, headers = library
    seed_document(connection, path, [f"第{i}条记录" for i in range(19)])
    with monkeypatch.context() as limited:
        limited.setattr(rag_service, "INDEX_SECONDS", 0)
        response = client.post(path + "/ask", headers=headers, json=QUESTION)
    assert response.status_code == 409
    remaining = 19 - rag_service.MAX_BATCH_SIZE
    assert response.json()["detail"]["remaining"] == remaining
    assert client.post(path + "/index", headers=headers).json() == {"indexed": remaining, "remaining": 0}
    assert connection.scalar(select(func.count(DocumentChunk.embedding))) == 19


@local_models
def test_relevant_process_question_and_unsupported_benefit(client, library, connection):
    path, headers = library
    seed_document(connection, path, ["员工每年有十五天带薪年假，申请时需提前三个工作日提交。"])
    result = client.post(path + "/ask", headers=headers, json={"question": "如何申请年假？"})
    assert result.status_code == 200
    assert result.json()["answered"] and "提前" in result.json()["answer"]
    missing = client.post(path + "/ask", headers=headers, json={"question": "员工离职后是否有补偿？"})
    assert missing.status_code == 200
    assert not missing.json()["answered"] and missing.json()["citations"] == []


def test_reader_queries_only_the_selected_pdf(client, library, connection, monkeypatch):
    path, headers = library
    doc1 = seed_document(connection, path, ["第一份资料"])
    other = seed_document(connection, path, ["第二份资料"])
    thread = client.post(path + "/conversations", headers=headers, json={}).json()["id"]
    url = f"{path}/conversations/{thread}/messages"
    embedded = []

    def embed(items):
        embedded.extend(items)
        return [[1.0, 0.0] for _ in items]

    monkeypatch.setattr(model_client, "embed", embed)

    def generate(q, passages):
        assert passages == ["第一份资料"]
        return model_client.ModelAnswer(answer=passages[0], quotes=passages)

    monkeypatch.setattr(model_client, "generate_answer", generate)
    response = client.post(url, headers=headers, json={**QUESTION, "document_id": str(doc1)})
    assert response.json()["answer"]["citations"][0]["document_id"] == str(doc1)
    assert embedded == ["第一份资料", QUESTION["question"]]
    assert connection.scalar(select(DocumentChunk.embedding).where(DocumentChunk.document_id == other)) is None
    assert client.post(path + "/index", headers=headers).json() == {"indexed": 1, "remaining": 0}
    assert client.post(url, headers=headers, json={**QUESTION, "document_id": str(uuid4())}).status_code == 404


def _with_scores(monkeypatch, scores):
    """Cosine to the query [1, 0] equals the specified first component."""
    def embed(texts):
        values = [scores.get(text, 1.0) for text in texts]
        return [[score, (1 - score ** 2) ** 0.5] for score in values]

    monkeypatch.setattr(model_client, "embed", embed)


def test_literal_beats_vector_limit_without_changing_evidence(client, library, connection, monkeypatch, other):
    path, headers = library
    question = "“她是航天测绘的先行者”这句话是什么意思？"
    phrase = "她是航天测绘的先行者"
    quote = "她是航天\n测绘的先行者。"
    passage = "李教授主持了研究。" + quote
    distractors = [f"实验项目进展第{i}期。" for i in range(7)]
    doc_id = seed_document(connection, path, [*distractors, passage])
    seed_document(connection, path, [phrase], status="failed")
    for account in [headers, other[1]]:
        foreign = client.post(BASE, json={"name": "Other"}, headers=account).json()
        seed_document(connection, f"{BASE}/{foreign['id']}", [phrase])
    _with_scores(monkeypatch, {passage: 0.49946})
    payload = {"question": question, "top_k": 1}
    results = client.post(path + "/search", headers=headers, json=payload).json()
    assert len(results) == 1 and results[0]["document_id"] == str(doc_id)
    assert results[0]["similarity"] == pytest.approx(0.49946) and results[0]["text"] == passage

    def generate(q, sources):
        assert q == question and sources == [passage]
        return model_client.ModelAnswer(answer="她是航天测绘的先行者。", quotes=[quote])

    monkeypatch.setattr(model_client, "generate_answer", generate)
    result = client.post(path + "/ask", headers=headers, json=payload).json()
    assert result["answered"] and result["citations"][0]["text"] == quote
    assert result["citations"][0]["page_number"] == 8
    # Normalization is for retrieval only; fabricated or corrected quotes remain invalid.
    monkeypatch.setattr(model_client, "generate_answer",
                        lambda *_: model_client.ModelAnswer(answer=phrase, quotes=[phrase]))
    assert not client.post(path + "/ask", headers=headers, json=payload).json()["answered"]


@pytest.mark.parametrize(("term", "passage"), [
    ("智能设备管理", "请参阅智能　设\n备管\u00a0理手册。"),
    ("Sensor 管理", "请参阅SEN\tSOR\r\n 管理手册。"),
])
def test_exact_hits_survive_score_prefilter_and_keep_spacing(client, library, connection, monkeypatch, term, passage):
    path, headers = library
    other = "设备检修手册。"
    seed_document(connection, path, [other, passage])
    _with_scores(monkeypatch, {passage: 0.0, other: 0.99})
    query = {"question": f"文中如何描述“{term}”？", "top_k": 1}
    hits = client.post(path + "/search", headers=headers, json=query).json()
    assert len(hits) == 1 and hits[0]["text"] == passage
    assert hits[0]["similarity"] == pytest.approx(0.0)


def test_keyword_coverage_only_relaxes_near_threshold_hits(client, library, connection, monkeypatch):
    path, headers = library
    scores = {
        "库存盘点及货架维护。": 0.46,
        "仅涉及库存盘点。": 0.49999,
        "库存盘点和货架维护。": 0.2,
        "发票审批流程。": 0.49999,
    }
    seed_document(connection, path, list(scores))
    _with_scores(monkeypatch, scores)
    payload = {"question": "库存盘点、货架维护"}
    hits = client.post(path + "/search", json=payload, headers=headers).json()
    assert [hit["text"] for hit in hits] == ["库存盘点及货架维护。"]
    monkeypatch.setattr(model_client, "generate_answer", lambda *_: pytest.fail("No evidence"))
    for unrelated in ("火星上的冰层有多厚？", "文中如何描述“盘点”？", "文中如何描述“%%_”？"):
        result = client.post(path + "/ask", json={"question": unrelated}, headers=headers).json()
        assert not result["answered"] and not result["citations"]


def test_verified_suggestions_retrieve_even_without_vector_support(client, library, connection, monkeypatch):
    path, headers = library
    pages = ["李教授主持了研究。她是航天测绘的先行者，长期参与研究。", POLICY, "PC0，见设备图纸。"]
    doc_id = seed_document(connection, path, pages)
    _with_scores(monkeypatch, dict.fromkeys(pages, 0.0))
    doc = f"{path}/documents/{doc_id}"
    overview = client.get(doc + "/overview", headers=headers).json()
    questions = overview["questions"]
    assert "文中称谁为“航天测绘的先行者”？" in questions
    assert QUESTION["question"] in questions
    assert not any("PC0" in q or "她是" in q for q in questions)
    for q in questions:
        if q != "这份文档主要讲了什么？":
            result = client.post(path + "/search", json={"question": q}, headers=headers)
            assert result.status_code == 200 and result.json()

    proposed = ["请介绍“航天测绘”相关工作。", "火星有多大？", "文中如何描述“月球基地”？"]
    monkeypatch.setattr(model_client, "synthesize", lambda _: Synthesis(summary="概述", questions=proposed))
    result = client.post(doc + "/synthesis?generation=local", headers=headers).json()["questions"]
    assert result[0] == proposed[0] and not set(proposed[1:]).intersection(result)


def test_lookup_preserves_wrapped_pdf_sentences_without_crossing_paragraphs():
    from app.services.reading_service import lookup_answer

    quote = "出现故障码 E\n07 时，先检查网线\n连接，再重启同步服务。"
    source = Source(chunk_id=uuid4(), document_id=uuid4(), filename="guide.pdf", page_number=2,
                    chunk_index=3, similarity=0.4, text="设备维护。\n" + quote + "清理日志。")
    question = "文中如何描述“故障码 E07”？"
    answer = lookup_answer(question, [source])
    assert answer.answered and answer.citations[0].text == quote
    assert "重启" in answer.answer and "清理日志" not in answer.answer
    broken = source.model_copy(update={"text": quote.replace("E\n07", "E\n\n07")})
    assert lookup_answer(question, [broken]) is None
    # A line in a Word document can be an independent paragraph or a heading.
    word = source.model_copy(update={"filename": "guide.docx", "text": "设备清单\n出现故障码 E07 时，请重启。"})
    assert lookup_answer(question, [word]).citations[0].text == "出现故障码 E07 时，请重启。"


@pytest.mark.parametrize(("question", "quote", "supported"), [
    ("报名费是多少元？", "工作坊九点开场。", False),
    ("这件设备多少钱？", "设备在第 2 层。", False),
    ("报名费是多少元？", "活动免费。", True),
    ("报名费是多少元？", "报名费为 19.50 元。", True),
    ("价格是多少？", "价格为三十元。", True),
    ("上个问题：费用是多少？\n本次追问：那么几点开场？", "工作坊九点开场。", True),
])
def test_cost_questions_need_price_evidence(question, quote, supported):
    source = Source(chunk_id=uuid4(), document_id=uuid4(), filename="guide.pdf", page_number=1,
                    chunk_index=0, similarity=0.7, text=quote)
    generated = model_client.ModelAnswer(answer=quote, quotes=[quote])
    assert grounded_answer(generated, [source], question).answered is supported


def test_pdf_quote_can_recover_only_wrapped_whole_sentences():
    original = "晚间还书请使用北\n门还书箱。"
    plain = original.replace("\n", "")
    source = Source(chunk_id=uuid4(), document_id=uuid4(), filename="guide.PDF", page_number=3,
                    chunk_index=0, similarity=0.83, text=original)

    def check(quote, **changes):
        return grounded_answer(model_client.ModelAnswer(answer=quote, quotes=[quote]),
                               [source.model_copy(update=changes)])

    assert check(plain).citations[0].text == original
    assert not check(plain, filename="guide.txt").answered
    assert not check(plain, text=original.replace("\n", "\n\n")).answered
    assert not check(plain, text=original.replace("北\n门", "北1\n门")).answered
    assert not check(plain.replace("北", "南")).answered
    assert not check(plain[2:]).answered
    assert not check(plain[:-1]).answered


def test_local_joint_example_keeps_material_labels_out_of_verbatim_quotes(monkeypatch):
    import json
    from types import SimpleNamespace

    monkeypatch.setattr(model_client, "get_settings", lambda: SimpleNamespace(llm_provider="local", llm_model="local"))
    passages = ["材料甲原文\n首次登记免费。", "材料乙原文\n首次登记收费。"]
    messages = model_client._answer_payload("两份规定是否相同？", passages, joint=True)["messages"]
    example = messages[1]["content"]
    quotes = json.loads(messages[2]["content"])["quotes"]
    assert "材料甲原文" in example and "材料乙原文" in example
    assert len(quotes) == 2 and all(q in example and "原文" not in q for q in quotes)
    assert all(p in messages[-1]["content"] for p in passages)


def test_only_multi_part_queries_use_multiple_example_quotes(monkeypatch):
    import json
    from types import SimpleNamespace

    monkeypatch.setattr(model_client, "get_settings", lambda: SimpleNamespace(llm_provider="local", llm_model="local"))

    for question, count in [("闭馆了，去哪里还书？", 1), ("在哪里报到，几点开场？", 2),
                            ("两边的借阅期限分别是多少天？", 2)]:
        payload = model_client._answer_payload(question, ["资料甲", "资料乙"])
        assert len(json.loads(payload["messages"][2]["content"])["quotes"]) == count


@pytest.mark.parametrize(("question", "evidence", "ok"), [
    ("一次能借几本书？", "借阅期限为 28 天。", False),
    ("一次能借几本书？", "每次最多借六本书。", True),
    ("设备能借多少台？", "每人可借 3 台。", True),
    ("一共几次？", "不限次数。", True),
    ("费用多少天能退？", "申请后 3 天到账。", True),
])
def test_count_evidence_must_support_the_requested_unit(question, evidence, ok):
    assert rag_service.supports_measure(question, evidence) is ok
