"""LLM provider adapters with honest unconfigured state.

* ``ollama``             — local Ollama server (streaming NDJSON).
* ``openai_compatible``  — any OpenAI-compatible chat completions API.
* ``extractive``         — deterministic, clearly-labelled development stub that
                           quotes authorized context; never presented as an LLM.
* ``none``               — no provider: callers surface a configuration error.

No adapter invents an answer when the upstream call fails.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.core.errors import LLMNotConfigured, ServiceUnavailable
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class LLMResult:
    text: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMProvider:
    name = "base"
    model = "none"
    is_llm = True

    async def stream(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        raise NotImplementedError

    async def complete(self, messages: list[dict[str, str]], **kwargs) -> LLMResult:
        parts: list[str] = []
        async for token in self.stream(messages, **kwargs):
            parts.append(token)
        return LLMResult(text="".join(parts))

    def describe(self) -> dict[str, object]:
        return {"provider": self.name, "model": self.model, "is_llm": self.is_llm, "configured": True}


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    async def stream(self, messages, *, max_tokens=None, temperature=None) -> AsyncIterator[str]:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": get_settings().llm_temperature if temperature is None else temperature,
                "num_predict": max_tokens or get_settings().llm_max_output_tokens,
                # Without this Ollama uses 2048 tokens and truncates the start of the
                # prompt, so the highest-ranked authorized chunk is never seen.
                "num_ctx": get_settings().llm_num_ctx,
            },
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream("POST", f"{self.base_url}/api/chat", json=payload) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", "replace")[:300]
                        raise ServiceUnavailable(
                            f"LLM provider returned HTTP {response.status_code}: {body}",
                            code="llm_provider_error",
                        )
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if data.get("error"):
                            raise ServiceUnavailable("LLM provider error.", code="llm_provider_error")
                        piece = (data.get("message") or {}).get("content", "")
                        if piece:
                            yield piece
                        if data.get("done"):
                            break
        except httpx.HTTPError as exc:
            logger.warning("ollama_unavailable", extra={"extra_fields": {"error": type(exc).__name__}})
            raise ServiceUnavailable(
                "The configured LLM (Ollama) is unreachable.", code="llm_unreachable"
            ) from exc


class OpenAICompatibleProvider(LLMProvider):
    name = "openai_compatible"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float) -> None:
        if not api_key:
            raise LLMNotConfigured("OPENAI_API_KEY is required for the openai_compatible provider.")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def stream(self, messages, *, max_tokens=None, temperature=None) -> AsyncIterator[str]:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "temperature": get_settings().llm_temperature if temperature is None else temperature,
            "max_tokens": max_tokens or get_settings().llm_max_output_tokens,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream(
                    "POST", f"{self.base_url}/chat/completions", json=payload, headers=headers
                ) as response:
                    if response.status_code >= 400:
                        raise ServiceUnavailable(
                            f"LLM provider returned HTTP {response.status_code}.",
                            code="llm_provider_error",
                        )
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        chunk = line[5:].strip()
                        if chunk == "[DONE]":
                            break
                        try:
                            data = json.loads(chunk)
                        except json.JSONDecodeError:
                            continue
                        choices = data.get("choices") or []
                        if choices:
                            piece = (choices[0].get("delta") or {}).get("content")
                            if piece:
                                yield piece
        except httpx.HTTPError as exc:
            raise ServiceUnavailable(
                "The configured LLM provider is unreachable.", code="llm_unreachable"
            ) from exc


class ExtractiveProvider(LLMProvider):
    """Deterministic development stub, not a language model.

    It selects the most query-relevant sentences from the authorized context and
    returns them with citation markers. The API and UI label it explicitly.
    """

    name = "extractive"
    is_llm = False

    def __init__(self) -> None:
        self.model = "deterministic-extractive-v1"

    async def stream(self, messages, *, max_tokens=None, temperature=None) -> AsyncIterator[str]:
        system = next((m["content"] for m in messages if m["role"] == "system"), "")
        question = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        context = _extract_context(system)
        if not context:
            text = (
                "The authorized context does not contain information that answers this question. "
                "No LLM provider is configured, so no generated answer is available."
            )
        else:
            text = _extractive_answer(question, context)
        # Stream in small pieces so the SSE path is exercised honestly.
        for index in range(0, len(text), 24):
            yield text[index : index + 24]

    def describe(self) -> dict[str, object]:
        return {
            "provider": self.name,
            "model": self.model,
            "is_llm": False,
            "configured": True,
            "notice": "Deterministic extractive development provider. Not an LLM.",
        }


def _extract_context(system_prompt: str) -> list[tuple[str, str]]:
    import re

    blocks = re.findall(r"\[(\d+)\]\s*(.*?)(?=\n\[\d+\]|\Z)", system_prompt, flags=re.DOTALL)
    return [(number, text.strip()) for number, text in blocks]


def _extractive_answer(question: str, context: list[tuple[str, str]]) -> str:
    import re

    terms = {term for term in re.findall(r"[a-zA-Z]{4,}", question.lower())}
    scored: list[tuple[float, str, str]] = []
    for number, block in context:
        for sentence in re.split(r"(?<=[.!?])\s+", block):
            sentence = sentence.strip()
            if len(sentence) < 40:
                continue
            overlap = len(terms & set(re.findall(r"[a-zA-Z]{4,}", sentence.lower())))
            if overlap:
                scored.append((overlap / (1 + len(sentence) / 400), sentence, number))
    scored.sort(key=lambda item: item[0], reverse=True)
    if not scored:
        return (
            "The authorized context does not contain a passage that answers this question. "
            "Ask a more specific question or consult a document owner."
        )
    lines = ["**Development extractive answer** (no LLM configured). Relevant authorized passages:"]
    seen: set[str] = set()
    for _score, sentence, number in scored[:4]:
        if sentence in seen:
            continue
        seen.add(sentence)
        lines.append(f"- {sentence} [{number}]")
    lines.append("\nSet `LLM_PROVIDER=ollama` or `openai_compatible` for generated answers.")
    return "\n".join(lines)


_provider: LLMProvider | None = None


async def get_llm_provider() -> LLMProvider:
    global _provider
    if _provider is not None:
        return _provider
    settings = get_settings()
    choice = settings.llm_provider
    if choice == "auto":
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                response = await client.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags")
            choice = "ollama" if response.status_code < 500 else "none"
        except httpx.HTTPError:
            choice = "none"

    if choice == "ollama":
        _provider = OllamaProvider(settings.ollama_base_url, settings.llm_model, settings.llm_timeout_seconds)
    elif choice == "openai_compatible":
        _provider = OpenAICompatibleProvider(
            settings.openai_base_url,
            settings.openai_api_key,
            settings.openai_model or settings.llm_model,
            settings.llm_timeout_seconds,
        )
    elif choice == "extractive":
        _provider = ExtractiveProvider()
    else:
        _provider = None
        raise LLMNotConfigured()
    return _provider


def reset_provider() -> None:
    """Test/configuration helper."""
    global _provider
    _provider = None


async def llm_health() -> dict[str, object]:
    settings = get_settings()
    try:
        provider = await get_llm_provider()
    except Exception:
        return {
            "status": "not_configured",
            "configured_provider": settings.llm_provider,
            "detail": "No reachable LLM provider. Chat requests return HTTP 503 with setup guidance.",
        }
    status = "up"
    detail = None
    if provider.name == "ollama":
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                response = await client.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags")
            status = "up" if response.status_code == 200 else "degraded"
        except httpx.HTTPError:
            status = "down"
            detail = "Ollama endpoint is unreachable."
    return {"status": status, "provider": provider.name, "model": provider.model, "detail": detail, **provider.describe()}
