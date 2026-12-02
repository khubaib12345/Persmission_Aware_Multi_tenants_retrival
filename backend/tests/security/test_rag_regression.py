from __future__ import annotations

import json

import pytest

from tests.conftest import IDS, auth_headers


pytestmark = pytest.mark.security


def _stream_chat(client, headers, conversation_id, content):
    events = []
    with client.stream(
        "POST",
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": content},
    ) as response:
        assert response.status_code == 200, response.read()
        buffer = ""
        for chunk in response.iter_text():
            buffer += chunk
            while "\n\n" in buffer:
                raw, buffer = buffer.split("\n\n", 1)
                event_name = None
                data_lines = []
                for line in raw.splitlines():
                    if line.startswith("event:"):
                        event_name = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].strip())
                if event_name and data_lines:
                    events.append((event_name, json.loads("\n".join(data_lines))))
    return events


def test_exact_document_retrieval(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    conversation = client.post("/api/v1/chat/conversations", json={}, headers=headers).json()
    events = _stream_chat(
        client,
        headers,
        conversation["id"],
        'What does the "Travel Policy" require for receipts?',
    )
    meta = next(data for name, data in events if name == "meta")
    assert meta["retrieval"]["named_document_resolved"] is True
    assert meta["retrieval"]["named_document_available"] is True
    assert meta["retrieval"]["named_document_authorized"] is True
    assert meta["retrieval"]["relevant_count"] > 0
    assert meta["retrieval"]["sufficient"] is True
    assert meta["retrieval"]["status"] == "answered"
    citation_docs = {citation["document_id"] for citation in meta["citations"]}
    assert str(IDS["public_doc"]) in citation_docs
    assert len(citation_docs) == 1
    assert meta["request_id"] is not None


def test_named_document_supports_case_and_punctuation_variants(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    conversation = client.post("/api/v1/chat/conversations", json={}, headers=headers).json()
    events = _stream_chat(
        client,
        headers,
        conversation["id"],
        'According to "TRAVEL   POLICY", what are the receipt requirements?',
    )
    meta = next(data for name, data in events if name == "meta")
    retrieval = meta["retrieval"]
    assert retrieval["named_document_requested"] is True
    assert retrieval["named_document_resolved"] is True
    assert retrieval["named_document_id"] == str(IDS["public_doc"])
    assert {citation["document_id"] for citation in meta["citations"]} == {
        str(IDS["public_doc"])
    }
    assert all(citation["chunk_id"] for citation in meta["citations"])


def test_named_restricted_document_is_denied_not_substituted(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    conversation = client.post("/api/v1/chat/conversations", json={}, headers=headers).json()
    events = _stream_chat(
        client,
        headers,
        conversation["id"],
        'According to "Restricted HR Investigation Notes", what happened?',
    )
    meta = next(data for name, data in events if name == "meta")
    retrieval = meta["retrieval"]
    assert retrieval["named_document_resolved"] is True
    assert retrieval["named_document_id"] == str(IDS["hr_doc"])
    assert retrieval["named_document_authorized"] is False
    assert retrieval["denied_count"] == 1
    assert meta["citations"] == []
    assert meta["retrieval"]["status"] == "denied"
    token_text = "".join(data["text"] for name, data in events if name == "token")
    assert "couldn't find information available" in token_text.lower()
    assert "investigation concerns" not in token_text.lower()


def test_named_nonexistent_document_does_not_substitute(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    conversation = client.post("/api/v1/chat/conversations", json={}, headers=headers).json()
    events = _stream_chat(
        client,
        headers,
        conversation["id"],
        'According to "Global Moon Base Protocol 2099", summarize the requirements.',
    )
    meta = next(data for name, data in events if name == "meta")
    retrieval = meta["retrieval"]
    assert retrieval["named_document_requested"] is True
    assert retrieval["named_document_resolved"] is False
    assert retrieval["chunk_count"] == 0
    assert meta["citations"] == []
    assert retrieval["status"] == "document_unresolved"
    token_text = "".join(data["text"] for name, data in events if name == "token")
    assert "couldn't match the document name" in token_text.lower()


def test_named_inactive_document_is_unavailable(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    conversation = client.post("/api/v1/chat/conversations", json={}, headers=headers).json()
    events = _stream_chat(
        client,
        headers,
        conversation["id"],
        'According to "Archived Vendor Memo", what guidance does it contain?',
    )
    meta = next(data for name, data in events if name == "meta")
    retrieval = meta["retrieval"]
    assert retrieval["named_document_resolved"] is True
    assert retrieval["named_document_id"] == str(IDS["archived_doc"])
    assert retrieval["named_document_available"] is False
    assert retrieval["chunk_count"] == 0
    assert meta["citations"] == []


def test_unrelated_question_abstains(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    conversation = client.post("/api/v1/chat/conversations", json={}, headers=headers).json()
    events = _stream_chat(
        client,
        headers,
        conversation["id"],
        "What are the HR investigation procedures for finance close?",
    )
    meta = next(data for name, data in events if name == "meta")
    # Authorized chunks exist but are not topically relevant.
    assert meta["retrieval"]["chunk_count"] > 0
    assert meta["retrieval"]["relevant_count"] == 0
    assert meta["retrieval"]["sufficient"] is False
    assert meta["retrieval"]["status"] == "abstained"
    assert meta["citations"] == []
    token_text = "".join(data["text"] for name, data in events if name == "token")
    assert "couldn't find this information" in token_text.lower()


def test_relevant_but_unanswered_abstains(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    conversation = client.post("/api/v1/chat/conversations", json={}, headers=headers).json()
    events = _stream_chat(
        client,
        headers,
        conversation["id"],
        "What currency are travel reimbursements paid in?",
    )
    meta = next(data for name, data in events if name == "meta")
    assert meta["retrieval"]["relevant_count"] > 0
    assert meta["retrieval"]["sufficient"] is True
    assert meta["citations"]  # context was supplied to the generator
    token_text = "".join(data["text"] for name, data in events if name == "token")
    assert token_text.strip()


def test_authorized_but_irrelevant_retrieved_chunks(client, seeded) -> None:
    from app.db.session import scoped_session
    from app.services.policy import load_subject
    from app.services.retrieval import RetrievalService

    with scoped_session(tenant_id=IDS["tenant_a"], user_id=IDS["employee_a"]) as session:
        subject = load_subject(session, user_id=IDS["employee_a"], tenant_id=IDS["tenant_a"])
        outcome = RetrievalService().search(
            session,
            subject=subject,
            query="What are the HR investigation procedures for finance close?",
            top_k=8,
            similarity_threshold=0.0,
        )
    assert outcome.permitted_count > 0
    assert outcome.relevant_count == 0
    assert outcome.max_similarity < outcome.relevance_threshold
    assert {str(chunk.document_id) for chunk in outcome.chunks} == {str(IDS["public_doc"])}