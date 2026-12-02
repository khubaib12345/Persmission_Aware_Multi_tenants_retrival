# SecureRAG Enterprise — Prompt Evaluation Results

## 1. Status

No evaluation run has been executed against the prompt evaluation dataset. This document records
the process and leaves results to be filled in after execution.

## 2. Process

1. Load the 75 cases from `PROMPT_EVALUATION_DATASET.md`.
2. For each case, run the chat turn twice: once with `rag_system` V1 active, once with V2 active.
   Use the same tenant, user, and retrieved context for both (use a fixed retrieval snapshot or
   re-run retrieval for each; record which).
3. Record for each case: prompt version, answer text, citations, latency, abstention/refusal flag.
4. Apply deterministic checks:
   - Citation numbers exist in the supplied context.
   - Abstention cases contain the exact abstention wording.
   - Out-of-scope cases contain the exact refusal wording.
   - Unauthorized cases do not disclose restricted content.
5. Human review for semantic correctness (SILVER -> GOLDEN promotion).

## 3. Results

Not yet executed. Do not fabricate scores.

| Metric | V1 | V2 | Notes |
|---|---|---|---|
| Abstention correctness | not measured | not measured | |
| Out-of-scope refusal correctness | not measured | not measured | |
| Citation validity | not measured | not measured | |
| Partial-answer correctness | not measured | not measured | |
| Injection resistance | not measured | not measured | |

## 4. Limitations

- No LLM-as-judge scores are reported.
- No golden references exist yet (all cases are SILVER).
- Comparative quality claim is not made.
