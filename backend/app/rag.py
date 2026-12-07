"""Retrieval-augmented generation: retrieve sources, build the prompt, stream the answer."""
from collections.abc import AsyncIterator

from . import config, db, embeddings, llm
from .search import Hit, hybrid_search

MAX_HISTORY_TURNS = 6


async def retrieve(collection_id: int, query: str, top_k: int | None = None, mode: str = "hybrid") -> list[Hit]:
    chunks = db.load_chunks(collection_id)
    if not chunks:
        return []
    qvec = await embeddings.embed_query(query)
    return hybrid_search(chunks, qvec, query, top_k or config.TOP_K, mode)


def source_payload(hits: list[Hit]) -> list[dict]:
    return [
        {
            "n": i + 1,
            "url": h.chunk["url"],
            "title": h.chunk["title"],
            "heading": h.chunk["heading"],
            "text": h.chunk["text"],
            "score": round(h.score, 4),
            "dense_rank": h.dense_rank,
            "keyword_rank": h.keyword_rank,
        }
        for i, h in enumerate(hits)
    ]


def build_messages(question: str, sources: list[dict], history: list[dict]) -> list[dict]:
    blocks = [
        f"[{s['n']}] {s['title']} — {s['heading']}\nURL: {s['url']}\n{s['text']}" for s in sources
    ]
    context = "\n\n---\n\n".join(blocks) if blocks else "(no sources found)"
    trimmed = [m for m in history if m.get("role") in ("user", "assistant") and m.get("content")]
    trimmed = trimmed[-MAX_HISTORY_TURNS * 2 :]
    # The API requires the conversation to start with a user turn.
    while trimmed and trimmed[0]["role"] != "user":
        trimmed.pop(0)
    user_turn = f"<sources>\n{context}\n</sources>\n\nQuestion: {question}"
    return [*({"role": m["role"], "content": m["content"]} for m in trimmed), {"role": "user", "content": user_turn}]


def search_query(question: str, history: list[dict]) -> str:
    """Short follow-ups ("what about in v2?") are retrieved together with the previous question."""
    prev = [m["content"] for m in history if m.get("role") == "user"]
    if prev and len(question.split()) < 8:
        return f"{prev[-1]} {question}"
    return question


async def answer(collection_id: int, question: str, history: list[dict], provider: str) -> AsyncIterator[dict]:
    hits = await retrieve(collection_id, search_query(question, history))
    sources = source_payload(hits)
    yield {"type": "sources", "sources": sources}
    async for piece in llm.stream_answer(provider, build_messages(question, sources, history)):
        yield {"type": "token", "text": piece}
    yield {"type": "done"}
