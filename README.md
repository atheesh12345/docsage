# 📚 DocSage — chat with any website or docs

Point DocSage at a documentation site (or upload a PDF). It crawls the pages, indexes them, and answers questions
**with clickable citations** to the exact page each fact came from. A built-in **evaluation page** measures how
well retrieval works, so improvements are measured instead of guessed.

**Live demo:** _add your Netlify link here_ (the first load can take up to a minute while the free server wakes up)

<!-- Add a demo GIF here: docs/demo.gif -->

![CI](https://github.com/<your-github-id>/docsage/actions/workflows/ci.yml/badge.svg)

## Features

- **Crawl any docs site.** Same-site breadth-first crawler that respects `robots.txt`, skips navigation and footers, and splits pages by heading.
- **PDF upload.** One document per page, so citations point to the exact page.
- **Hybrid search.** Vector search (meaning) and BM25 (exact keywords such as function names and error codes), merged with Reciprocal Rank Fusion.
- **Streaming answers with citations.** Tokens arrive over Server-Sent Events. `[2]` markers become chips that jump to the source snippet.
- **Shows why each source was picked.** Every source shows its rank in vector search and in keyword search.
- **Retrieval evaluation.** An LLM writes test questions from random chunks, then Hit@k and MRR are compared across vector, keyword and hybrid search.
- **Choice of model.** Free cloud APIs (Groq, Gemini, OpenRouter), a local Ollama model, or Claude, all behind one interface.
- **Follow-up questions.** Short follow-ups ("what about v2?") are searched together with the previous question.

## Architecture

```
            ┌──────────── Vue 3 + TypeScript (Vite) ────────────┐
            │  Collections · Chat (SSE stream) · Sources · Eval │
            └───────────────────────┬───────────────────────────┘
                                    │ REST + Server-Sent Events
┌───────────────────────────────────▼──────────────────────────────────┐
│ FastAPI                                                              │
│                                                                      │
│  Ingest (background job)          Query                              │
│  crawler ─► chunker ─► embed ─┐   question ─► embed ─► hybrid search │
│  PDF ─────►┘                  ▼                    (vector + BM25,   │
│                         SQLite (chunks +            RRF fusion)      │
│                         float32 vectors)                 │           │
│                                                          ▼           │
│                                    prompt with numbered sources      │
│                                                          │           │
└──────────────────────────────────────────────────────────┼───────────┘
                 │ embeddings                              │ streamed answer
      fastembed (nomic-embed-text, in-process)  Groq / Gemini / OpenRouter / Ollama / Claude
```

### Design decisions

| Decision | Why |
|---|---|
| **SQLite + NumPy for vectors** instead of a vector database | A collection of a few thousand chunks is searched in milliseconds with one matrix multiply. One file to back up, nothing extra to run. The search module is isolated, so swapping in pgvector later is a small change. |
| **Hybrid search (BM25 + vectors)** | Embeddings blur exact tokens like `useEffect` or `ERR_SSL_PROTOCOL`, and keyword search misses paraphrases. The evaluation page shows the difference on your own data. |
| **Reciprocal Rank Fusion** | Combines rankings without calibrating two incompatible score scales. |
| **Heading-aware chunking with overlap** | A chunk never mixes two unrelated sections, and the heading travels with the chunk into the prompt and the citation. |
| **In-process embeddings, cloud generation** | The quantized embedding model (~130 MB) runs inside the API with ONNX Runtime, so there is no embedding server or second API key. Embedding one chunk at a time keeps the whole API under ~300 MB of RAM, which fits a free 512 MB host. Generation needs a large model, so it goes to a free hosted API. |
| **OpenAI-compatible provider interface** | Groq, Gemini and OpenRouter all speak it, so switching provider is a config change. |
| **SSE instead of WebSockets** | The stream is one-directional, so SSE is simpler and works through proxies. |

### Sample evaluation: Python tutorial (15 pages, 386 chunks, 12 questions)

| Search mode | Hit@5 | MRR |
|---|---|---|
| Vector only | 92% | 0.92 |
| Keyword (BM25) only | 100% | 0.94 |
| Hybrid (RRF) | 92% | 0.92 |

Keyword search wins here, and the evaluation caught a real issue. The test questions are written *from* chunks, so they
often reuse the chunk's exact terms, which favors BM25. On a hand-written question ("how do I run **cleanup** code?"
against a section titled "**Clean-up** Actions"), keyword search missed the right section. That led to a tokenizer fix
(hyphenated words also match their joined form). Next step: add hand-written paraphrased questions to balance the test set.

## Run it locally

**Prerequisites:** Python 3.11+, Node 20+, and a free API key from
[Groq](https://console.groq.com/keys) (or [Gemini](https://aistudio.google.com/apikey) / [OpenRouter](https://openrouter.ai/keys)).

The embedding model downloads automatically on first start (~130 MB).

```bash
# Backend
cd backend
python -m venv .venv
.venv/Scripts/activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # then paste your API key into .env
uvicorn app.main:app --reload --port 8000

# Frontend (second terminal)
cd frontend
npm install
npm run dev                     # http://localhost:5173
```

### With Docker

```bash
cp backend/.env.example backend/.env   # add your API key
docker compose up --build              # http://localhost:8000
```

## Deploy for free (Netlify + Render)

| Part | Host | Notes |
|---|---|---|
| API (FastAPI + embeddings) | **Render**, free web service | Built from the `Dockerfile` using `render.yaml`. Sleeps after 15 minutes idle; the frontend shows a "waking up" message. |
| Frontend (Vue build) | **Netlify** | Static files. `config.js` holds the API URL. |

1. **Render:** New → Blueprint → pick this repo. Paste your `GROQ_API_KEY` when asked. Copy the service URL, e.g. `https://docsage-api.onrender.com`.
2. **Netlify:** build the frontend (`npm run build`), set that URL in `dist/config.js`, and drag the `dist` folder onto [app.netlify.com/drop](https://app.netlify.com/drop).
   (Or connect the repo with base directory `frontend`, and commit `public/config.js` with the URL.)

`DEMO_MODE=true` (set in `render.yaml`) makes a public deployment safe to share:
- per-visitor hourly limits on chat, crawling and evaluation, so strangers cannot use up your API quota
- crawls are capped at 20 pages and PDFs at 5 MB
- a pre-built demo collection (`backend/seed/`) is loaded on first start and is read-only, because free hosts wipe the disk on restart

Rebuild the demo collection with `python -m scripts.build_seed "Python tutorial (demo)" https://docs.python.org/3/tutorial/ 15` from `backend/`.

## Tests

```bash
cd backend && pytest -q        # chunking, crawling, BM25, RRF, hybrid search, prompt building
cd frontend && npm test        # SSE stream parsing
```

GitHub Actions runs both suites and a production build on every push.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Embedding model status, demo settings and the configured chat models |
| `GET/POST` | `/api/collections` | List / create collections |
| `GET/DELETE` | `/api/collections/{id}` | Details (pages, jobs) / delete |
| `POST` | `/api/collections/{id}/crawl` | Start a crawl job `{url, max_pages}` |
| `POST` | `/api/collections/{id}/upload` | Upload a PDF |
| `GET` | `/api/collections/{id}/search?q=&mode=hybrid\|dense\|keyword` | Raw retrieval results |
| `POST` | `/api/collections/{id}/chat` | Streamed answer (SSE: `sources`, `token`…, `done`) |
| `POST` | `/api/collections/{id}/eval/generate?n=` | Generate a synthetic test set |
| `POST` | `/api/collections/{id}/eval/run` | Score retrieval modes on a test set |

Interactive docs are at `http://localhost:8000/docs`.

## Ideas for next steps

- Re-rank the top 20 results with a cross-encoder before answering
- Answer-quality evaluation (an LLM judge checking each answer is supported by its sources)
- Incremental re-crawl using `ETag` / `Last-Modified`
- Auth and per-user collections
