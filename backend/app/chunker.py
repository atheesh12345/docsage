"""Heading-aware text chunking.

Pages are first split into sections at their headings, so a chunk never mixes two
unrelated topics. Long sections are then split into overlapping windows that break
on paragraph or sentence boundaries where possible.
"""
import re
from dataclasses import dataclass

from . import config


@dataclass
class Section:
    heading: str
    text: str


def _split_long(text: str, size: int, overlap: int) -> list[str]:
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            window = text[start:end]
            # Prefer to break on a paragraph, then a sentence, then a space.
            for sep in ("\n\n", ". ", "\n", " "):
                cut = window.rfind(sep)
                if cut > size * 0.5:
                    end = start + cut + len(sep)
                    break
        pieces.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [p for p in pieces if p]


def chunk_sections(sections: list[Section], size: int | None = None, overlap: int | None = None) -> list[tuple[str, str]]:
    """Return a list of (heading, chunk_text)."""
    size = size or config.CHUNK_SIZE
    overlap = config.CHUNK_OVERLAP if overlap is None else overlap
    out: list[tuple[str, str]] = []
    for sec in sections:
        body = re.sub(r"[ \t]+", " ", sec.text)
        body = re.sub(r"\n{3,}", "\n\n", body)
        for piece in _split_long(body, size, overlap):
            if len(piece) >= 40:  # drop navigation crumbs and other tiny fragments
                out.append((sec.heading, piece))
    return out
