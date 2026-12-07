"""Retrieval evaluation.

1. Build a synthetic test set: sample chunks and ask the LLM to write a question each
   chunk answers. The chunk's source page becomes the expected answer location.
2. Run every question through dense-only, keyword-only and hybrid retrieval and report
   Hit@k (was the right page in the top k?) and MRR (how high was it ranked?).

This makes retrieval changes measurable instead of judged by feel.
"""
import json
import random
import re

from . import db, embeddings, llm
from .search import hybrid_search

QUESTION_PROMPT = """Here is an excerpt from technical documentation:

<excerpt>
{text}
</excerpt>

Write ONE question a developer might ask that this excerpt answers. Write it the way a real user
would phrase it, without copying long phrases from the excerpt. Reply with only the question."""


async def generate_testset(collection_id: int, n: int, provider: str, seed: int = 7) -> list[dict]:
    chunks = [c for c in db.load_chunks(collection_id) if len(c["text"]) > 200]
    random.Random(seed).shuffle(chunks)
    out = []
    for c in chunks[:n]:
        q = await llm.complete(provider, QUESTION_PROMPT.format(text=c["text"][:1500]))
        q = re.sub(r"^(question:\s*)", "", q.splitlines()[0] if q else "", flags=re.I).strip().strip('"')
        if q:
            out.append({"question": q, "expected_url": c["url"], "source_heading": c["heading"]})
    return out


def _rank_of(hits, expected_url: str) -> int | None:
    for i, h in enumerate(hits):
        if h.chunk["url"] == expected_url:
            return i + 1
    return None


async def evaluate(collection_id: int, testset: list[dict], k: int = 5) -> dict:
    chunks = db.load_chunks(collection_id)
    modes = ("dense", "keyword", "hybrid")
    totals = {m: {"hits": 0, "rr": 0.0} for m in modes}
    rows = []
    for item in testset:
        qvec = await embeddings.embed_query(item["question"])
        row = {"question": item["question"], "expected_url": item["expected_url"], "ranks": {}}
        for m in modes:
            rank = _rank_of(hybrid_search(chunks, qvec, item["question"], k, m), item["expected_url"])
            row["ranks"][m] = rank
            if rank:
                totals[m]["hits"] += 1
                totals[m]["rr"] += 1.0 / rank
        rows.append(row)
    n = max(len(testset), 1)
    summary = {
        m: {"hit_rate": round(totals[m]["hits"] / n, 3), "mrr": round(totals[m]["rr"] / n, 3)} for m in modes
    }
    return {"k": k, "n": len(testset), "summary": summary, "rows": rows}


def dumps(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False)
