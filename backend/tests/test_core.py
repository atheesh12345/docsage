import numpy as np

from app.chunker import Section, chunk_sections
from app.crawler import extract, in_scope, normalize_url
from app.rag import build_messages, search_query
from app.search import BM25, hybrid_search, rrf, tokenize


# ---------- chunker ----------

def test_short_section_is_one_chunk():
    out = chunk_sections([Section("Intro", "A" * 100)], size=500, overlap=50)
    assert out == [("Intro", "A" * 100)]


def test_long_section_is_split_with_overlap_and_keeps_heading():
    sentences = " ".join(f"Sentence number {i} explains a detail." for i in range(60))
    out = chunk_sections([Section("Setup", sentences)], size=300, overlap=60)
    assert len(out) > 3
    assert all(h == "Setup" for h, _ in out)
    assert all(len(t) <= 300 for _, t in out)
    # consecutive chunks share some text because of the overlap
    assert out[0][1][-20:] in out[1][1] or out[1][1][:20] in out[0][1]


def test_tiny_fragments_are_dropped():
    assert chunk_sections([Section("Nav", "Home")], size=500, overlap=0) == []


# ---------- crawler ----------

def test_normalize_url_strips_fragment_query_and_trailing_slash():
    assert normalize_url("https://Docs.Example.com/guide/?a=1#top") == "https://docs.example.com/guide"


def test_in_scope_stays_under_start_path():
    root = "https://example.com/docs"
    assert in_scope("https://example.com/docs/install", root)
    assert not in_scope("https://example.com/blog/post", root)
    assert not in_scope("https://other.com/docs/x", root)
    assert not in_scope("https://example.com/docs/logo.png", root)


def test_extract_splits_by_heading_and_drops_navigation():
    html = """<html><head><title>Guide</title></head><body>
      <nav><a href="/docs/a">Menu link text that should not be indexed</a></nav>
      <main>
        <h1>Install</h1><p>Run pip install thing.</p>
        <h2>Configure</h2><p>Set the API key.</p><pre>export KEY=1</pre>
      </main></body></html>"""
    page, links = extract(html, "https://example.com/docs/guide")
    assert page.title == "Guide"
    assert [s.heading for s in page.sections] == ["Install", "Configure"]
    assert "Menu link" not in " ".join(s.text for s in page.sections)
    assert "```\nexport KEY=1\n```" in page.sections[1].text
    assert "https://example.com/docs/a" in links


# ---------- search ----------

def test_tokenize_removes_stopwords():
    assert tokenize("How do I use the useState hook?") == ["use", "usestate", "hook"]


def test_tokenize_matches_hyphenated_and_joined_words():
    assert "cleanup" in tokenize("Defining Clean-up Actions")
    assert {"clean", "up"} <= set(tokenize("Defining Clean-up Actions"))


def test_bm25_prefers_exact_term():
    bm = BM25(["the config file lives here", "call useEffect for side effects", "general text"])
    scores = bm.scores("useEffect")
    assert int(np.argmax(scores)) == 1


def test_rrf_rewards_items_ranked_well_in_both_lists():
    fused = rrf([[1, 2, 3], [3, 1, 2]])
    assert max(fused, key=fused.get) == 1


def _chunk(text, vec, url="u"):
    v = np.asarray(vec, dtype=np.float32)
    return {"heading": "", "text": text, "embedding": v / np.linalg.norm(v), "url": url, "title": "t"}


def test_hybrid_search_modes():
    chunks = [
        _chunk("authentication with tokens", [1, 0, 0], "a"),
        _chunk("the ERR_SSL_PROTOCOL error code", [0, 1, 0], "b"),
        _chunk("unrelated", [0, 0, 1], "c"),
    ]
    q = np.asarray([1, 0, 0], dtype=np.float32)
    assert hybrid_search(chunks, q, "login", 1, "dense")[0].chunk["url"] == "a"
    assert hybrid_search(chunks, q, "ERR_SSL_PROTOCOL", 1, "keyword")[0].chunk["url"] == "b"
    top2 = {h.chunk["url"] for h in hybrid_search(chunks, q, "ERR_SSL_PROTOCOL", 2, "hybrid")}
    assert top2 == {"a", "b"}


# ---------- prompt building ----------

def test_build_messages_numbers_sources_and_starts_with_user():
    sources = [{"n": 1, "title": "T", "heading": "H", "url": "https://x", "text": "body"}]
    history = [{"role": "assistant", "content": "orphan"}, {"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"}]
    msgs = build_messages("q2", sources, history)
    assert msgs[0] == {"role": "user", "content": "q1"}
    assert msgs[-1]["role"] == "user"
    assert "[1] T — H" in msgs[-1]["content"] and "Question: q2" in msgs[-1]["content"]


def test_short_follow_up_includes_previous_question_for_retrieval():
    history = [{"role": "user", "content": "How do I configure routing?"}]
    assert search_query("and in v2?", history) == "How do I configure routing? and in v2?"
    long_q = "How do I write a custom middleware that logs every request?"
    assert search_query(long_q, history) == long_q
