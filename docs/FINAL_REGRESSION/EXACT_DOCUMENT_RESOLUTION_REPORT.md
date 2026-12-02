# Exact Document Resolution Report

## Finding

When a user explicitly named a document, retrieval could return `named_document_resolved=false` and then answer from other authorized documents. The answer was permission-safe but not source-faithful: the requested document was not the evidence base.

## Root causes

Two independent defects existed in `backend/app/services/retrieval.py`.

### 1. Title extraction was quote-only

`_named_document_terms()` extracted only strings inside single/double quotes, `doc 001`-style references, and (now) UUIDs. A normal question such as:

> According to Northstar Financial Group — Retail Banking Policy 01, explain its scope.

contained no extracted term, so the resolver was never asked to resolve the document.

### 2. Resolution used raw substring `ILIKE`

`_resolve_named_documents()` matched `%term%` against `documents.title` and `documents.external_ref`. That is not exact matching and is sensitive to case/spacing/quotation/dash/punctuation differences. A dash variant or an unquoted full title could fail to resolve.

### 3. Empty named results fell through to vector search

When a named document resolved but the user was unauthorized, or when it was inactive, `forced_chunks` was empty. The code then entered the ordinary vector-search branch. That branch could return other authorized documents, silently replacing the requested source.

## Correction

The resolver now:

- Extracts quoted titles, document references, and UUIDs.
- Normalizes titles/references for comparison: case-folding, unicode dash/hyphen normalization, punctuation removal, and whitespace collapsing.
- Loads only documents in the authenticated tenant (RLS remains active) and builds exact aliases from the full title, the organization-prefix suffix after a dash, and `external_ref`.
- Resolves only normalized exact aliases. A quoted term is allowed to match a longer alias only as a whole normalized substring of at least 15 characters; there is no fuzzy/similarity score used as proof.
- Recognizes an unquoted known tenant title occurring verbatim in the question, with the longest alias winning so `Policy 01` cannot match `Policy 11`.
- Marks duplicate exact matches as ambiguous rather than choosing one.
- Returns `named_document_requested=true` even when no exact match exists.

The search path is now fail-closed whenever a document was explicitly requested:

```python
if named_requested:
    # no vector fallback
    permissions = forced_chunks[:top_k]
```

Therefore:

- Unauthorized named document → resolved, denied, zero chunks, zero citations, denial response.
- Inactive/archived named document → resolved, unavailable, zero chunks, zero citations, abstention.
- Ambiguous title → clarification response, zero chunks.
- Nonexistent quoted title → document-unresolved clarification, zero chunks.
- Authorized named document → only that document's current-version chunks; vector candidates from other documents are never mixed in.

Chat responses and retrieval metadata now expose:

- `named_document_requested`
- `named_document_resolved`
- `named_document_available`
- `named_document_authorized`
- `named_document_ambiguous`
- `named_document_id`
- `named_document_title`

The retrieval panel displays requested title, resolved ID, resolution, authorization, selected chunk count, and citation count. The status values are `answered`, `denied`, `abstained`, `clarification`, or `document_unresolved`.

## Verified evidence

### Test C — exact authorized document

Question: `According to "Northstar Financial Group — Retail Banking Policy 01", explain its purpose, scope, and main responsibilities.`

| Field | Result |
|---|---|
| Requested title | `Northstar Financial Group — Retail Banking Policy 01` |
| Resolved document ID | `9d195014-3ceb-41ce-917a-e953b9cf0cef` |
| Resolution | `resolved` |
| Authorized | `true` |
| Selected/cited chunk IDs | `fa5f69d1-b937-418f-adb1-8c834b7ebae8`, `b448bdb0-bfbb-42e9-963a-81da03084879`, `2f4a8f59-c105-498c-ad0b-86353072d387` |
| Cited document IDs | only `9d195014-3ceb-41ce-917a-e953b9cf0cef` |
| Citation count | 3 |
| Status | `answered` |

The browser rendered the requested title, resolved ID, `resolved`, `authorized=yes`, three context-selected chunks, and three citations. Screenshots `22-exact-document-resolution.png`, `23-exact-document-retrieval-context.png`, and `24-correct-document-citations.png` show these states.

### Test D — similar titles

Requested `Northstar Financial Group — Commercial Lending Standard Operating Procedure 02`.

- Resolved ID: `6a3d1c0a-3556-4b95-9782-b7c2fcf53266`.
- Only that document was cited.
- The nearest distractor, `... Procedure 12` (`5b6d4a20-2f9e-4d6c-b5fc-e0a9cc7883ac`), was **not** cited.

### Test E — unauthorized named document

Employee `user001@northstar-finance.example.test` requested `... Procedure 12`.

- Resolved ID: `5b6d4a20-2f9e-4d6c-b5fc-e0a9cc7883ac`.
- `authorized=false`, `denied_count=1`.
- Citations: **0**.
- Response: authorization denial; no restricted body text.
- Audit: `DOCUMENT_ACCESS_DENIED`, `DENY`, reason `missing_classification_permission:documents.read.restricted`, resource title present only because this is same-tenant and the requested title was already known to the user.

### Test F — nonexistent document

Requested `Global Moon Base Protocol 2099`.

- `named_document_resolved=false`.
- `chunk_count=0`.
- Citations: **0**.
- Status: `document_unresolved`.
- Response asked for the exact document title; no other policy was substituted.

## Citation validation

For authorized named documents the implementation guarantees structural traceability:

- Every citation document ID equals the resolved document ID.
- Every citation chunk ID belongs to that document's current version.
- Context contains only those selected chunks.
- Citation count equals the selected context chunk count for the named document.

Semantic entailment of each generated sentence is not independently adjudicated by a second model; the structural evidence and the grounded answer are shown in the screenshots and JSON.

## Limitations

- The production synthetic dataset contains no duplicate titles, so the ambiguity path is implemented but not exercised by an end-to-end duplicate-title fixture.
- UUID-in-question resolution is implemented; the browser tests use titles, not UUIDs.
- Name resolution intentionally requires an exact normalized alias. Highly abbreviated titles that are not an alias will correctly ask for clarification rather than guess.
