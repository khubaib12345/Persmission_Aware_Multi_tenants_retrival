# SecureRAG Enterprise — Prompt Version History

## 1. Versioning model

Table: `prompt_versions` (unique on `(name, version)`).

Fields: `id, name, version, template, variables, model_config_json, is_active, status,
author, content_hash, notes, created_at, activated_at, activated_by`.

- **Immutable:** a version row is never overwritten; `create_prompt_version` raises if
  `(name, version)` already exists.
- **Status:** `ACTIVE`, `CANDIDATE`, or `ARCHIVED`.
- **content_hash:** SHA-256 of the template, used for comparison and integrity.
- **Activation:** activating a version deactivates siblings of the same name and marks them
  `ARCHIVED`; the target becomes `ACTIVE` with `activated_at`/`activated_by` recorded.
- **Rollback:** activating an older version (same operation).

## 2. Current versions

| Name | Version | Status | Active | Notes |
|---|---|---|---|---|
| rag_system | v1 | ARCHIVED | no | Original baseline system prompt (preserved as immutable historical record). |
| rag_system | v2 | ARCHIVED | no | Defective organizational prompt preserved as historical evidence: it lacked the `{context}` placeholder. |
| rag_system | v3 | ACTIVE | yes | Corrected organizational knowledge prompt with authorized context substitution. |
| rag_answer | v1 | ACTIVE | yes | User question template (`{question}`). |

## 3. Operations

- **View:** `GET /api/v1/prompts/versions?name=rag_system`
- **Get one:** `GET /api/v1/prompts/versions/{id}`
- **Active:** `GET /api/v1/prompts/active?name=rag_system`
- **Create:** `POST /api/v1/prompts/versions` (admin only, `tenant.manage`)
- **Activate:** `POST /api/v1/prompts/versions/{id}/activate`
- **Rollback:** `POST /api/v1/prompts/versions/{id}/rollback`
- **Compare:** `GET /api/v1/prompts/versions/compare?left=...&right=...`

All management endpoints require the `tenant.manage` permission (administrators only).

## 4. Traceability

Every assistant message stores `prompt_version` (e.g. `v3/v1`). The SSE `meta` event returns
the same string. Retrieved chunk references are stored in `message_citations`. This allows
reconstructing which prompt version generated any answer.

Measured prompt-version linkage (real chat request `req_c424c6f462b94d59895ecd62ed84d88c`):

- `prompt_version` on assistant message, SSE `meta`, and audit event: `v3/v1`.
- Retrieval event id: `6ad525d4-934b-4ca8-b66a-39adb75cbd34`.
- Chunk IDs cited: `d81b4a32-7a97-4e06-a8bc-805d310360e5`,
  `d0365a2b-b584-40df-b393-68dc82cf2ff8`, `9ab2d3a7-f6f9-4482-85e6-b06bba1731a7`.
- Context-selected count: 3; cited count: 3; relevant count: 3; status: `answered`.

Prompt version hashes (SHA-256):

- v1: `efadc20f...`
- v2 (defective): `d0f3e662...`
- v3 (active): `8803aafab...`

## 5. Langfuse

Langfuse is **not operational** (disabled, no keys). Versioning works without it via the
database. The integration is preserved and configurable for future use.

## 6. Rollback procedure

1. List versions: `GET /prompts/versions?name=rag_system`.
2. Identify the target version id.
3. `POST /prompts/versions/{id}/rollback`.
4. The previous active version becomes `ARCHIVED`; the target becomes `ACTIVE`.
5. New chat turns use the rolled-back prompt immediately (loaded per turn).
