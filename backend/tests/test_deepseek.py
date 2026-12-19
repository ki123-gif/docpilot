"""Offline protocol checks. No real account, key or remote request is used."""

import asyncio
import json
from uuid import uuid4

import httpx2
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.core.config import Settings, get_settings
from app.services import model_client as model


QUESTION = "试用期员工的借阅期限是多久？"
TEXT = "试用期员工的借阅期限为 28 天。"
ANSWER = json.dumps({"quotes": [TEXT], "answer": "28 天。"}, ensure_ascii=False)


@pytest.fixture
def cloud(monkeypatch):
    settings = Settings(
        _env_file=None,
        postgres_db="offline",
        postgres_user="offline",
        postgres_password="offline",
        jwt_secret_key=uuid4().hex,
        llm_provider="deepseek",
        deepseek_model="deepseek-flash",
        deepseek_api_key=uuid4().hex,
        llm_base_url="http://localhost:18182/v1",
        llm_api_key="local-credential",
        embedding_base_url="http://localhost:18181/v1",
        embedding_api_key=None,
        embedding_dimensions=2,
    )
    monkeypatch.setattr(model, "get_settings", lambda: settings)
    return settings


def intercept(monkeypatch, handler):
    """Exercise the actual sync and async HTTP clients without connecting a socket."""
    sync, asynchronous = httpx2.Client, httpx2.AsyncClient
    transport = httpx2.MockTransport(handler)

    def post(url, **kwargs):
        assert not kwargs.pop("trust_env") and not kwargs.pop("follow_redirects")
        with sync(transport=transport, trust_env=False) as client:
            return client.post(url, **kwargs)

    def async_client(**kwargs):
        assert not kwargs["trust_env"] and not kwargs["follow_redirects"]
        return asynchronous(transport=transport, **kwargs)

    monkeypatch.setattr(model.httpx2, "post", post)
    monkeypatch.setattr(model.httpx2, "AsyncClient", async_client)


def check_request(request, settings):
    assert str(request.url) == "https://api.deepseek.com/chat/completions"
    assert request.headers["Authorization"] == "Bearer " + settings.deepseek_api_key.get_secret_value()
    payload = json.loads(request.content)
    assert payload["model"] == settings.deepseek_model
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["thinking"] == {"type": "disabled"}
    assert "JSON" in payload["messages"][0]["content"]
    assert TEXT in payload["messages"][-1]["content"]
    assert QUESTION in payload["messages"][-1]["content"]
    return payload


def test_sync_and_embeddings_use_separate_credentials(cloud, monkeypatch):
    def handler(request):
        if str(request.url) == "http://localhost:18181/v1/embeddings":
            assert "Authorization" not in request.headers
            return httpx2.Response(200, json={"data": [{"index": 0, "embedding": [3, 4]}]})
        assert not check_request(request, cloud).get("stream")
        choice = {"message": {"content": ANSWER}, "finish_reason": "stop"}
        return httpx2.Response(200, json={"choices": [choice]})

    intercept(monkeypatch, handler)
    space = model.embedding_space()
    assert model.embed(["document"]) == [[0.6, 0.8]]
    assert model.generate_answer(QUESTION, [TEXT]).quotes == [TEXT]
    cloud.llm_provider = "local"
    assert model.embedding_space() == space
    assert model._chat_target() == ("http://localhost:18182/v1/chat/completions", cloud.llm_api_key)
    payload = model._answer_payload(QUESTION, [TEXT])
    assert payload["response_format"]["type"] == "json_schema" and "thinking" not in payload


async def collect():
    return [item async for item in model.stream_answer(QUESTION, [TEXT])]


def test_stream_keeps_reasoning_private_and_requires_done(cloud, monkeypatch):
    cloud.deepseek_model = "deepseek-v4-pro"
    frames = [
        {"delta": {"reasoning_content": "ignore this"}},
        {"delta": {"content": ANSWER[:-3]}},
        {"delta": {"content": ANSWER[-3:]}, "finish_reason": "stop"},
    ]
    body = ": keep-alive\n\n" + "".join(
        "data: " + json.dumps({"choices": [f]}) + "\n\n" for f in frames
    )

    def handler(request):
        assert check_request(request, cloud)["stream"]
        return httpx2.Response(200, text=body, headers={"Content-Type": "text/event-stream"})

    intercept(monkeypatch, handler)
    with pytest.raises(HTTPException) as err:
        asyncio.run(collect())
    assert err.value.status_code == 502
    body += 'data: {"choices":[]}\n\ndata: [DONE]\n\n'
    parts = asyncio.run(collect())
    assert any(not final for _, final in parts)
    assert parts[-1] == (model.ModelAnswer.model_validate_json(ANSWER), True)
    assert "ignore this" not in str(parts)


@pytest.mark.parametrize("key", [None, SecretStr(""), SecretStr("bad\nkey")])
def test_missing_key_fails_before_network(cloud, key, monkeypatch):
    cloud.deepseek_api_key = key
    intercept(monkeypatch, lambda _: pytest.fail("Unexpected network call"))
    with pytest.raises(HTTPException) as err:
        model.generate_answer(QUESTION, [TEXT])
    assert err.value.status_code == 503


@pytest.mark.parametrize("status,expected", [(401, 503), (402, 503), (429, 429), (500, 503)])
def test_upstream_errors_redacted(cloud, status, expected, monkeypatch):
    intercept(monkeypatch, lambda _: httpx2.Response(status, text="private-upstream-detail"))
    for call in (lambda: model.generate_answer(QUESTION, [TEXT]), lambda: asyncio.run(collect())):
        with pytest.raises(HTTPException) as err:
            call()
        assert err.value.status_code == expected
        assert "private" not in err.value.detail and "DeepSeek" in err.value.detail


@pytest.mark.parametrize("content,reason", [("", "stop"), ("{}", "stop"), (ANSWER, "length")])
def test_empty_or_truncated_output_is_not_an_answer(cloud, monkeypatch, content, reason):
    choice = {"message": {"content": content}, "finish_reason": reason}
    intercept(monkeypatch, lambda _: httpx2.Response(200, json={"choices": [choice]}))
    with pytest.raises(HTTPException) as err:
        model.generate_answer(QUESTION, [TEXT])
    assert err.value.status_code == 502


def test_browser_can_detect_switch_before_sending_to_cloud(client, owner, monkeypatch):
    headers = owner[1]
    profile = "/api/v1/auth/me"
    assert client.get(profile, headers=headers).headers["x-docpilot-model"] == "local"
    monkeypatch.setattr(get_settings(), "llm_provider", "deepseek")
    monkeypatch.setattr(get_settings(), "deepseek_model", "deepseek-flash")
    assert client.get(profile, headers=headers).headers["x-docpilot-model"] == "deepseek-flash"
    url = f"/api/v1/knowledge-bases/{uuid4()}/conversations/{uuid4()}/messages/stream"
    response = client.post(url, headers={**headers, "X-DocPilot-Model": "local"},
                           json={"question": QUESTION})
    assert response.status_code == 409 and response.json()["detail"] == "Generation model changed"


def test_account_preflight_sends_no_question_by_default(cloud, monkeypatch):
    from app.services.deepseek_check import preflight

    def lookup(url, **kwargs):
        assert url == "https://api.deepseek.com/models"
        assert not kwargs["trust_env"] and not kwargs["follow_redirects"]
        assert kwargs["headers"]["Authorization"] == "Bearer " + cloud.deepseek_api_key.get_secret_value()
        return httpx2.Response(200, request=httpx2.Request("GET", url),
                               json={"data": [{"id": "deepseek-flash"}]})

    intercept(monkeypatch, lambda _: pytest.fail("Billable request attempted"))
    monkeypatch.setattr(httpx2, "get", lookup)
    preflight(False)
    cloud.deepseek_model = "deepseek-v4-pro"
    with pytest.raises(SystemExit, match="unavailable"):
        preflight(False)


def test_explicit_sample_only_uses_public_text(cloud, monkeypatch):
    from app.services import deepseek_check

    calls = []

    def handler(request):
        payload = check_request(request, cloud)
        calls.append(payload.get("stream", False))
        if calls[-1]:
            choice = {"delta": {"content": ANSWER}, "finish_reason": "stop"}
            body = "data: " + json.dumps({"choices": [choice]}) + "\n\ndata: [DONE]\n\n"
            return httpx2.Response(200, text=body, headers={"Content-Type": "text/event-stream"})
        choice = {"message": {"content": ANSWER}, "finish_reason": "stop"}
        return httpx2.Response(200, json={"choices": [choice]})

    intercept(monkeypatch, handler)
    monkeypatch.setattr(deepseek_check, "verify_account", lambda: None)
    deepseek_check.preflight(True)
    assert calls == [False, True]


def test_free_chat_protocol_without_document_payload(cloud, monkeypatch):
    question = "帮我想个标题"
    history = [{"role": "user", "content": "写春天"}, {"role": "assistant", "content": "好的"}]

    def handler(request):
        assert str(request.url) == model.DEEPSEEK_URL
        payload = json.loads(request.content)
        assert payload["model"] == cloud.deepseek_model and "response_format" not in payload
        assert payload["thinking"] == {"type": "disabled"}
        assert payload["messages"][1:] == [*history, {"role": "user", "content": question}]
        if payload.get("stream"):
            frames = [
                {"delta": {"reasoning_content": "ignore"}},
                {"delta": {"content": "春"}, "finish_reason": None},
                {"delta": {"content": "日"}, "finish_reason": "stop"},
            ]
            body = "".join("data: " + json.dumps({"choices": [x]}) + "\n\n" for x in frames)
            return httpx2.Response(200, text=body + "data: [DONE]\n\n")
        choice = {"message": {"content": "春日"}, "finish_reason": "stop"}
        return httpx2.Response(200, json={"choices": [choice]})

    async def collect_chat():
        return [part async for part in model.stream_chat(question, history)]

    intercept(monkeypatch, handler)
    assert model.generate_chat(question, history) == "春日"
    assert asyncio.run(collect_chat()) == ["春", "日"]


def test_optional_summary_protocol(cloud, monkeypatch):
    def handler(request):
        payload = json.loads(request.content)
        assert payload["model"] == cloud.deepseek_model
        assert json.loads(payload["messages"][-1]["content"]) == [TEXT]
        assert payload["response_format"]["type"] == "json_object"
        content = json.dumps({"summary": TEXT, "questions": [QUESTION] * 3})
        return httpx2.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": content}}]})

    intercept(monkeypatch, handler)
    assert model.synthesize([TEXT]).summary == TEXT
