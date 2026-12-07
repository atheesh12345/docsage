"""Runtime configuration, read from environment variables (or backend/.env) with sensible defaults."""
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

DATA_DIR = Path(os.getenv("DOCSAGE_DATA_DIR", BACKEND_DIR / "data"))
DB_PATH = DATA_DIR / "docsage.db"

# ---------- Embeddings (in-process, fastembed) ----------
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-ai/nomic-embed-text-v1.5-Q")  # quantized, ~130 MB
EMBED_CACHE_DIR = os.getenv("EMBED_CACHE_DIR") or None  # None = fastembed's default cache folder
EMBED_BATCH_SIZE = int(os.getenv("EMBED_BATCH_SIZE", "1"))  # 1 keeps peak RAM low; raise on a bigger machine
EMBED_THREADS = int(os.getenv("EMBED_THREADS", "0")) or None  # None = all cores

# ---------- Optional local chat model (Ollama) ----------
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", "qwen3-vl:4b")
OLLAMA_CHAT_ENABLED = os.getenv("OLLAMA_CHAT_ENABLED", "false").lower() == "true"
# Qwen3 models think before answering even when the API's `think` flag is off; the
# "/no_think" soft switch in the prompt makes local answers much faster.
OLLAMA_PROMPT_SUFFIX = os.getenv("OLLAMA_PROMPT_SUFFIX", " /no_think" if "qwen3" in OLLAMA_CHAT_MODEL else "")

# ---------- Cloud chat model (any OpenAI-compatible API) ----------
# Presets for free tiers. Pick one with CLOUD_PROVIDER, or set CLOUD_BASE_URL / CLOUD_MODEL yourself.
CLOUD_PRESETS = {
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b", "GROQ_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash", "GEMINI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "meta-llama/llama-3.3-70b-instruct:free", "OPENROUTER_API_KEY"),
}
CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "groq").lower()
_base, _model, _key_var = CLOUD_PRESETS.get(CLOUD_PROVIDER, ("", "", "CLOUD_API_KEY"))
CLOUD_BASE_URL = os.getenv("CLOUD_BASE_URL", _base).rstrip("/")
CLOUD_MODEL = os.getenv("CLOUD_MODEL", _model)
CLOUD_API_KEY = os.getenv("CLOUD_API_KEY") or os.getenv(_key_var, "")
CLOUD_ENABLED = bool(CLOUD_API_KEY and CLOUD_BASE_URL and CLOUD_MODEL)

# ---------- Claude (optional, paid) ----------
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
CLAUDE_ENABLED = bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))

# ---------- Retrieval ----------
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "900"))        # characters
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "150"))  # characters
TOP_K = int(os.getenv("TOP_K", "5"))
MAX_CRAWL_PAGES = int(os.getenv("MAX_CRAWL_PAGES", "200"))

# ---------- Hosting ----------
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
# Allow any Netlify site by default, so the hosted frontend works without knowing its URL in advance.
CORS_ORIGIN_REGEX = os.getenv("CORS_ORIGIN_REGEX", r"https://[a-z0-9-]+\.netlify\.app")

# Public demo mode: per-visitor rate limits, smaller crawls, and the seeded demo collection is read-only.
DEMO_MODE = os.getenv("DEMO_MODE", "false").lower() == "true"
if DEMO_MODE:
    MAX_CRAWL_PAGES = min(MAX_CRAWL_PAGES, int(os.getenv("DEMO_MAX_CRAWL_PAGES", "20")))
# A pre-built database copied into DATA_DIR on first start (free hosts wipe the disk on restart).
SEED_DB = Path(os.getenv("DOCSAGE_SEED_DB", BACKEND_DIR / "seed" / "docsage-seed.db"))
