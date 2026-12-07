"""DocSage HTTP API."""
import asyncio
import json
import logging
import shutil
import sqlite3
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, HttpUrl

from . import config, db, embeddings, evaluation, ingest, llm, rag

logging.basicConfig(level=logging.INFO)
MAX_PDF_BYTES = (5 if config.DEMO_MODE else 25) * 1024 * 1024
_background: set[asyncio.Task] = set()


_protected: set[int] = set()  # demo mode: seeded collections visitors cannot change


def _seed_database() -> None:
    """Free hosts start with an empty disk, so copy in a pre-built demo database on first start."""
    if config.DB_PATH.exists() or not config.SEED_DB.exists():
        return
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(config.SEED_DB, config.DB_PATH)
    logging.info("Seeded database from %s", config.SEED_DB)


def _seed_collection_ids() -> set[int]:
    if not config.SEED_DB.exists():
        return set()
    with sqlite3.connect(f"file:{config.SEED_DB}?mode=ro", uri=True) as conn:
        return {row[0] for row in conn.execute("SELECT id FROM collections")}


@asynccontextmanager
async def lifespan(_: FastAPI):
    _seed_database()
    db.init()
    if config.DEMO_MODE:
        _protected.update(_seed_collection_ids())
    _spawn(asyncio.to_thread(embeddings.warm_up))  # load the embedding model without delaying startup
    yield


app = FastAPI(title="DocSage", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_origin_regex=config.CORS_ORIGIN_REGEX or None,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------- demo-mode rate limits (per visitor IP, sliding one-hour window) ----------

RATE_LIMITS = {"chat": 30, "ingest": 5, "eval": 5, "create": 10}
_hits: dict[tuple[str, str], deque] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")  # set by the hosting proxy
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def _rate_limit(request: Request, bucket: str) -> None:
    if not config.DEMO_MODE:
        return
    now = time.monotonic()
    window = _hits[(_client_ip(request), bucket)]
    while window and now - window[0] > 3600:
        window.popleft()
    if len(window) >= RATE_LIMITS[bucket]:
        raise HTTPException(429, "Demo limit reached for this hour. Run DocSage locally for unlimited use.")
    window.append(now)


def _require_editable(collection_id: int) -> None:
    if collection_id in _protected:
        raise HTTPException(403, "The demo collection is read-only. Create your own collection to add pages.")


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _background.add(task)  # keep a reference so the task is not garbage-collected
    task.add_done_callback(_background.discard)


def _require_collection(collection_id: int) -> dict:
    col = db.get_collection(collection_id)
    if not col:
        raise HTTPException(404, "Collection not found")
    return col


# ---------- models ----------

class CollectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class CrawlIn(BaseModel):
    url: HttpUrl
    max_pages: int = Field(default=50, ge=1, le=500)


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessage] = []
    provider: str | None = None  # defaults to the first configured provider


class TestItem(BaseModel):
    question: str
    expected_url: str


class EvalIn(BaseModel):
    testset: list[TestItem] = Field(min_length=1, max_length=200)
    k: int = Field(default=5, ge=1, le=20)


# ---------- routes ----------

@app.get("/api/health")
async def health():
    return {
        "ok": True,
        "embeddings": embeddings.is_loaded(),
        "embed_model": config.EMBED_MODEL,
        "demo": config.DEMO_MODE,
        "max_crawl_pages": config.MAX_CRAWL_PAGES,
        "protected": sorted(_protected),
        "providers": llm.providers(),
        "default_provider": llm.default_provider(),
    }


@app.get("/api/collections")
def list_collections():
    return db.list_collections()


@app.post("/api/collections", status_code=201)
def create_collection(body: CollectionIn, request: Request):
    _rate_limit(request, "create")
    return db.create_collection(body.name.strip())


@app.get("/api/collections/{collection_id}")
def get_collection(collection_id: int):
    col = _require_collection(collection_id)
    return {**col, "documents": db.list_documents(collection_id), "jobs": db.list_jobs(collection_id)}


@app.delete("/api/collections/{collection_id}", status_code=204)
def delete_collection(collection_id: int):
    _require_collection(collection_id)
    _require_editable(collection_id)
    db.delete_collection(collection_id)


@app.post("/api/collections/{collection_id}/crawl", status_code=202)
async def start_crawl(collection_id: int, body: CrawlIn, request: Request):
    _require_collection(collection_id)
    _require_editable(collection_id)
    _rate_limit(request, "ingest")
    job_id = db.create_job(collection_id, str(body.url))
    _spawn(ingest.run_crawl_job(job_id, collection_id, str(body.url), body.max_pages))
    return {"job_id": job_id}


@app.post("/api/collections/{collection_id}/upload", status_code=202)
async def upload_pdf(collection_id: int, request: Request, file: UploadFile = File(...)):
    _require_collection(collection_id)
    _require_editable(collection_id)
    _rate_limit(request, "ingest")
    name = Path(file.filename or "document.pdf").name
    if not name.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported")
    data = await file.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(413, f"PDF is larger than {MAX_PDF_BYTES // 2**20} MB")
    job_id = db.create_job(collection_id, name)
    _spawn(ingest.run_pdf_job(job_id, collection_id, name, data))
    return {"job_id": job_id}


@app.get("/api/collections/{collection_id}/jobs")
def jobs(collection_id: int):
    _require_collection(collection_id)
    return db.list_jobs(collection_id)


@app.get("/api/collections/{collection_id}/search")
async def search(collection_id: int, q: str, mode: str = "hybrid", k: int = 5):
    _require_collection(collection_id)
    if mode not in ("hybrid", "dense", "keyword"):
        raise HTTPException(400, "mode must be hybrid, dense or keyword")
    return rag.source_payload(await rag.retrieve(collection_id, q, k, mode))


@app.post("/api/collections/{collection_id}/chat")
async def chat(collection_id: int, body: ChatIn, request: Request):
    """Stream the answer as Server-Sent Events: a `sources` event, then `token` events, then `done`."""
    _require_collection(collection_id)
    _rate_limit(request, "chat")
    provider = body.provider or llm.default_provider()
    if provider not in ("cloud", "ollama", "claude"):
        raise HTTPException(400, "provider must be cloud, ollama or claude")
    history = [m.model_dump() for m in body.history]

    async def events():
        try:
            async for event in rag.answer(collection_id, body.question, history, provider):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:
            logging.exception("chat failed")
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)[:300]})}\n\n"

    # X-Accel-Buffering stops reverse proxies (Render, nginx) from holding back the stream.
    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@app.post("/api/collections/{collection_id}/eval/generate")
async def eval_generate(collection_id: int, request: Request, n: int = 15, provider: str | None = None):
    _require_collection(collection_id)
    _rate_limit(request, "eval")
    try:
        return await evaluation.generate_testset(collection_id, max(1, min(n, 50)), provider or llm.default_provider())
    except llm.ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.post("/api/collections/{collection_id}/eval/run")
async def eval_run(collection_id: int, body: EvalIn):
    _require_collection(collection_id)
    return await evaluation.evaluate(collection_id, [t.model_dump() for t in body.testset], body.k)


# Serve the built frontend (production / Docker) when it exists.
_dist = Path(__file__).resolve().parent.parent / "static"
if _dist.is_dir():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        return FileResponse(_dist / "index.html")
