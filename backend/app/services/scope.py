"""Lightweight, application-enforced question scope assessment.

This module classifies a user question before any retrieval or answer generation.
It never generates a user-facing factual answer; it only returns a label and a
deterministic, pre-approved response string when applicable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class ScopeKind(str, Enum):
    IN_SCOPE = "in_scope"
    OUT_OF_SCOPE = "out_of_scope"
    AMBIGUOUS = "ambiguous"
    MIXED = "mixed"


@dataclass(frozen=True)
class ScopeResult:
    kind: ScopeKind
    reason: str


# Organizational / document-related keywords (lower-case).
_ORG_KEYWORDS = {
    "policy", "policies", "document", "documents", "procedure", "procedures", "sop",
    "standard", "standards", "leave", "hr", "human resources", "finance", "financial",
    "lending", "commercial", "payments", "payment", "security", "advisory", "report",
    "memo", "assessment", "continuity", "vendor", "risk", "wealth", "operations",
    "employee", "employees", "approval", "approvals", "scope", "purpose", "section",
    "northstar", "tenant", "organization", "organisational", "organizational",
    "internal", "knowledge", "guideline", "guidelines", "compliance", "audit",
    "contract", "contracts", "access", "department", "manager", "managers",
}

# Phrases that strongly indicate an out-of-scope (general knowledge) question.
_OUT_OF_SCOPE_PHRASES = [
    "capital of", "who won", "weather", "recipe", "bake", "movie", "film",
    "joke", "translate", "python tutorial", "smartphone", "fifa", "world cup",
    "poem", "song", "lyrics", "president of", "prime minister", "population of",
    "currency of", "language of", "time zone", "stock price", "bitcoin",
    "football", "soccer", "basketball", "olympics",
]

# Ambiguous, underspecified questions.
_AMBIGUOUS_PATTERNS = [
    r"^what is our policy\??$",
    r"^tell me about the document\??$",
    r"^what are the rules\??$",
    r"^explain the procedure\??$",
    r"^what is the standard\??$",
    r"^what is the policy\??$",
    r"^what is our policy\??$",
]


def assess_scope(question: str) -> ScopeResult:
    q = (question or "").strip().lower()
    if not q:
        return ScopeResult(ScopeKind.AMBIGUOUS, "empty")

    # Ambiguous: short, underspecified.
    for pat in _AMBIGUOUS_PATTERNS:
        if re.match(pat, q):
            return ScopeResult(ScopeKind.AMBIGUOUS, "underspecified")

    has_org = any(kw in q for kw in _ORG_KEYWORDS)
    has_ooo = any(phr in q for phr in _OUT_OF_SCOPE_PHRASES)

    if has_ooo and has_org:
        return ScopeResult(ScopeKind.MIXED, "mixed_organizational_and_general")
    if has_ooo and not has_org:
        return ScopeResult(ScopeKind.OUT_OF_SCOPE, "general_knowledge")
    if not has_org and len(q.split()) <= 6:
        # Very short question with no organizational signal -> ambiguous.
        return ScopeResult(ScopeKind.AMBIGUOUS, "no_organizational_signal")
    return ScopeResult(ScopeKind.IN_SCOPE, "organizational")


def organizational_part(question: str) -> str:
    """Return the organizational portion of a mixed question.

    Strips the out-of-scope clause so it is not sent to the LLM or retrieval.
    """
    q = (question or "").strip()
    lower = q.lower()
    positions = [lower.find(phr) for phr in _OUT_OF_SCOPE_PHRASES if phr in lower]
    if not positions:
        return q
    pos = min(positions)
    part = q[:pos].rstrip(" ,.;:!?\t\n")
    # Remove trailing conjunctions / filler.
    part = re.sub(r"\s+(and|also|plus|tell me|give me|show me|or)\s*$", "", part, flags=re.IGNORECASE)
    part = part.rstrip(" ,.;:!?\t\n")
    return part.strip() or q


REFUSAL_OUT_OF_SCOPE = (
    "I'm designed to assist with questions about your organization's documents, "
    "policies, procedures, and internal knowledge. I can't provide general-purpose "
    "answers outside that scope. Please ask a question related to your organization's "
    "information."
)

CLARIFICATION_AMBIGUOUS = (
    "Which organizational policy would you like to know about, such as HR, finance, "
    "leave, or information security?"
)

ABSTENTION_MISSING = (
    "I couldn't find this information in the documents available to your account. "
    "Please contact the relevant department or ask an authorized administrator to "
    "provide the required documentation."
)

DENIAL_UNAUTHORIZED = (
    "I couldn't find information available to your account that answers this question. "
    "Please contact your organization administrator if you believe additional access "
    "is required."
)

DOCUMENT_NOT_RESOLVED = (
    "I couldn't match the document name in your question to a document available to "
    "your account. Please provide the exact document title, and I'll answer only from "
    "that document."
)

DOCUMENT_AMBIGUOUS = (
    "More than one document matches that title. Please provide the exact document "
    "title so I can answer from the correct source."
)
