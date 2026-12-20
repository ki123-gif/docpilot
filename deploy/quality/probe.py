"""Executed via stdin in the disposable local API container by evaluate_rag.py."""
import base64
import json
import secrets
import sys
from time import perf_counter
from uuid import UUID, uuid4

import httpx2
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import get_engine
from app.models import DocumentChunk
from app.services import model_client


def vector_search(ids, question):
    """The former cosine-only baseline, restricted to the generated document IDs."""
    vector = model_client.embed([question])[0]
    distance = DocumentChunk.embedding.cosine_distance(vector)
    statement = select(
        DocumentChunk.id, (1.0 - distance).label("similarity")
    ).where(
        DocumentChunk.document_id.in_(ids),
        DocumentChunk.embedding_space == model_client.embedding_space(),
        DocumentChunk.embedding.is_not(None),
    ).order_by(distance, DocumentChunk.id).limit(4)
    with get_engine().connect() as db:
        return [(str(row.id), row.similarity) for row in db.execute(statement)
                if row.similarity >= get_settings().rag_min_similarity]


def stream(client, url, question):
    start = perf_counter()
    first = None
    event = ""
    with client.stream("POST", url, json={"question": question, "top_k": 4}) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
            if not line.startswith("data:"):
                continue
            data = json.loads(line[5:])
            elapsed = round((perf_counter() - start) * 1000, 1)
            if event == "delta" and first is None and data.get("text"):
                first = elapsed
            elif event == "error":
                raise RuntimeError("SSE error")
            elif event == "done":
                return data["answer"], first, elapsed
    raise RuntimeError("Missing SSE completion")


def measure(client, payload):
    settings = get_settings()
    if (settings.llm_provider != "local" or settings.embedding_base_url != "http://embed:8080/v1"
            or settings.llm_base_url != "http://llm:8080/v1"):
        raise RuntimeError("The benchmark requires the isolated Compose models")

    def request(method, url, **kwargs):
        response = client.request(method, url, **kwargs)
        response.raise_for_status()
        return response.json()

    credentials = {"email": f"bench-{uuid4().hex}@example.com", "password": secrets.token_urlsafe(24)}
    request("POST", "/api/v1/auth/register", json=credentials)
    login = request("POST", "/api/v1/auth/login", data={"username": credentials["email"],
                                                        "password": credentials["password"]})
    client.headers["Authorization"] = "Bearer " + login["access_token"]
    bases = "/api/v1/knowledge-bases"
    base = bases + "/" + request("POST", bases, json={"name": "质量评测"})["id"]
    chunks, ids = {}, []
    def compact(text):
        return "".join(text.split())

    for code, pdf in payload["files"].items():
        doc = request("POST", base + "/documents",
                      files={"file": (code + ".pdf", base64.b64decode(pdf), "application/pdf")})
        ids.append(UUID(doc["id"]))
        rows = request("GET", base + "/documents/" + doc["id"] + "/chunks")
        pages = payload["documents"][code]["pages"]
        if len(rows) != len(pages) or {r["page_number"] for r in rows} != set(range(1, len(pages) + 1)):
            raise RuntimeError(f"Unexpected chunk boundaries in {code}")
        for row in rows:
            page = row["page_number"]
            if compact(row["content"]) != compact(pages[page - 1]):
                raise RuntimeError(f"Text extraction differs from corpus at {code}{page}")
            chunks[row["id"]] = (code + str(page), row["content"], doc["id"], page)
    for _ in range(len(chunks) + 1):
        if not request("POST", base + "/index")["remaining"]:
            break
    else:
        raise RuntimeError("Index did not complete")

    def hit(chunk_id, score):
        return {"page": chunks[chunk_id][0], "score": round(score, 5)}

    def citation(item):
        key, content, doc_id, page = chunks[item["chunk_id"]]
        valid = (item["document_id"] == doc_id and item["page_number"] == page
                 and bool(item["text"].strip()) and item["text"] in content)
        return {"page": key, "valid": valid, "text": item["text"]}

    rows = []
    for case in payload["cases"]:
        print(case["id"], file=sys.stderr, flush=True, end=" ")
        question = case["question"]
        vector = [hit(*pair) for pair in vector_search(ids, question)]
        found = request("POST", base + "/search", json={"question": question, "top_k": 4})
        row = {"id": case["id"], "vector": vector,
               "hybrid": [hit(s["chunk_id"], s["similarity"]) for s in found]}
        # No preceding messages can influence the next question.
        thread = request("POST", base + "/conversations", json={})["id"]
        try:
            url = f"{base}/conversations/{thread}/messages/stream"
            answer, first, total = stream(client, url, question)
            row.update(answered=answer["answered"], answer=answer["content"],
                       citations=[citation(c) for c in answer["citations"]],
                       first_ms=first, total_ms=total)
        except (httpx2.HTTPError, RuntimeError) as exc:
            # Keep service failures visible. They must never earn refusal credit.
            row["error"] = type(exc).__name__ if isinstance(exc, httpx2.HTTPError) else str(exc)
        rows.append(row)
    print(file=sys.stderr)
    return {"results": rows, "embedding": settings.embedding_model, "generator": settings.llm_model,
            "threshold": settings.rag_min_similarity}


if __name__ == "__main__":
    if sys.argv[1:] != ["--isolated"]:
        sys.exit("Use deploy/evaluate_rag.py")
    with httpx2.Client(base_url="http://127.0.0.1:8001", trust_env=False, timeout=100) as client:
        print(json.dumps(measure(client, json.load(sys.stdin)), ensure_ascii=False))
