"""Text embeddings, computed in-process with fastembed (ONNX Runtime on the CPU).

No embedding server or API key is needed: the quantized nomic-embed-text model (~130 MB) is
downloaded once and runs inside the API process. With batch size 1 it stays under ~300 MB of
RAM, so it fits a free 512 MB host.
"""
import asyncio
import threading

import numpy as np

from . import config

# nomic-embed-text expects task prefixes for asymmetric search.
DOC_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "

_model = None
_load_lock = threading.Lock()  # model loading happens in worker threads
_run_lock = asyncio.Lock()     # one embedding job at a time keeps memory predictable


def _get_model():
    global _model
    if _model is None:
        with _load_lock:
            if _model is None:
                from fastembed import TextEmbedding  # heavy import, deferred until first use

                _model = TextEmbedding(
                    config.EMBED_MODEL, cache_dir=config.EMBED_CACHE_DIR, threads=config.EMBED_THREADS
                )
    return _model


def is_loaded() -> bool:
    return _model is not None


def warm_up() -> None:
    """Load the model ahead of the first request (called in the background at startup)."""
    _get_model().embed(["warm up"]).__next__()


def _embed_sync(texts: list[str]) -> np.ndarray:
    vectors = list(_get_model().embed(texts, batch_size=config.EMBED_BATCH_SIZE))
    arr = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    return arr / np.clip(norms, 1e-9, None)  # unit vectors: cosine == dot product


async def _embed(texts: list[str]) -> np.ndarray:
    async with _run_lock:
        return await asyncio.to_thread(_embed_sync, texts)


async def embed_documents(texts: list[str]) -> np.ndarray:
    return await _embed([DOC_PREFIX + t for t in texts])


async def embed_query(text: str) -> np.ndarray:
    return (await _embed([QUERY_PREFIX + text]))[0]
