"""Background ingest jobs: crawl a website or parse an uploaded PDF, then chunk, embed and store."""
import io
import logging

from pypdf import PdfReader

from . import config, db, embeddings
from .chunker import Section, chunk_sections
from .crawler import crawl

log = logging.getLogger("docsage.ingest")


async def _store(collection_id: int, url: str, title: str, sections: list[Section]) -> int:
    chunks = chunk_sections(sections)
    if not chunks:
        return 0
    vectors = await embeddings.embed_documents([f"{h}\n{t}" for h, t in chunks])
    db.add_document(collection_id, url, title, chunks, vectors)
    return len(chunks)


async def run_crawl_job(job_id: int, collection_id: int, url: str, max_pages: int) -> None:
    db.update_job(job_id, status="running")
    pages = total = 0
    try:
        async for page in crawl(url, min(max_pages, config.MAX_CRAWL_PAGES)):
            total += await _store(collection_id, page.url, page.title, page.sections)
            pages += 1
            db.update_job(job_id, pages_done=pages, chunks_done=total, message=page.url)
        status = "done" if pages else "failed"
        msg = "" if pages else "No readable pages found (check the URL, or the site may block crawlers)."
        db.update_job(job_id, status=status, message=msg)
    except Exception as exc:  # surface any failure to the UI instead of leaving the job hanging
        log.exception("crawl job %s failed", job_id)
        db.update_job(job_id, status="failed", message=str(exc)[:500])


def pdf_sections(data: bytes) -> tuple[str, list[tuple[int, Section]]]:
    reader = PdfReader(io.BytesIO(data))
    title = (reader.metadata.title if reader.metadata and reader.metadata.title else "") or ""
    pages = []
    for i, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append((i, Section(f"Page {i}", text)))
    return title, pages


async def run_pdf_job(job_id: int, collection_id: int, filename: str, data: bytes) -> None:
    db.update_job(job_id, status="running")
    try:
        title, pages = pdf_sections(data)
        title = title or filename
        total = 0
        # One "document" per page so citations can point to the exact page.
        for n, (page_no, section) in enumerate(pages, start=1):
            total += await _store(collection_id, f"{filename}#page={page_no}", f"{title} (p. {page_no})", [section])
            db.update_job(job_id, pages_done=n, chunks_done=total)
        if not pages:
            db.update_job(job_id, status="failed", message="No extractable text (the PDF may be scanned images).")
        else:
            db.update_job(job_id, status="done", message="")
    except Exception as exc:
        log.exception("pdf job %s failed", job_id)
        db.update_job(job_id, status="failed", message=str(exc)[:500])
