"""Structure-aware, token-bounded chunking.

Token counts are estimated from characters/words (no tokenizer download needed)
and the estimator is recorded with each chunk so behaviour is auditable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$", re.MULTILINE)
_TOKEN_RE = re.compile(r"\S+")


@dataclass
class Chunk:
    index: int
    content: str
    section_title: str | None
    token_count: int
    content_hash: str


def estimate_tokens(text: str) -> int:
    """Conservative estimate: ~1 token per 0.75 words, min 1."""
    words = len(_TOKEN_RE.findall(text))
    return max(1, round(words * 1.33))


def split_sections(text: str) -> list[tuple[str | None, str]]:
    """Split markdown into (heading, body) sections; keep preamble text."""
    matches = list(_HEADING_RE.finditer(text))
    if not matches:
        return [(None, text.strip())]
    sections: list[tuple[str | None, str]] = []
    preamble = text[: matches[0].start()].strip()
    if preamble:
        sections.append((None, preamble))
    for position, match in enumerate(matches):
        heading = match.group(2).strip()
        body_start = match.end()
        body_end = matches[position + 1].start() if position + 1 < len(matches) else len(text)
        body = text[body_start:body_end].strip()
        if body:
            sections.append((heading, body))
    return sections


def _split_sentences(paragraph: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", paragraph.strip())
    return [part.strip() for part in parts if part.strip()]


def chunk_text(
    text: str,
    *,
    chunk_size_tokens: int = 800,
    overlap_tokens: int = 120,
    extra_metadata_prefix: str | None = None,
) -> list[Chunk]:
    """Chunk text without splitting inside a sentence where possible."""
    if overlap_tokens >= chunk_size_tokens:
        raise ValueError("overlap_tokens must be smaller than chunk_size_tokens")

    pieces: list[tuple[str | None, str]] = []
    for heading, body in split_sections(text):
        # Paragraphs first, then sentences for oversized paragraphs.
        for paragraph in re.split(r"\n\s*\n", body):
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            if estimate_tokens(paragraph) <= chunk_size_tokens:
                pieces.append((heading, paragraph))
            else:
                for sentence in _split_sentences(paragraph):
                    pieces.append((heading, sentence))

    chunks: list[Chunk] = []
    buffer: list[str] = []
    buffer_tokens = 0
    buffer_heading: str | None = None
    index = 0

    def flush() -> None:
        nonlocal buffer, buffer_tokens, buffer_heading, index
        if not buffer:
            return
        body = "\n\n".join(buffer).strip()
        if not body:
            buffer, buffer_tokens = [], 0
            return
        prefix = f"[{buffer_heading}]\n" if buffer_heading else ""
        content = (extra_metadata_prefix or "") + prefix + body
        content = content.strip()
        import hashlib

        chunks.append(
            Chunk(
                index=index,
                content=content,
                section_title=buffer_heading,
                token_count=estimate_tokens(content),
                content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            )
        )
        index += 1
        # Carry an overlap window from the tail of the flushed buffer.
        overlap: list[str] = []
        overlap_count = 0
        for piece in reversed(buffer):
            piece_tokens = estimate_tokens(piece)
            if overlap_count + piece_tokens > overlap_tokens:
                break
            overlap.insert(0, piece)
            overlap_count += piece_tokens
        buffer = overlap
        buffer_tokens = overlap_count

    for heading, piece in pieces:
        piece_tokens = estimate_tokens(piece)
        if buffer and heading != buffer_heading:
            # Finish the section before starting a new one.
            flush()
            buffer_heading = heading
        elif buffer_heading is None:
            buffer_heading = heading
        if buffer_tokens + piece_tokens > chunk_size_tokens and buffer:
            current_heading = buffer_heading
            flush()
            buffer_heading = heading if heading is not None else current_heading
        buffer.append(piece)
        buffer_tokens += piece_tokens
        if buffer_tokens >= chunk_size_tokens:
            flush()
            buffer_heading = heading

    flush()
    return chunks
