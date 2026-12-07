"""A polite, same-site documentation crawler.

- Breadth-first from a start URL, staying under the start URL's host and path prefix
- Respects robots.txt and caps the number of pages
- Extracts the main content and splits it into heading sections
"""
import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from .chunker import Section

USER_AGENT = "DocSageBot/1.0 (+https://github.com/)"
SKIP_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".zip",
    ".tar", ".gz", ".mp4", ".mp3", ".woff", ".woff2", ".ttf", ".xml", ".json",
)
NOISE_TAGS = ["script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "button"]
HEADING_TAGS = ["h1", "h2", "h3", "h4"]


@dataclass
class Page:
    url: str
    title: str
    sections: list[Section]


def normalize_url(url: str) -> str:
    """Drop fragments and query strings and trailing slashes so each page is visited once."""
    url, _ = urldefrag(url)
    p = urlparse(url)
    path = p.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    return f"{p.scheme}://{p.netloc.lower()}{path}"


def in_scope(url: str, root: str) -> bool:
    u, r = urlparse(url), urlparse(root)
    if u.scheme not in ("http", "https") or u.netloc.lower() != r.netloc.lower():
        return False
    if u.path.lower().endswith(SKIP_EXTENSIONS):
        return False
    prefix = r.path.rsplit("/", 1)[0] if "." in r.path.rsplit("/", 1)[-1] else r.path.rstrip("/")
    return u.path.startswith(prefix)


def extract(html: str, url: str) -> tuple[Page, list[str]]:
    """Return the page's content (split by headings) and the links found on it."""
    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else url

    links = [urljoin(url, a["href"]) for a in soup.find_all("a", href=True)]

    for tag in soup(NOISE_TAGS):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.find(attrs={"role": "main"}) or soup.body or soup

    sections: list[Section] = []
    heading = title
    buf: list[str] = []
    for el in root.find_all(HEADING_TAGS + ["p", "li", "pre", "td", "blockquote", "dd", "dt"]):
        # Skip elements nested inside another collected element (e.g. <p> inside <li>).
        if el.find_parent(["p", "li", "pre", "td", "blockquote"]):
            continue
        if el.name in HEADING_TAGS:
            if buf:
                sections.append(Section(heading, "\n\n".join(buf)))
                buf = []
            # Docs sites often append anchor symbols such as "¶" or "#" to headings.
            heading = el.get_text(" ", strip=True).rstrip("¶#🔗 ").strip() or heading
        else:
            text = el.get_text("\n" if el.name == "pre" else " ", strip=True)
            if text:
                buf.append(f"```\n{text}\n```" if el.name == "pre" else text)
    if buf:
        sections.append(Section(heading, "\n\n".join(buf)))

    return Page(url=url, title=title, sections=sections), links


async def _load_robots(client: httpx.AsyncClient, root: str) -> RobotFileParser:
    p = urlparse(root)
    rp = RobotFileParser()
    try:
        resp = await client.get(f"{p.scheme}://{p.netloc}/robots.txt")
        rp.parse(resp.text.splitlines() if resp.status_code == 200 else [])
    except httpx.HTTPError:
        rp.parse([])
    return rp


async def crawl(start_url: str, max_pages: int, concurrency: int = 4) -> AsyncIterator[Page]:
    """Yield pages as they are fetched."""
    root = normalize_url(start_url)
    seen = {root}
    queue: asyncio.Queue[str] = asyncio.Queue()
    queue.put_nowait(root)
    fetched = 0

    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=20.0
    ) as client:
        robots = await _load_robots(client, root)

        async def fetch(url: str) -> tuple[Page | None, list[str]]:
            if not robots.can_fetch(USER_AGENT, url):
                return None, []
            try:
                resp = await client.get(url)
            except httpx.HTTPError:
                return None, []
            if resp.status_code != 200 or "text/html" not in resp.headers.get("content-type", ""):
                return None, []
            return extract(resp.text, str(resp.url))

        while not queue.empty() and fetched < max_pages:
            batch = []
            while not queue.empty() and len(batch) < concurrency and fetched + len(batch) < max_pages:
                batch.append(queue.get_nowait())
            results = await asyncio.gather(*(fetch(u) for u in batch))
            for page, links in results:
                for link in links:
                    norm = normalize_url(link)
                    if norm not in seen and in_scope(norm, root):
                        seen.add(norm)
                        queue.put_nowait(norm)
                if page and page.sections:
                    fetched += 1
                    yield page
