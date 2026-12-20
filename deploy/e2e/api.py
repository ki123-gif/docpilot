"""Executed by deploy/check_api.py inside a fresh, disposable API container."""

import json
import re
import secrets
import sys
import time
from uuid import uuid4

import httpx2

def verify(sample):
    client = httpx2.Client(base_url="http://127.0.0.1:8001", timeout=100, trust_env=False)
    paths = client.get("/openapi.json").json()["paths"]
    expected = {(verb.upper(), path) for path in paths for verb in paths[path]}
    visited = set()
    v1 = "/api/v1"
    bases = v1 + "/knowledge-bases"
    question = {"question": "试用期员工的借阅期限是多久？", "top_k": 4}
    quote = "试用期员工的借阅期限为 28 天。"

    def call(method, url, status=200, **kwargs):
        response = client.request(method, url, **kwargs)
        if response.status_code != status:
            raise RuntimeError(f"{method} {url}: expected {status}, got {response.status_code}")
        if status < 300:
            route = next(p for p in paths if re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", p), url))
            visited.add((method, route))
        if status == 204:
            return
        if response.headers.get("content-type") == "application/pdf":
            return response.content
        if response.headers.get("content-type", "").startswith("text/event-stream"):
            return response.text
        return response.json()

    def register():
        email = f"reader-{uuid4().hex}@example.com"
        password = secrets.token_urlsafe(24)
        user = call("POST", v1 + "/auth/register", 201, json={"email": email, "password": password})
        login = call("POST", v1 + "/auth/login", data={"username": email, "password": password})
        client.headers["Authorization"] = "Bearer " + login["access_token"]
        assert call("GET", v1 + "/auth/me")["id"] == user["id"]
        return client.headers["Authorization"]

    def check_citation(citations):
        assert citations and citations[0]["page_number"] == 2
        assert citations[0]["chunk_id"] == chunks[1]["id"]
        assert citations[0]["text"] in chunks[1]["content"] and "28" in citations[0]["text"]


    assert call("GET", "/")["message"]
    assert call("GET", "/health")["status"] == "ok"
    assert call("GET", "/health/db")["connection"] == "connected"
    owner = register()
    assert call("PATCH", v1 + "/auth/me", json={"display_name": "林知远"})["display_name"] == "林知远"
    base = bases + "/" + call("POST", bases, 201, json={"name": "手册"})["id"]
    call("PATCH", base, json={"name": "员工手册"})
    assert call("GET", base)["name"] == "员工手册"
    assert len(call("GET", bases)) == 1
    docs = base + "/documents"
    pdf = ("借阅手册.pdf", sample, "application/pdf")
    doc = docs + "/" + call("POST", docs, 201, files={"file": pdf})["id"]
    assert len(call("GET", docs)) == 1
    assert call("GET", doc)["page_count"] == 2
    assert call("GET", doc + "/pdf") == sample
    overview = call("GET", doc + "/overview")
    assert overview["readable_pages"] == 2 and len(overview["questions"]) >= 3
    assert call("POST", doc + "/synthesis", params={"generation": "local"})["summary"]
    queued = call("POST", docs, 202, files={"file": ("empty.txt", b"   ", "text/plain")},
                  params={"background": "true"})
    queued_path = docs + "/" + queued["id"]
    for _ in range(120):
        if call("GET", queued_path)["task"] == "failed":
            break
        time.sleep(.25)
    else:
        raise RuntimeError("Worker did not process upload")
    assert call("POST", queued_path + "/task", params={"action": "retry"})["task"] == "queued"
    call("DELETE", queued_path, 204)
    call("POST", docs, 409, files={"file": pdf}, params={"background": "true"})
    print("PASS: real background parse failure, retry and duplicate protection")
    print("PASS: private PDF, local digest and model synthesis")
    chunks = call("GET", doc + "/chunks")
    assert len(chunks) == 2 and quote in chunks[1]["content"]
    assert call("POST", base + "/index") == {"indexed": 2, "remaining": 0}
    sources = call("POST", base + "/search", json=question)
    assert any(s["chunk_id"] == chunks[1]["id"] for s in sources)
    result = call("POST", base + "/ask", json=question)
    assert result["answered"] and "28" in result["answer"]
    check_citation(result["citations"])
    print("PASS: two pages, two vectors, retrieved quote on page 2")
    threads = base + "/conversations"
    thread = threads + "/" + call("POST", threads, 201, json={})["id"]
    assert len(call("GET", threads)) == 1
    messages = thread + "/messages"
    turn = call("POST", messages, 201, json=question)
    check_citation(turn["answer"]["citations"])
    renamed = call("PATCH", thread, json={"pinned": True, "title": "期限速查"})
    assert renamed["pinned"] and renamed["title"] == "期限速查"
    assert call("GET", threads, params={"q": "28 天"})[0]["id"] == renamed["id"]
    feedback = messages + "/" + turn["answer"]["id"] + "/feedback"
    assert call("PATCH", feedback, json={"feedback": "helpful"})["feedback"] == "helpful"
    stream = call("POST", messages + "/stream", json={"question": "具体是几天？"})
    events = []
    for block in stream.replace("\r\n", "\n").strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in fields:
            events.append((fields["event"], json.loads(fields["data"])))
    assert events[0][0] == "start" and events[-1][0] == "done"
    assert any(kind == "delta" for kind, value in events)
    check_citation(events[-1][1]["answer"]["citations"])
    assert call("GET", thread)["message_count"] == 4
    assert len(call("GET", messages)) == 4
    assert call("GET", v1 + "/overview")["conversation_count"] == 1
    book = v1 + "/notebook"
    favorite = call("POST", book, 201, json={"message_id": turn["answer"]["id"]})
    note = call("POST", book, 201, json={"knowledge_base_id": base.split("/")[-1], "body": "复验笔记"})
    call("PATCH", book + "/" + note["id"], 204, json={"version": 1, "body": "已更新"})
    assert len(call("GET", book)) == 2
    call("DELETE", book + "/" + favorite["id"], 204)
    print("PASS: synchronous turn, SSE follow-up, four stored messages")
    alternate = ("修订版.md", "# 图书借阅\n试用期员工的借阅期限为 35 天。".encode(), "text/markdown")
    second = call("POST", docs, 201, files={"file": alternate})
    call("GET", docs + "/" + second["id"] + "/pdf", 404)
    compare = {"question": "对比所选文档的主要异同",
               "scope": {"task": "compare", "ids": [doc.split("/")[-1], second["id"]]}}
    extra = threads + "/" + call("POST", threads, 201, json={})["id"]
    comparison = call("POST", extra + "/messages", 201, json=compare)
    assert comparison["question"]["scope"] == compare["scope"]
    assert {s["document_id"] for s in comparison["answer"]["citations"]} == set(compare["scope"]["ids"])
    assert "35 天" in comparison["answer"]["content"]
    call("DELETE", docs + "/" + second["id"], 204)
    call("POST", extra + "/messages", 404, json=compare)
    call("DELETE", extra, 204)
    print("PASS: PDF and Markdown comparison, scope and missing file protection")
    register()
    assert call("GET", book) == []
    call("DELETE", book + "/" + note["id"], 404)
    assert call("GET", bases) == []
    for item in (base, doc, doc + "/overview", doc + "/pdf", thread, messages):
        call("GET", item, 404)
    call("PATCH", thread, 404, json={"title": "Denied"})
    call("PATCH", feedback, 404, json={"feedback": None})
    call("POST", base + "/search", 404, json=question)
    call("DELETE", doc, 404)
    print("PASS: second account denied access to resources, search and deletion")
    client.headers["Authorization"] = owner
    call("DELETE", doc, 204)
    assert call("GET", docs) == []
    check_citation(call("GET", messages)[-1]["citations"])
    assert not call("POST", base + "/ask", json=question)["answered"]
    call("DELETE", thread, 204)
    call("DELETE", base, 204)
    assert not call("GET", bases)
    assert visited == expected, expected - visited
    print(f"PASS: {len(visited)} operations across {len(paths)} OpenAPI paths")
    client.close()


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] != "--isolated" or not __debug__:
        raise SystemExit("Use deploy/check_api.py to create an isolated project.")
    sample = sys.stdin.buffer.read()
    if not sample.startswith(b"%PDF-"):
        raise SystemExit("Missing PDF sample")
    verify(sample)
