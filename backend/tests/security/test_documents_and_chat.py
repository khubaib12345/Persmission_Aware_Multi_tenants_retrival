"""Document upload, ingestion and secure chat/citation behaviour."""

from __future__ import annotations

import io
import json
import uuid

import pytest

from tests.conftest import IDS, auth_headers

pytestmark = pytest.mark.security


def _upload(client, headers, *, filename="onboarding.txt", body=b"Onboarding security training."):
    return client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": (filename, io.BytesIO(body), "text/plain")},
        data={
            "title": "Onboarding Guide",
            "department": "Operations",
            "classification": "INTERNAL",
            "document_type": "GUIDE",
        },
    )


def test_upload_ingests_and_indexes(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    response = _upload(
        client,
        headers,
        body=b"Onboarding Guide. New starters must complete security training in week one.",
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["index_status"] == "INDEXED"
    assert payload["chunk_count"] >= 1
    assert payload["access_policy"]["policy_version"].startswith("policy-doc-")
    jobs = client.get("/api/v1/ingestion/jobs", headers=headers)
    assert jobs.status_code == 200
    assert any(item["document_id"] == payload["id"] for item in jobs.json()["items"])


def test_duplicate_upload_is_rejected(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    body = b"Duplicate protection body. Unique content per test run."
    first = _upload(client, headers, filename="dupe.txt", body=body)
    assert first.status_code == 201
    second = _upload(client, headers, filename="dupe.txt", body=body)
    assert second.status_code == 409


def test_unsupported_file_type_is_rejected(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    response = _upload(
        client, headers, filename="malware.exe", body=b"MZ\x90\x00binary"
    )
    assert response.status_code == 415


def test_path_traversal_filename_is_sanitized(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    response = _upload(
        client,
        headers,
        filename="../../etc/passwd.txt",
        body=b"Path traversal attempt body for sanitisation testing.",
    )
    assert response.status_code == 201
    assert "/" not in response.json()["file_name"]
    assert ".." not in response.json()["file_name"]


def test_cross_tenant_download_is_not_found(client, seeded) -> None:
    response = client.get(
        f"/api/v1/documents/{IDS['public_doc']}/content",
        headers=auth_headers("employee_b", "tenant_b"),
    )
    assert response.status_code == 404


def test_cross_tenant_document_denial_is_audited_without_foreign_metadata(client, seeded) -> None:
    """A foreign document ID must yield a tenant-scoped, redacted DENY event."""
    from sqlalchemy import select

    from app.db.session import admin_transaction
    from app.models.collaboration import AuditEvent

    response = client.get(
        f"/api/v1/documents/{IDS['public_doc']}",
        headers=auth_headers("employee_b", "tenant_b"),
    )
    assert response.status_code == 404
    assert str(IDS["public_doc"]) not in response.text

    with admin_transaction() as session:
        event = session.execute(
            select(AuditEvent)
            .where(
                AuditEvent.tenant_id == IDS["tenant_b"],
                AuditEvent.reason == "cross_tenant",
            )
            .order_by(AuditEvent.created_at.desc())
            .limit(1)
        ).scalar_one()
        assert event.decision == "DENY"
        assert event.action == "DOCUMENT_ACCESS_DENIED"
        assert event.actor_user_id == IDS["employee_b"]
        assert event.resource_id is not None
        assert event.resource_id.startswith("redacted:")
        assert str(IDS["public_doc"]) not in event.resource_id
        assert event.resource_title is None
        assert event.resource_classification is None
        assert event.metadata_json["cross_tenant"] is True
        assert event.metadata_json["resource_reference"] == "redacted:foreign-document"
        assert event.request_id
        assert event.correlation_id
        assert event.actor_email == "employee.b@globex.test"
        assert "EMPLOYEE" in (event.actor_roles or [])


def _stream_chat(client, headers, conversation_id, content):
    events: list[tuple[str, dict]] = []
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


def test_chat_streams_grounded_answer_with_authorized_citations(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    created = client.post("/api/v1/chat/conversations", json={}, headers=headers)
    assert created.status_code == 201
    conversation_id = created.json()["id"]

    events = _stream_chat(client, headers, conversation_id, "What does the travel policy require for receipts?")
    names = [name for name, _ in events]
    assert "meta" in names
    assert "done" in names
    assert "token" in names

    meta = next(data for name, data in events if name == "meta")
    assert meta["is_llm"] is False  # deterministic development provider, labelled
    assert meta["retrieval"]["denied_count"] >= 0
    citation_docs = {citation["document_id"] for citation in meta["citations"]}
    assert str(IDS["public_doc"]) in citation_docs
    assert str(IDS["hr_doc"]) not in citation_docs

    messages = client.get(
        f"/api/v1/chat/conversations/{conversation_id}/messages", headers=headers
    )
    assert messages.status_code == 200
    assistant = [m for m in messages.json() if m["role"] == "ASSISTANT"]
    assert assistant and assistant[-1]["status"] == "COMPLETED"

    citations = client.get(
        f"/api/v1/chat/messages/{assistant[-1]['id']}/citations", headers=headers
    )
    assert citations.status_code == 200
    assert citations.json()
    assert all(item["accessible"] for item in citations.json())


def test_chat_never_mixes_tenants(client, seeded) -> None:
    acme = client.post(
        "/api/v1/chat/conversations", json={}, headers=auth_headers("employee_a", "tenant_a")
    ).json()
    globex_conversation = client.post(
        "/api/v1/chat/conversations", json={}, headers=auth_headers("employee_b", "tenant_b")
    ).json()
    events = _stream_chat(
        client,
        auth_headers("employee_a", "tenant_a"),
        acme["id"],
        "Show me the Globex onboarding handbook",
    )
    meta = next(data for name, data in events if name == "meta")
    assert all(citation["document_id"] != str(IDS["globex_doc"]) for citation in meta["citations"])

    forbidden = client.get(
        f"/api/v1/chat/conversations/{globex_conversation['id']}",
        headers=auth_headers("employee_a", "tenant_a"),
    )
    assert forbidden.status_code == 404


def test_citation_access_is_rechecked_after_revocation(client, seeded) -> None:
    """A citation link must not survive a permission change."""
    from sqlalchemy import select

    from app.db.session import admin_transaction
    from app.models.documents import DocumentAccessPolicy

    headers = auth_headers("employee_a", "tenant_a")
    conversation = client.post("/api/v1/chat/conversations", json={}, headers=headers).json()
    events = _stream_chat(client, headers, conversation["id"], "Tell me about the travel policy")
    meta = next(data for name, data in events if name == "meta")
    assert any(citation["document_id"] == str(IDS["public_doc"]) for citation in meta["citations"])
    assistant_id = meta["assistant_message_id"]

    with admin_transaction() as session:
        policy = session.execute(
            select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == IDS["public_doc"])
        ).scalar_one()
        previous = list(policy.allowed_roles)
        policy.allowed_roles = ["TENANT_ADMIN"]
        session.flush()
    try:
        citations = client.get(
            f"/api/v1/chat/messages/{assistant_id}/citations", headers=headers
        )
        assert citations.status_code == 200
        public_citation = next(
            item for item in citations.json() if item["document_id"] == str(IDS["public_doc"])
        )
        assert public_citation["accessible"] is False
        denied = client.get(
            f"/api/v1/documents/{IDS['public_doc']}/content", headers=headers
        )
        assert denied.status_code == 404
    finally:
        with admin_transaction() as session:
            policy = session.execute(
                select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == IDS["public_doc"])
            ).scalar_one()
            policy.allowed_roles = previous
            session.flush()
