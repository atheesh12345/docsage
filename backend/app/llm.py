"""Answer generation with interchangeable providers.

- cloud  : any OpenAI-compatible API (Groq, Gemini, OpenRouter free tiers) - the default
- ollama : a local model, for fully offline use on a capable machine
- claude : Anthropic's Claude (paid), via the official SDK
"""
import json
from collections.abc import AsyncIterator

import httpx

from . import config

SYSTEM_PROMPT = """You answer questions about a documentation set using only the numbered sources provided.

- Base every claim on the sources. Cite them inline with their number in plain ASCII square brackets, like [1] or [2][3].
- If the sources do not contain the answer, say you could not find it in the indexed docs. Do not guess.
- Prefer short, direct answers. Include code snippets from the sources when they help.
- Format the answer in Markdown."""


class ProviderError(RuntimeError):
    pass


def providers() -> list[dict]:
    return [
        {"id": "cloud", "label": f"{config.CLOUD_PROVIDER.title()} · {config.CLOUD_MODEL}", "available": config.CLOUD_ENABLED},
        {"id": "ollama", "label": f"Local · {config.OLLAMA_CHAT_MODEL}", "available": config.OLLAMA_CHAT_ENABLED},
        {"id": "claude", "label": f"Claude · {config.CLAUDE_MODEL}", "available": config.CLAUDE_ENABLED},
    ]


def default_provider() -> str:
    return next((p["id"] for p in providers() if p["available"]), "cloud")


# ---------- cloud (OpenAI-compatible chat completions) ----------

async def _stream_cloud(system: str, messages: list[dict], temperature: float) -> AsyncIterator[str]:
    if not config.CLOUD_ENABLED:
        raise ProviderError(
            f"No API key for {config.CLOUD_PROVIDER}. Add it to backend/.env (see .env.example)."
        )
    payload = {
        "model": config.CLOUD_MODEL,
        "messages": [{"role": "system", "content": system}, *messages],
        "stream": True,
        "temperature": temperature,
    }
    headers = {"Authorization": f"Bearer {config.CLOUD_API_KEY}"}
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
        async with client.stream("POST", f"{config.CLOUD_BASE_URL}/chat/completions", json=payload, headers=headers) as resp:
            if resp.status_code != 200:
                body = (await resp.aread()).decode(errors="replace")[:300]
                if resp.status_code == 429:
                    raise ProviderError("Free-tier rate limit reached. Wait a minute and try again.")
                if resp.status_code == 404 and "model" in body:
                    raise ProviderError(
                        f"Model '{config.CLOUD_MODEL}' is not available on {config.CLOUD_PROVIDER} (free models change "
                        f"often). Pick one from {config.CLOUD_BASE_URL}/models and set CLOUD_MODEL in backend/.env."
                    )
                raise ProviderError(f"{config.CLOUD_PROVIDER} API error {resp.status_code}: {body}")
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                choices = json.loads(data).get("choices") or []
                piece = (choices[0].get("delta") or {}).get("content") if choices else None
                if piece:
                    yield piece


# ---------- local (Ollama) ----------

async def _stream_ollama(system: str, messages: list[dict], temperature: float) -> AsyncIterator[str]:
    payload = {
        "model": config.OLLAMA_CHAT_MODEL,
        "messages": [{"role": "system", "content": system + config.OLLAMA_PROMPT_SUFFIX}, *messages],
        "stream": True,
        "think": False,
        "options": {"temperature": temperature},
    }
    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
        async with client.stream("POST", f"{config.OLLAMA_URL}/api/chat", json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                data = json.loads(line)
                if data.get("error"):
                    raise ProviderError(data["error"])
                piece = data.get("message", {}).get("content", "")
                if piece:
                    yield piece


# ---------- Claude ----------

async def _stream_claude(system: str, messages: list[dict], temperature: float) -> AsyncIterator[str]:
    if not config.CLAUDE_ENABLED:
        raise ProviderError("Claude is not configured. Set ANTHROPIC_API_KEY to enable it.")
    import anthropic  # imported lazily so the app runs without Claude configured

    client = anthropic.AsyncAnthropic()
    async with client.beta.messages.stream(
        model=config.CLAUDE_MODEL,
        max_tokens=16000,
        system=system,
        messages=messages,
        output_config={"effort": "low"},  # grounded Q&A over provided sources needs little deliberation
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if the request is declined, the API retries it on a suitable fallback model
    ) as stream:
        async for text in stream.text_stream:
            yield text
        final = await stream.get_final_message()
        if final.stop_reason == "refusal":
            yield "\n\n_The model declined to answer this question._"


_PROVIDERS = {"cloud": _stream_cloud, "ollama": _stream_ollama, "claude": _stream_claude}


async def stream_answer(provider: str, messages: list[dict], system: str = SYSTEM_PROMPT, temperature: float = 0.2) -> AsyncIterator[str]:
    fn = _PROVIDERS.get(provider)
    if fn is None:
        raise ProviderError(f"Unknown provider: {provider}")
    async for piece in fn(system, messages, temperature):
        yield piece


async def complete(provider: str, prompt: str, system: str = "You are a helpful assistant.", temperature: float = 0.4) -> str:
    parts = [p async for p in stream_answer(provider, [{"role": "user", "content": prompt}], system, temperature)]
    return "".join(parts).strip()
