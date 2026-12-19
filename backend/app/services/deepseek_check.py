"""Manual DeepSeek preflight. Never send database content or print remote bodies."""

import asyncio
import sys

import httpx2
from fastapi import HTTPException

from app.services import model_client as model


QUESTION = "试用期员工的借阅期限是多久？"
EXCERPT = "试用期员工的借阅期限为 28 天。"


def verify_account() -> None:
    url, key = model._chat_target()
    if url != model.DEEPSEEK_URL or key is None:
        raise HTTPException(503, "DeepSeek is not configured")
    try:
        response = httpx2.get(
            "https://api.deepseek.com/models", headers=model._headers(key),
            follow_redirects=False, trust_env=False, timeout=15,
        )
        response.raise_for_status()
        names = {item["id"] for item in response.json()["data"]}
    except httpx2.HTTPStatusError as exc:
        raise model._service_error(url, exc.response.status_code) from None
    except (httpx2.RequestError, KeyError, TypeError, ValueError):
        raise HTTPException(503, "Could not verify the DeepSeek model list") from None
    if model.generation_id() not in names:
        raise HTTPException(503, "The requested model is unavailable for this account")


async def _stream_sample():
    async for result, final in model.stream_answer(QUESTION, [EXCERPT]):
        if final:
            return result
    raise HTTPException(502, "Missing final stream response")


def preflight(sample: bool) -> None:
    try:
        verify_account()
        print("DeepSeek model available:", model.generation_id(), flush=True)
        if sample:
            for name, send in (
                ("sync", lambda: model.generate_answer(QUESTION, [EXCERPT])),
                ("stream", lambda: asyncio.run(_stream_sample())),
            ):
                answer = send()
                if "28" not in answer.answer or not any("28" in q for q in answer.quotes) or not all(
                    q and q in EXCERPT for q in answer.quotes
                ):
                    raise HTTPException(502, "Sample answer or quotation could not be verified")
                print("Verified sample:", name, flush=True)
    except HTTPException as exc:
        raise SystemExit(f"DeepSeek check failed: {exc.detail}") from None


if __name__ == "__main__":
    preflight("--sample" in sys.argv)
