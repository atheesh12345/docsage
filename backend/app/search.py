"""Hybrid retrieval: dense vectors + BM25 keywords, merged with Reciprocal Rank Fusion.

Dense search finds paraphrases ("how do I log in" ~ "authentication"); BM25 finds exact
terms such as function names and error codes that embeddings often blur. RRF combines
the two rankings without needing to calibrate their score scales.
"""
import math
import re
from collections import Counter
from dataclasses import dataclass

import numpy as np

TOKEN_RE = re.compile(r"[a-z0-9_]+(?:-[a-z0-9_]+)*")
STOPWORDS = frozenset(
    "a an and are as at be by for from how i in is it of on or that the this to was what when where which who why with you your do does can".split()
)


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens. Hyphenated words also yield their joined form, so "clean-up" matches "cleanup"."""
    out: list[str] = []
    for word in TOKEN_RE.findall(text.lower()):
        parts = word.split("-")
        if len(parts) > 1:
            out.append("".join(parts))
        out.extend(parts)
    return [t for t in out if t not in STOPWORDS]


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(d)) for d in docs]
        self.lengths = [sum(c.values()) for c in self.docs]
        self.avgdl = (sum(self.lengths) / len(self.lengths)) if self.lengths else 0.0
        df: Counter = Counter()
        for c in self.docs:
            df.update(c.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: str) -> np.ndarray:
        terms = tokenize(query)
        out = np.zeros(len(self.docs), dtype=np.float32)
        for i, (counts, length) in enumerate(zip(self.docs, self.lengths)):
            s = 0.0
            for t in terms:
                tf = counts.get(t)
                if tf:
                    denom = tf + self.k1 * (1 - self.b + self.b * length / (self.avgdl or 1))
                    s += self.idf[t] * tf * (self.k1 + 1) / denom
            out[i] = s
        return out


def rrf(rankings: list[list[int]], k: int = 60) -> dict[int, float]:
    """Reciprocal Rank Fusion over several ranked lists of item indices."""
    fused: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (k + rank + 1)
    return fused


@dataclass
class Hit:
    chunk: dict
    score: float
    dense_rank: int | None
    keyword_rank: int | None


def hybrid_search(chunks: list[dict], query_vec: np.ndarray, query: str, top_k: int, mode: str = "hybrid") -> list[Hit]:
    if not chunks:
        return []
    pool = max(top_k * 4, 20)

    matrix = np.stack([c["embedding"] for c in chunks])
    dense_scores = matrix @ query_vec
    dense_rank = list(np.argsort(-dense_scores)[:pool])

    bm25 = BM25([f"{c['heading']} {c['text']}" for c in chunks])
    kw_scores = bm25.scores(query)
    kw_rank = [i for i in np.argsort(-kw_scores)[:pool] if kw_scores[i] > 0]

    if mode == "dense":
        fused = {int(i): float(dense_scores[i]) for i in dense_rank}
    elif mode == "keyword":
        fused = {int(i): float(kw_scores[i]) for i in kw_rank}
    else:
        fused = rrf([[int(i) for i in dense_rank], [int(i) for i in kw_rank]])

    dpos = {int(i): r for r, i in enumerate(dense_rank)}
    kpos = {int(i): r for r, i in enumerate(kw_rank)}
    best = sorted(fused.items(), key=lambda kv: kv[1], reverse=True)[:top_k]
    return [Hit(chunks[i], s, dpos.get(i), kpos.get(i)) for i, s in best]
