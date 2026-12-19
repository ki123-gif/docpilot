import os
import socket
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, update

from app.core.config import get_settings
from app.models import Document, DocumentChunk
from app.schemas.rag import Source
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
    assert response.json()["detail"]["remaining"] == 17
    assert client.post(path + "/index", headers=headers).json() == {"indexed": 17, "remaining": 0}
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
    seed_document(connection, path, ["第二份资料"])
    thread = client.post(path + "/conversations", headers=headers, json={}).json()["id"]
    url = f"{path}/conversations/{thread}/messages"
    monkeypatch.setattr(model_client, "embed", lambda items: [[1.0, 0.0] for _ in items])

    def generate(q, passages):
        assert passages == ["第一份资料"]
        return model_client.ModelAnswer(answer=passages[0], quotes=passages)

    monkeypatch.setattr(model_client, "generate_answer", generate)
    response = client.post(url, headers=headers, json={**QUESTION, "document_id": str(doc1)})
    assert response.json()["answer"]["citations"][0]["document_id"] == str(doc1)
    assert client.post(url, headers=headers, json={**QUESTION, "document_id": str(uuid4())}).status_code == 404
