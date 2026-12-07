import asyncio
import json

import httpx
import pytest

from app import config, llm


def _sse(*pieces: str) -> bytes:
    lines = [f"data: {json.dumps({'choices': [{'delta': {'content': p}}]})}\n\n" for p in pieces]
    return ("".join(lines) + "data: [DONE]\n\n").encode()


@pytest.fixture
def cloud(monkeypatch):
    """Route the cloud provider to an in-memory fake API."""
    calls = {}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["url"] = str(request.url)
        calls["auth"] = request.headers.get("authorization")
        calls["body"] = json.loads(request.content)
        if calls["body"]["messages"][-1]["content"] == "rate":
            return httpx.Response(429, text="slow down")
        return httpx.Response(200, content=_sse("Hello", ", world"))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(config, "CLOUD_ENABLED", True)
    monkeypatch.setattr(config, "CLOUD_API_KEY", "test-key")
    monkeypatch.setattr(config, "CLOUD_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setattr(config, "CLOUD_MODEL", "some-model")
    return calls


def test_cloud_stream_joins_deltas_and_sends_system_prompt(cloud):
    text = asyncio.run(llm.complete("cloud", "hi", system="be brief"))
    assert text == "Hello, world"
    assert cloud["url"] == "https://api.example.com/v1/chat/completions"
    assert cloud["auth"] == "Bearer test-key"
    assert cloud["body"]["messages"][0] == {"role": "system", "content": "be brief"}
    assert cloud["body"]["stream"] is True


def test_cloud_rate_limit_gives_friendly_error(cloud):
    with pytest.raises(llm.ProviderError, match="rate limit"):
        asyncio.run(llm.complete("cloud", "rate"))


def test_missing_key_explains_how_to_fix(monkeypatch):
    monkeypatch.setattr(config, "CLOUD_ENABLED", False)
    with pytest.raises(llm.ProviderError, match=".env"):
        asyncio.run(llm.complete("cloud", "hi"))
