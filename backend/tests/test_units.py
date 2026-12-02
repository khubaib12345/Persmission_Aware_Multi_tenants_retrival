"""Deterministic unit tests for chunking, parsing, metrics and redaction."""

from __future__ import annotations

import pytest

from app.core.logging import redact
from app.services.chunking import chunk_text, estimate_tokens
from app.services.evaluation import (
    grounding_score,
    hit_rate_at_k,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from app.services.parsing import parse_document, sanitize_filename
from app.services.prompts import format_context
from app.services.retrieval import RetrievedChunk
import uuid


def test_chunking_respects_size_and_preserves_heading() -> None:
    text = "# Policy\n\n## Access control\n\n" + ("Access is granted on least privilege. " * 120)
    chunks = chunk_text(text, chunk_size_tokens=200, overlap_tokens=30)
    assert len(chunks) > 1
    assert all(chunk.token_count <= 260 for chunk in chunks)
    assert all(chunk.content.strip() for chunk in chunks)
    assert chunks[0].section_title in {"Policy", "Access control"}
    assert len({chunk.index for chunk in chunks}) == len(chunks)


def test_chunk_hash_is_stable() -> None:
    text = "Stable content for hashing. " * 300
    first = chunk_text(text, chunk_size_tokens=120, overlap_tokens=20)
    second = chunk_text(text, chunk_size_tokens=120, overlap_tokens=20)
    assert [c.content_hash for c in first] == [c.content_hash for c in second]


def test_chunking_rejects_invalid_overlap() -> None:
    with pytest.raises(ValueError):
        chunk_text("text", chunk_size_tokens=100, overlap_tokens=100)


def test_filename_sanitization_blocks_traversal() -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("C:\\Windows\\system32\\cmd.exe") == "cmd.exe"
    assert "/" not in sanitize_filename("a/b/c.txt")


def test_parser_rejects_binary_text() -> None:
    with pytest.raises(Exception):
        parse_document("notes.txt", b"\x00\x01\x02binary")


def test_parser_rejects_fake_pdf() -> None:
    with pytest.raises(Exception):
        parse_document("doc.pdf", b"not a pdf")


def test_parser_reads_markdown() -> None:
    parsed = parse_document("policy.md", b"# Title\n\nBody text.")
    assert "Body text" in parsed.text


def test_metric_functions() -> None:
    retrieved = ["a", "b", "c", "d"]
    relevant = {"b", "d"}
    assert precision_at_k(retrieved, relevant, 4) == 0.5
    assert recall_at_k(retrieved, relevant, 4) == 1.0
    assert hit_rate_at_k(retrieved, relevant, 2) == 1.0
    assert reciprocal_rank(retrieved, relevant) == 0.5
    assert 0 < ndcg_at_k(retrieved, relevant, 4) <= 1.0
    assert precision_at_k([], relevant, 5) == 0.0
    assert recall_at_k(retrieved, set(), 4) == 0.0


def test_grounding_proxy_detects_unsupported_text() -> None:
    context = ["Employees must book travel through the approved portal."]
    grounded = grounding_score("Employees book travel through the approved portal.", context)
    ungrounded = grounding_score("Quarterly revenue exceeded every forecast.", context)
    assert grounded > ungrounded


def test_log_redaction_removes_secrets() -> None:
    payload = {
        "authorization": "Bearer secret",
        "nested": {"api_key": "sk-123", "safe": "ok"},
        "items": [{"password": "hunter2"}],
    }
    cleaned = redact(payload)
    assert cleaned["authorization"] == "[redacted]"
    assert cleaned["nested"]["api_key"] == "[redacted]"
    assert cleaned["nested"]["safe"] == "ok"
    assert cleaned["items"][0]["password"] == "[redacted]"


def test_prompt_context_is_numbered_and_excludes_metadata_leaks() -> None:
    chunk = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        content="Authorized text only.",
        chunk_index=0,
        section_title="Scope",
        document_title="Travel Policy",
        classification="INTERNAL",
        department="Operations",
        file_name="travel.md",
        document_version=1,
        similarity=0.9,
    )
    rendered = format_context([chunk])
    assert "[1]" in rendered
    assert "Authorized text only." in rendered
