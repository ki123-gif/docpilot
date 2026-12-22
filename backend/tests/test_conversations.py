import json
import os
import socket
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Conversation, Message
from app.schemas.rag import Question
from app.services import conversation_service as service
from app.services import model_client, rag_service


BASE = "/api/v1/knowledge-bases"
QUESTION = {"question": "试用期员工的借阅期限是多久？"}
POLICY = "试用期员工的借阅期限为 28 天。"
local_models = pytest.mark.skipif(
    os.getenv("DOCPILOT_TEST_MODELS") != "1",
    reason="Start run_models.py and set DOCPILOT_TEST_MODELS=1 for the model tests.",
)


def _create_base(client, headers):
    response = client.post(BASE, headers=headers, json={"name": "图书馆"})
    assert response.status_code == 201
    return BASE + "/" + response.json()["id"]


@pytest.fixture
def chat(client, owner, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "embedding_base_url", "http://127.0.0.1:18181/v1")
    monkeypatch.setattr(settings, "llm_base_url", "http://127.0.0.1:18182/v1")
    monkeypatch.setattr(settings, "embedding_api_key", None)
    monkeypatch.setattr(settings, "llm_api_key", None)
    headers = owner[1]
    base = _create_base(client, headers)
    response = client.post(base + "/conversations", headers=headers, json={})
    assert response.status_code == 201
    assert response.json()["message_count"] == 0
    return base, base + "/conversations/" + response.json()["id"], headers


def _events(client, thread, headers, question):
    response = client.post(thread + "/messages/stream", headers=headers, json=question)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    events = []
    for block in response.text.replace("\r\n", "\n").strip().split("\n\n"):
        if block.startswith(":"):
            continue
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    assert events[0] == ("start", {"conversation_id": thread.split("/")[-1]})
    return events


def _upload_policy(client, base, headers):
    buffer = BytesIO()
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    pdf = Canvas(buffer)
    for line in ("本页介绍知识库文档权限管理", POLICY):
        pdf.setFont("STSong-Light", 12)
        pdf.drawString(35, 735, line)
        pdf.showPage()
    pdf.save()
    response = client.post(
        base + "/documents", headers=headers,
        files={"file": ("借阅手册.pdf", buffer.getvalue(), "application/pdf")},
    )
    assert response.status_code == 201
    return base + "/documents/" + response.json()["id"]


def test_access_requires_login_and_correct_owner(client, chat, other):
    base, thread, headers = chat
    collection = base + "/conversations"
    assert client.post(thread + "/messages", headers=headers, json=QUESTION).status_code == 201
    for method, path, body in (
        ("GET", collection, None), ("POST", collection, {}), ("GET", thread, None),
        ("GET", thread + "/messages", None), ("POST", thread + "/messages", QUESTION),
        ("POST", thread + "/messages/stream", QUESTION), ("DELETE", thread, None),
    ):
        assert client.request(method, path, json=body).status_code == 401
        assert client.request(method, path, json=body, headers=other[1]).status_code == 404
    # Knowing a conversation UUID does not let either user transplant it into another base.
    for account in (headers, other[1]):
        different_base = _create_base(client, account)
        wrong = thread.replace(base, different_base)
        assert client.get(wrong + "/messages", headers=account).status_code == 404
        assert client.post(wrong + "/messages/stream", headers=account, json=QUESTION).status_code == 404
        assert client.delete(wrong, headers=account).status_code == 404
    assert len(client.get(thread + "/messages", headers=headers).json()) == 2


def test_chat_validation(client, chat):
    base, thread, headers = chat
    for data in ({"title": "   "}, {"title": "x" * 101}, {"title": "x\ny"}, {"owner_id": str(uuid4())}):
        assert client.post(base + "/conversations", headers=headers, json=data).status_code == 422
    for path in (thread + "/messages", thread + "/messages/stream"):
        for data in ({"question": " "}, {**QUESTION, "role": "assistant"}, {**QUESTION, "citations": []}):
            assert client.post(path, headers=headers, json=data).status_code == 422
    assert client.get(thread + "/messages?offset=-1", headers=headers).status_code == 422
    assert client.get(base + "/conversations?limit=101", headers=headers).status_code == 422
    assert client.get(thread + "/messages", headers=headers).json() == []


def test_history_order_and_pagination_without_documents(client, chat):
    base, thread, headers = chat
    collection = base + "/conversations"
    second = client.post(collection, headers=headers, json={"title": "  我的标题 "}).json()
    assert client.get(collection + "?limit=1", headers=headers).json() == [second]
    events = _events(client, thread, headers, QUESTION)
    assert [kind for kind, _ in events] == ["start", "delta", "done"]
    first = events[-1][1]
    assert not first["answer"]["answered"] and first["answer"]["citations"] == []
    assert first["answer"]["content"] == events[1][1]["text"]
    assert first["question"]["content"] == QUESTION["question"]
    assert first["question"]["answered"] is None
    response = client.post(thread + "/messages", headers=headers, json={"question": "具体是几天？"})
    assert response.status_code == 201
    history = client.get(thread + "/messages", headers=headers).json()
    assert history == [first["question"], first["answer"], response.json()["question"], response.json()["answer"]]
    assert [item["position"] for item in history] == [1, 2, 3, 4]
    assert [item["role"] for item in history] == ["user", "assistant"] * 2
    assert client.get(thread + "/messages?offset=1&limit=2", headers=headers).json() == history[1:3]
    recent = thread + "/messages?latest=true&limit=2"
    assert client.get(recent, headers=headers).json() == history[-2:]
    assert client.get(recent + "&offset=2", headers=headers).json() == history[:2]
    assert client.get(recent + "&offset=4", headers=headers).json() == []
    detail = client.get(thread, headers=headers).json()
    assert detail["message_count"] == 4 and detail["title"] == QUESTION["question"]
    assert client.get(collection, headers=headers).json() == [detail, second]
    other_thread = collection + "/" + second["id"]
    assert client.get(other_thread + "/messages", headers=headers).json() == []
    assert client.post(other_thread + "/messages", headers=headers, json=QUESTION).status_code == 201
    assert client.get(other_thread, headers=headers).json()["title"] == "我的标题"


def test_delete_thread_and_base_cascade(client, chat, connection):
    base, thread, headers = chat
    other = client.post(base + "/conversations", headers=headers, json={}).json()
    second = base + "/conversations/" + other["id"]
    for path in (thread, second):
        assert client.post(path + "/messages", headers=headers, json=QUESTION).status_code == 201
    assert client.delete(thread, headers=headers).status_code == 204
    assert client.get(thread + "/messages", headers=headers).status_code == 404
    assert client.delete(thread, headers=headers).status_code == 404
    assert len(client.get(second + "/messages", headers=headers).json()) == 2
    assert connection.scalar(select(func.count(Message.id))) == 2
    connection.commit()
    assert client.delete(base, headers=headers).status_code == 204
    assert connection.scalar(select(func.count(Conversation.id))) == 0
    assert connection.scalar(select(func.count(Message.id))) == 0


def _prepare(db, owner, chat, question):
    base, thread, _ = chat
    return service.prepare_turn(
        db, UUID(owner[0]), UUID(base.split("/")[-1]), UUID(thread.split("/")[-1]), Question(question=question)
    )


def test_concurrent_or_deleted_turn_cannot_commit(client, owner, chat, connection):
    _, thread, headers = chat
    with Session(connection) as db:
        old = _prepare(db, owner, chat, "问题一")
        assert not db.in_transaction()
        assert client.post(thread + "/messages", headers=headers, json=QUESTION).status_code == 201
        with pytest.raises(HTTPException) as error:
            service.save_turn(db, old, rag_service.insufficient_answer())
        assert error.value.status_code == 409
        assert len(client.get(thread + "/messages", headers=headers).json()) == 2
        follow = _prepare(db, owner, chat, "具体是几天？")
        assert QUESTION["question"] in follow.query
        assert _prepare(db, owner, chat, "火星距离地球有多远？").query == "火星距离地球有多远？"
        assert client.delete(thread, headers=headers).status_code == 204
        with pytest.raises(HTTPException) as error:
            service.save_turn(db, follow, rag_service.insufficient_answer())
        assert error.value.status_code == 404
        assert connection.scalar(select(func.count(Message.id))) == 0


@local_models
def test_real_stream_followup_and_saved_citations(client, chat):
    base, thread, headers = chat
    document = _upload_policy(client, base, headers)
    chunks = client.get(document + "/chunks", headers=headers).json()
    events = _events(client, thread, headers, QUESTION)
    assert events[-1][0] == "done"
    deltas = [data["text"] for kind, data in events if kind == "delta"]
    saved = events[-1][1]
    answer = saved["answer"]
    assert len(deltas) > 1 and "".join(deltas) == answer["content"]
    assert answer["answered"] and "28" in answer["content"]
    assert len(answer["citations"]) == 1
    source = answer["citations"][0]
    assert source["page_number"] == 2 and source["filename"] == "借阅手册.pdf"
    assert source["text"] in POLICY and source["chunk_id"] == chunks[1]["id"]
    assert document.endswith(source["document_id"])
    follow = client.post(thread + "/messages", headers=headers, json={"question": "具体是几天？"})
    assert follow.status_code == 201
    assert "28" in follow.json()["answer"]["content"] and follow.json()["answer"]["answered"]
    assert follow.json()["answer"]["citations"][0]["chunk_id"] == source["chunk_id"]
    assert client.delete(document, headers=headers).status_code == 204
    history = client.get(thread + "/messages", headers=headers).json()
    assert history == [saved["question"], answer, follow.json()["question"], follow.json()["answer"]]
    after = _events(client, thread, headers, {"question": "那是几天？"})
    assert after[-1][0] == "done"
    assert not after[-1][1]["answer"]["answered"] and not after[-1][1]["answer"]["citations"]


@local_models
def test_failed_generation_does_not_leave_half_a_turn(client, chat, monkeypatch):
    base, thread, headers = chat
    _upload_policy(client, base, headers)
    with socket.socket() as unavailable:
        unavailable.bind(("127.0.0.1", 0))
        port = unavailable.getsockname()[1]
        monkeypatch.setattr(get_settings(), "llm_base_url", f"http://127.0.0.1:{port}/v1")
        events = _events(client, thread, headers, QUESTION)
        assert [kind for kind, _ in events] == ["start", "error"]
        assert events[-1][1]["status"] == 503
        assert client.post(thread + "/messages", headers=headers, json=QUESTION).status_code == 503
    assert client.get(thread + "/messages", headers=headers).json() == []
    assert client.get(thread, headers=headers).json()["message_count"] == 0


@local_models
def test_source_deleted_before_commit(client, owner, chat, connection):
    base, thread, headers = chat
    document = _upload_policy(client, base, headers)
    with Session(connection) as db:
        turn = _prepare(db, owner, chat, QUESTION["question"])
        result = rag_service.answer_from_sources(turn.query, turn.sources)
        assert result.answered
        assert client.delete(document, headers=headers).status_code == 204
        with pytest.raises(HTTPException) as error:
            service.save_turn(db, turn, result)
        assert error.value.status_code == 409
    assert client.get(thread + "/messages", headers=headers).json() == []


def test_direct_reply_uses_config_without_retrieval(client, chat, other, monkeypatch):
    _, thread, headers = chat
    settings = get_settings()
    monkeypatch.setattr(rag_service, "search", lambda *_: pytest.fail("Unexpected PDF search"))
    url = thread + "/messages"
    for question in ("你好！", "你能做什么？", "谢谢你"):
        reply = client.post(url, headers=headers, json={"question": question}).json()["answer"]
        assert reply["answered"] and reply["content"] and not reply["citations"]
    for provider, model, expected in (
        ("local", "deepseek-flash", settings.llm_model),
        ("deepseek", "deepseek-flash", "DeepSeek Flash"),
        ("deepseek", "deepseek-v4-pro", "DeepSeek V4 Pro"),
    ):
        monkeypatch.setattr(settings, "llm_provider", provider)
        monkeypatch.setattr(settings, "deepseek_model", model)
        events = _events(client, thread, headers, {"question": "你是什么模型"})
        assert [kind for kind, _ in events] == ["start", "delta", "done"]
        answer = events[-1][1]["answer"]
        assert expected in answer["content"] == events[1][1]["text"]
        assert answer["answered"] and not answer["citations"]
    assert client.get(url, headers=headers).json()[-1] == answer
    for data in ({"question": "你好"}, {**QUESTION, "mode": "chat"}):
        assert client.post(url, headers=other[1], json=data).status_code == 404
    assert client.post(url, headers=headers, json={**QUESTION, "mode": "unknown"}).status_code == 422


def test_chat_context_does_not_cross_document_turns(client, chat, monkeypatch):
    _, thread, headers = chat
    url = thread + "/messages"
    requests = []

    def chat_reply(question, history):
        requests.append((question, history))
        return "蓝色"

    async def stream_reply(question, history):
        requests.append((question, history))
        yield "蓝"
        yield "色"

    monkeypatch.setattr(model_client, "generate_chat", chat_reply)
    monkeypatch.setattr(model_client, "stream_chat", stream_reply)
    for question in ("你好，文档里的模型是什么？", "手册规定几天？"):
        reply = client.post(url, headers=headers, json={"question": question}).json()["answer"]
        assert not reply["answered"] and not reply["citations"]
    assert not requests
    monkeypatch.setattr(rag_service, "search", lambda *_: pytest.fail("Unexpected retrieval"))
    first = {"question": "推荐一种颜色", "mode": "chat"}
    reply = client.post(url, headers=headers, json=first).json()["answer"]
    assert reply["content"] == "蓝色" and reply["answered"] and not reply["citations"]
    assert requests == [(first["question"], [])]
    events = _events(client, thread, headers, {"question": "刚才是什么颜色？", "mode": "chat"})
    assert requests[-1][1] == [
        {"role": "user", "content": first["question"]},
        {"role": "assistant", "content": "蓝色"},
    ]
    assert "".join(data["text"] for kind, data in events if kind == "delta") == "蓝色"
    assert events[-1][1]["answer"] == client.get(url, headers=headers).json()[-1]
    queries = []
    monkeypatch.setattr(rag_service, "search", lambda db, owner, base, q: queries.append(q.question) or [])
    assert client.post(url, headers=headers, json={"question": "具体是几天？"}).status_code == 201
    assert queries == ["具体是几天？"]


def test_chat_stream_failure_discards_partial_response(client, chat, monkeypatch):
    _, thread, headers = chat

    async def interrupted(question, history):
        yield "partial"
        raise HTTPException(502, "Interrupted")

    monkeypatch.setattr(model_client, "stream_chat", interrupted)
    events = _events(client, thread, headers, {"question": "讲个故事", "mode": "chat"})
    assert [kind for kind, _ in events] == ["start", "delta", "error"]
    assert client.get(thread + "/messages", headers=headers).json() == []


@local_models
def test_free_chat_with_local_model_and_empty_library(client, chat):
    _, thread, headers = chat
    events = _events(client, thread, headers, {"question": "用一个词描述春天。", "mode": "chat"})
    assert events[-1][0] == "done"
    reply = events[-1][1]["answer"]
    assert reply["answered"] and reply["content"].strip() and not reply["citations"]
    assert "".join(data["text"] for kind, data in events if kind == "delta") == reply["content"]


def test_full_summary_in_history_without_vector_or_cloud(client, chat, monkeypatch):
    base, thread, headers = chat
    doc = _upload_policy(client, base, headers)
    monkeypatch.setattr(rag_service, "search", lambda *_: pytest.fail("Summary must not use top k"))
    payload = {"question": "这份文档主要讲了什么？"}
    events = _events(client, thread, headers, payload)
    result = events[-1][1]["answer"]
    assert result["answered"] and "28" in result["content"]
    assert {p["page_number"] for p in result["citations"]} == {1, 2}
    _upload_policy(client, base, headers)
    url = thread + "/messages"
    assert not client.post(url, headers=headers, json=payload).json()["answer"]["answered"]
    payload["document_id"] = doc.split("/")[-1]
    chosen = client.post(url, headers=headers, json=payload).json()["answer"]
    assert all(x["document_id"] == payload["document_id"] for x in chosen["citations"])
    assert client.delete(doc, headers=headers).status_code == 204
    assert client.get(url, headers=headers).json()[-1] == chosen
    assert client.post(url, headers=headers, json=payload).status_code == 404


def test_pin_rename_search_and_ownership(client, chat, other):
    base, thread, headers = chat
    collection = base + "/conversations"
    patch = {"pinned": True, "title": "  指南 100%_A  "}
    assert client.patch(thread, json=patch).status_code == 401
    assert client.patch(thread, headers=other[1], json=patch).status_code == 404
    for invalid in ({}, {"title": "  "}, {"pinned": None}, {"title": None}, {"pinned": "yes"},
                    {"message_count": 0}, {"title": "x" * 101}, {"title": "a\nb"}):
        assert client.patch(thread, headers=headers, json=invalid).status_code == 422
    saved = client.patch(thread, headers=headers, json=patch).json()
    assert saved["pinned"] and saved["title"] == "指南 100%_A"
    item = client.post(collection, headers=headers, json={"title": "指南 1000aa"}).json()
    assert not item["pinned"]
    assert client.get(collection + "?limit=1", headers=headers).json() == [saved]
    assert client.get(collection, params={"q": "100%_a"}, headers=headers).json() == [saved]
    client.post(thread + "/messages", headers=headers, json={"question": "你是什么模型"})
    for query in ("模型", "DocPilot", "指南 100%"):
        matches = client.get(collection, params={"q": query}, headers=headers).json()
        assert len(matches) == 1 and matches[0]["id"] == saved["id"]
    assert client.get(collection, params={"q": "指南"}, headers=other[1]).status_code == 404
    assert client.get(collection, params={"q": "无匹配"}, headers=headers).json() == []
    update = client.patch(thread, headers=headers, json={"pinned": False}).json()
    assert not update["pinned"] and update["title"] == saved["title"]


def test_answer_rating_stays_on_original_response(client, chat, other):
    base, thread, headers = chat
    url = thread + "/messages"
    pair = client.post(url, headers=headers, json={"question": "你好"}).json()
    path = url + "/" + pair["answer"]["id"] + "/feedback"
    qpath = url + "/" + pair["question"]["id"] + "/feedback"
    data = {"feedback": "helpful"}
    assert client.patch(path, headers=other[1], json=data).status_code == 404
    assert client.patch(qpath, headers=headers, json=data).status_code == 404
    another = client.post(base + "/conversations", headers=headers, json={}).json()
    wrong = path.replace(pair["question"]["conversation_id"], another["id"])
    assert client.patch(wrong, headers=headers, json=data).status_code == 404
    for invalid in ({}, {"feedback": "ok"}, {**data, "content": "edit"}):
        assert client.patch(path, headers=headers, json=invalid).status_code == 422
    for rating in ("helpful", "unhelpful", None):
        result = client.patch(path, headers=headers, json={"feedback": rating})
        assert result.json() == {**pair["answer"], "feedback": rating}
        assert client.get(url, headers=headers).json() == [pair["question"], result.json()]


def test_replay_uses_original_context_and_appends(client, chat, monkeypatch):
    base, thread, headers = chat
    url = thread + "/messages"
    calls = []

    def generate(question, history):
        calls.append([item["content"] for item in history])
        return "reply " + question

    monkeypatch.setattr(model_client, "generate_chat", generate)
    def ask(q, replay=None):
        body = {"mode": "chat", "question": q, "replay_from": replay}
        return client.post(url, headers=headers, json=body)

    first = ask("one").json()
    second = ask("two").json()
    ask("later")
    existing = client.get(url, headers=headers).json()
    assert second["question"]["mode"] == "chat"
    edited = ask("two revised", second["question"]["id"]).json()
    assert calls[-1] == ["one", "reply one"]
    ask("two revised", edited["question"]["id"])
    assert calls[-1] == ["one", "reply one"]
    assert client.get(url, headers=headers).json()[:6] == existing
    assert ask("one", first["answer"]["id"]).status_code == 404
    other_id = client.post(base + "/conversations", headers=headers, json={}).json()["id"]
    url = base + "/conversations/" + other_id + "/messages"
    assert ask("one", first["question"]["id"]).status_code == 404
    assert len(calls) == 5


def test_document_replay_excludes_later_turns(client, chat, monkeypatch):
    _, thread, headers = chat
    captured = []
    def search(db, owner, base, request):
        captured.append(request.question)
        return []

    monkeypatch.setattr(rag_service, "search", search)
    first = _events(client, thread, headers, QUESTION)[-1][1]
    follow = _events(client, thread, headers, {"question": "具体是几天？"})[-1][1]
    _events(client, thread, headers, {"question": "换个话题"})
    result = _events(client, thread, headers, {
        "question": "那具体呢？", "replay_from": follow["question"]["id"],
    })[-1][1]
    assert first["question"]["content"] in captured[-1] and "换个话题" not in captured[-1]
    assert result["question"]["position"] == 7


def _new_text(client, base, headers, name, text):
    res = client.post(base + "/documents", headers=headers,
                      files={"file": (name, text.encode(), "text/plain")})
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_local_comparison_replay_and_deleted_scope(client, chat, monkeypatch):
    base, thread, headers = chat
    first = _upload_policy(client, base, headers).split("/")[-1]
    second = _new_text(client, base, headers, "修订.md", "# 新版\n试用期员工的借阅期限为 35 天。")
    scope = {"ids": [first, second], "task": "compare"}
    payload = {"question": "对比所选文档的主要异同", "scope": scope}
    monkeypatch.setattr(model_client, "generate_answer", lambda *_: pytest.fail("unexpected model"))
    monkeypatch.setattr(model_client, "embed", lambda *_: pytest.fail("unexpected indexing"))
    saved = _events(client, thread, headers, payload)[-1][1]
    assert saved["question"]["scope"] == scope
    answer = saved["answer"]
    assert "有差异" in answer["content"] and "28 天" in answer["content"] and "35 天" in answer["content"]
    assert {s["document_id"] for s in answer["citations"]} == {first, second}
    assert client.get(thread + "/messages", headers=headers).json()[0]["scope"] == scope
    payload["replay_from"] = saved["question"]["id"]
    assert client.post(thread + "/messages", headers=headers, json=payload).status_code == 201
    assert client.delete(base + "/documents/" + first, headers=headers).status_code == 204
    assert client.post(thread + "/messages/stream", headers=headers, json=payload).status_code == 404
    history = client.get(thread + "/messages", headers=headers).json()
    assert len(history) == 4 and history[1]["citations"] == answer["citations"]


def test_scope_requires_distinct_ready_owned_documents(client, chat, other):
    base, thread, headers = chat
    one = _new_text(client, base, headers, "A.md", POLICY)
    other_base = _create_base(client, other[1])
    foreign = _new_text(client, other_base, other[1], "B.txt", POLICY)
    for ids, extra, expected in [
        ([one], {}, 422), ([one, one], {}, 422), ([one, foreign], {}, 404),
        ([one, foreign], {"mode": "chat"}, 422), ([one, foreign], {"document_id": one}, 422),
        ([str(uuid4()) for _ in range(5)], {}, 422),
    ]:
        response = client.post(thread + "/messages", headers=headers,
            json={**QUESTION, "scope": {"ids": ids, "task": "ask"}, **extra})
        assert response.status_code == expected
    assert client.get(thread + "/messages", headers=headers).json() == []


def test_joint_answer_balanced_and_private(client, chat, monkeypatch):
    base, thread, headers = chat
    first = _new_text(client, base, headers, "旧.txt", (POLICY + "\n") * 120)
    second = _new_text(client, base, headers, "新.md", "借阅期限为 35 天。")
    _new_text(client, base, headers, "未选.txt", "借阅期限为 100 天。")
    def embed(texts):
        assert not any("100 天" in text for text in texts)
        # The second document ranks first. Material labels still follow the user's order.
        return [[0.8, 0.6] if "28 天" in t else [1., 0.] for t in texts]
    monkeypatch.setattr(model_client, "embed", embed)
    def generate(prompt, passages, *, joint):
        assert joint is True
        assert len(passages) == 2
        assert passages[0].startswith("材料甲原文\n") and "28 天" in passages[0]
        assert passages[1].startswith("材料乙原文\n") and "35 天" in passages[1]
        return model_client.ModelAnswer(answer="分别为 28 天和 35 天。", quotes=[POLICY, "借阅期限为 35 天。"])
    monkeypatch.setattr(model_client, "generate_answer", generate)
    scope = {"ids": [first, second], "task": "ask"}
    payload = {**QUESTION, "scope": scope, "top_k": 1}
    saved = _events(client, thread, headers, payload)[-1][1]
    assert {s["document_id"] for s in saved["answer"]["citations"]} == {first, second}
    assert "100" not in saved["answer"]["content"] and "分别为" in saved["answer"]["content"]
    scope["task"] = "compare"
    assert "有差异" in client.post(thread + "/messages", headers=headers, json=payload).json()["answer"]["content"]
    scope["task"] = "ask"
    monkeypatch.setattr(model_client, "generate_answer",
                        lambda *_, **kw: model_client.ModelAnswer(answer=POLICY, quotes=[POLICY]))
    partial = client.post(thread + "/messages", headers=headers, json=payload).json()["answer"]
    assert "分文档摘录" in partial["content"] and len(partial["citations"]) == 2
    monkeypatch.setattr(model_client, "generate_answer",
                        lambda *_, **kw: model_client.ModelAnswer(answer="错误 60", quotes=["错误 60"]))
    recovered = client.post(thread + "/messages", headers=headers, json=payload).json()["answer"]
    assert "60" not in recovered["content"] and "有差异" in recovered["content"]
    assert {c["document_id"] for c in recovered["citations"]} == {first, second}
    unrelated = client.post(thread + "/messages", headers=headers,
        json={**payload, "question": "航天飞机的发射地点在哪里？"}).json()["answer"]
    assert not unrelated["answered"] and unrelated["citations"] == []


@local_models
def test_local_joint_retrieval_with_different_values(client, chat):
    base, thread, headers = chat
    doc = _upload_policy(client, base, headers).split("/")[-1]
    alt = _new_text(client, base, headers, "新版.md", "试用期员工的借阅期限为 35 天。")
    payload = {"question": "试用期员工的借阅期限分别是多少天？", "scope": {"task": "ask", "ids": [doc, alt]}}
    turn = _events(client, thread, headers, payload)[-1][1]
    assert {s["document_id"] for s in turn["answer"]["citations"]} == {doc, alt}
    assert "28" in turn["answer"]["content"] and "35" in turn["answer"]["content"]


def test_pronoun_context_respects_document_switch(client, chat, monkeypatch):
    base, thread, headers = chat
    first = _new_text(client, base, headers, "first.txt", "第一份人物简介。")
    second = _new_text(client, base, headers, "second.txt", "第二份人物简介。")
    queries = []

    def search(db, owner, base, request, **filters):
        queries.append(request.question)
        return []

    monkeypatch.setattr(rag_service, "search", search)
    for document, question in [(first, "李教授有哪些成果？"), (first, "文中提到的她是谁？"),
                               (second, "她还有其他贡献吗？")]:
        _events(client, thread, headers, {"question": question, "document_id": document})
    assert "李教授" in queries[1] and "文中提到的她是谁？" in queries[1]
    assert queries[2] == "她还有其他贡献吗？"


def test_stream_literal_description_cites_local_context_without_generation(client, chat, monkeypatch):
    base, thread, headers = chat
    passage = "课程作业封面。\n李教授主持了研究。她是航天测绘的先行者，长期参与测绘研究。"
    doc = _new_text(client, base, headers, "研究.txt", passage)

    def embed(texts):
        return [[1.0, 0.0] if t == passage else [0.0, 1.0] for t in texts]

    monkeypatch.setattr(model_client, "embed", embed)
    monkeypatch.setattr(model_client, "stream_answer", lambda *_: pytest.fail("No generation needed"))
    monkeypatch.setattr(model_client, "generate_answer", lambda *_: pytest.fail("No generation needed"))
    question = "文中如何描述“她是航天测绘的先行者”？"
    result = _events(client, thread, headers, {"question": question})[-1][1]["answer"]
    assert result["answered"] and "李教授" in result["content"] and "先行者" in result["content"]
    assert result["citations"][0]["text"] == passage.splitlines()[1]
    assert result["citations"][0]["document_id"] == doc
    assert client.get(thread + "/messages", headers=headers).json()[-1] == result
    who = client.post(base + "/ask", headers=headers, json={"question": "文中称谁为“航天测绘的先行者”？"})
    assert who.json()["answer"] == result["content"]


def test_wrong_charge_is_not_streamed_or_saved(client, chat, monkeypatch):
    base, thread, headers = chat
    text = "借阅费为10元，押金为50元。"
    doc = _new_text(client, base, headers, "charges.txt", text)
    monkeypatch.setattr(model_client, "embed", lambda texts: [[1.0, 0.0] for _ in texts])
    wrong = "借阅费为50元。"

    async def stream(*_):
        for n in range(1, len(wrong) + 1):
            yield model_client.ModelAnswer(answer=wrong[:n], quotes=[text]), False
        yield model_client.ModelAnswer(answer=wrong, quotes=[text]), True

    monkeypatch.setattr(model_client, "stream_answer", stream)
    monkeypatch.setattr(model_client, "generate_answer",
                        lambda *_: model_client.ModelAnswer(answer=wrong, quotes=[text]))
    body = {"question": "借阅费多少钱？"}
    assert client.post(base + "/ask", headers=headers, json=body).json()["answer"] == text
    events = _events(client, thread, headers, body)
    answer = events[-1][1]["answer"]
    assert answer["answered"] and answer["content"] == text
    assert "".join(part["text"] for kind, part in events if kind == "delta") == text
    assert answer["citations"][0]["document_id"] == doc
    assert client.get(thread + "/messages", headers=headers).json()[-1] == answer


@pytest.mark.parametrize("code", ["PC0", "PX02", "NX-17", "TS_4-B"])
def test_explicit_code_matches_only_whole_tokens(client, chat, monkeypatch, code):
    base, thread, headers = chat
    _new_text(client, base, headers, "other.txt", f"设备{code}1表示离线。设备{code}-PRO需要更新。")
    expected = f"设备{code}表示启动成功。"
    doc = _new_text(client, base, headers, "guide.txt", expected)
    monkeypatch.setattr(model_client, "embed", lambda texts: [
        [1.0, 0.0] if "如何描述" in t or "离线" in t else [0.0, 1.0] for t in texts
    ])
    monkeypatch.setattr(model_client, "stream_answer", lambda *_: pytest.fail("Expected a literal answer"))
    body = {"question": f"文中如何描述“{code.lower()}”？"}
    hits = client.post(base + "/search", headers=headers, json=body).json()
    assert [hit["document_id"] for hit in hits] == [doc]
    result = _events(client, thread, headers, body)[-1][1]["answer"]
    assert result["answered"] and result["citations"][0]["text"] == expected
