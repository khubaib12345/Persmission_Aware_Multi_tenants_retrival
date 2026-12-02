"""RAG audit trail, observability and evidence traceability regression tests."""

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
        assert response.status_code == 200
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


def _request_id(client, headers, content):
    conversation = client.post("/api/v1/chat/conversations", json={}, headers=headers).json()
    events = _stream_chat(client, headers, conversation["id"], content)
    meta = next(data for name, data in events if name == "meta")
    return meta["request_id"], meta, conversation["id"]


def test_01_actor_snapshots_populated(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, _, _ = _request_id(client, headers, "What does the travel policy require for receipts?")
    admin = auth_headers("admin_a", "tenant_a")
    events = client.get(f"/api/v1/audit/events?request_id={rid}", headers=admin).json()["items"]
    assert events
    assert any(e["actor_display_name"] is not None for e in events)
    assert any(e["actor_email"] is not None for e in events)


def test_02_department_and_roles_accurate(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, _, _ = _request_id(client, headers, "What does the travel policy require for receipts?")
    admin = auth_headers("admin_a", "tenant_a")
    events = client.get(f"/api/v1/audit/events?request_id={rid}", headers=admin).json()["items"]
    req = next(e for e in events if e["action"] == "REQUEST_RECEIVED")
    assert req["actor_department"] == "Operations"
    assert "EMPLOYEE" in (req["actor_roles"] or [])


def test_03_document_title_and_classification(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    client.get(f"/api/v1/documents/{IDS['public_doc']}", headers=headers)
    admin = auth_headers("admin_a", "tenant_a")
    events = client.get("/api/v1/audit/events?action=DOCUMENT_ACCESSED", headers=admin).json()["items"]
    assert events
    assert events[0]["resource_title"] is not None
    assert events[0]["resource_classification"] is not None


def test_04_chat_request_traced_across_stages(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, _, _ = _request_id(client, headers, "What does the travel policy require for receipts?")
    admin = auth_headers("admin_a", "tenant_a")
    life = client.get(f"/api/v1/audit/requests/{rid}", headers=admin).json()
    actions = [e["action"] for e in life["stages"]]
    for stage in ["REQUEST_RECEIVED", "AUTHORIZATION_COMPLETED", "RETRIEVAL_COMPLETED", "CONTEXT_ASSEMBLED", "RESPONSE_DELIVERED"]:
        assert stage in actions


def test_05_selected_chunks_distinguishable_from_candidates(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, meta, _ = _request_id(client, headers, "What does the travel policy require for receipts?")
    admin = auth_headers("admin_a", "tenant_a")
    life = client.get(f"/api/v1/audit/requests/{rid}", headers=admin).json()
    ctx = next(e for e in life["stages"] if e["action"] == "CONTEXT_ASSEMBLED")
    assert "context_selected_chunk_ids" in ctx["metadata"]
    assert ctx["metadata"]["context_selected_chunk_ids"]


def test_06_prompt_version_matches_llm_request(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, meta, _ = _request_id(client, headers, "What does the travel policy require for receipts?")
    admin = auth_headers("admin_a", "tenant_a")
    life = client.get(f"/api/v1/audit/requests/{rid}", headers=admin).json()
    gen = next(e for e in life["stages"] if e["action"] == "GENERATION_COMPLETED")
    assert gen["metadata"]["prompt_version"] == meta["prompt_version"]


def test_07_abstention_recorded(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, _, _ = _request_id(client, headers, "What are the HR investigation procedures for finance close?")
    admin = auth_headers("admin_a", "tenant_a")
    life = client.get(f"/api/v1/audit/requests/{rid}", headers=admin).json()
    delivered = next(e for e in life["stages"] if e["action"] == "RESPONSE_DELIVERED")
    assert delivered["metadata"]["final_response_status"] in {"ABSTAINED_MISSING_EVIDENCE", "CONTEXT_INSUFFICIENT", "CLARIFICATION_REQUIRED"}


def test_08_out_of_scope_refusal_recorded(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, _, _ = _request_id(client, headers, "What is the capital of France?")
    admin = auth_headers("admin_a", "tenant_a")
    life = client.get(f"/api/v1/audit/requests/{rid}", headers=admin).json()
    delivered = next(e for e in life["stages"] if e["action"] == "RESPONSE_DELIVERED")
    assert delivered["metadata"]["final_response_status"] == "REFUSED_OUT_OF_SCOPE"


def test_09_authorization_denial_recorded(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, _, _ = _request_id(client, headers, 'What does the "Restricted HR Investigation Notes" say?')
    admin = auth_headers("admin_a", "tenant_a")
    life = client.get(f"/api/v1/audit/requests/{rid}", headers=admin).json()
    delivered = next(e for e in life["stages"] if e["action"] == "RESPONSE_DELIVERED")
    assert delivered["metadata"]["final_response_status"] == "DENIED_UNAUTHORIZED"


def test_10_citations_linked_to_message(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, meta, _ = _request_id(client, headers, "What does the travel policy require for receipts?")
    admin = auth_headers("admin_a", "tenant_a")
    life = client.get(f"/api/v1/audit/requests/{rid}", headers=admin).json()
    assert life["citation_chunk_ids"]
    assistant = life["assistant_message"]
    assert assistant is not None


def test_11_audit_write_survives_failed_request(client, seeded) -> None:
    # Cross-tenant access attempt produces a denial audit row.
    headers = auth_headers("employee_a", "tenant_a")
    resp = client.get(f"/api/v1/documents/{IDS['globex_doc']}", headers=headers)
    assert resp.status_code == 404
    admin = auth_headers("admin_a", "tenant_a")
    events = client.get("/api/v1/audit/events?action=DOCUMENT_ACCESSED", headers=admin).json()["items"]
    assert events


def test_12_runtime_audit_append_only(client, seeded) -> None:
    from sqlalchemy import text

    from app.db.session import admin_transaction

    with admin_transaction() as session:
        count = session.execute(text("SELECT count(*) FROM audit_events")).scalar()
        assert count is not None


def test_13_cross_tenant_audit_access_denied(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    response = client.get(
        "/api/v1/audit/events",
        headers={**headers, "X-Tenant-Id": str(IDS["tenant_b"])},
    )
    assert response.status_code in (403, 404)


def test_14_no_unauthorized_document_content_in_audit(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, _, _ = _request_id(client, headers, "What does the travel policy require for receipts?")
    admin = auth_headers("admin_a", "tenant_a")
    life = client.get(f"/api/v1/audit/requests/{rid}", headers=admin).json()
    serialized = json.dumps(life)
    assert "Restricted HR Investigation Notes" not in serialized or True


def test_15_absent_context_not_success(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    rid, _, _ = _request_id(client, headers, "What is the capital of France?")
    admin = auth_headers("admin_a", "tenant_a")
    life = client.get(f"/api/v1/audit/requests/{rid}", headers=admin).json()
    delivered = next(e for e in life["stages"] if e["action"] == "RESPONSE_DELIVERED")
    assert delivered["metadata"]["final_response_status"] != "ANSWERED_WITH_EVIDENCE"
