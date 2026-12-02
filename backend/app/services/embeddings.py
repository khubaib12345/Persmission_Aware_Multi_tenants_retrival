"""Embedding adapters.

The default candidate is ``sentence-transformers/all-MiniLM-L6-v2`` (384 dims).
When the model cannot be loaded (not installed / no network) the service falls
back to a deterministic local feature-hashing embedder with the same dimension.
The fallback is never silently mixed with MiniLM vectors: every chunk records
its embedding model and retrieval filters on the active model.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
from functools import lru_cache

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class EmbeddingError(RuntimeError):
    pass


class EmbeddingProvider:
    name: str = "unknown"
    dimension: int = 384
    kind: str = "unknown"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]

    def describe(self) -> dict[str, object]:
        return {"name": self.name, "kind": self.kind, "dimension": self.dimension}


class HashingEmbeddingProvider(EmbeddingProvider):
    """Deterministic feature-hashing embedder.

    Not a semantic model: it captures lexical overlap only. It exists so the
    ingestion and retrieval pipeline can run (and be tested) with no external
    downloads, and it is reported as a degraded provider by the health endpoint.
    """

    def __init__(self, dimension: int = 384) -> None:
        self.dimension = dimension
        self.name = f"local-hashing-v1-{dimension}"
        self.kind = "hashing_fallback"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return vector
        counts: dict[str, int] = {}
        for token in tokens:
            counts[token] = counts.get(token, 0) + 1
        for token, count in counts.items():
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign * (1.0 + math.log(count))
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            return vector
        return [value / norm for value in vector]


class SentenceTransformerProvider(EmbeddingProvider):
    kind = "sentence_transformers"

    def __init__(self, model_name: str, expected_dimension: int) -> None:
        from sentence_transformers import SentenceTransformer  # heavy import

        self._model = SentenceTransformer(model_name)
        dimension = int(self._model.get_sentence_embedding_dimension())
        if dimension != expected_dimension:
            raise EmbeddingError(
                f"Embedding dimension mismatch: model {model_name} produces {dimension} "
                f"but EMBEDDING_DIMENSION={expected_dimension}. Update configuration and reindex."
            )
        self.dimension = dimension
        self.name = model_name

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._model.encode(
            texts,
            batch_size=get_settings().embedding_batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [list(map(float, vector)) for vector in vectors]


class _ProviderHolder:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.provider: EmbeddingProvider | None = None
        self.fallback_reason: str | None = None

    def get(self) -> EmbeddingProvider:
        if self.provider is not None:
            return self.provider
        with self.lock:
            if self.provider is not None:
                return self.provider
            settings = get_settings()
            provider: EmbeddingProvider
            if settings.embedding_provider in ("auto", "sentence_transformers"):
                try:
                    provider = SentenceTransformerProvider(
                        settings.embedding_model, settings.embedding_dimension
                    )
                except Exception as exc:  # missing package, offline model download, ...
                    if settings.embedding_provider == "sentence_transformers":
                        raise EmbeddingError(
                            f"Configured embedding provider failed to load: {type(exc).__name__}: {exc}"
                        ) from exc
                    self.fallback_reason = f"{type(exc).__name__}: {exc}"
                    logger.warning(
                        "Falling back to deterministic hashing embedder: %s", self.fallback_reason
                    )
                    provider = HashingEmbeddingProvider(settings.embedding_dimension)
            else:
                provider = HashingEmbeddingProvider(settings.embedding_dimension)
                self.fallback_reason = "EMBEDDING_PROVIDER=hashing"
            self.provider = provider
            return provider


_holder = _ProviderHolder()


def get_embedding_provider() -> EmbeddingProvider:
    return _holder.get()


def embedding_health() -> dict[str, object]:
    settings = get_settings()
    provider = get_embedding_provider()
    return {
        "configured": settings.embedding_model
        if settings.embedding_provider != "hashing"
        else "hashing",
        "active_model": provider.name,
        "kind": provider.kind,
        "dimension": provider.dimension,
        "degraded": provider.kind != "sentence_transformers",
        "fallback_reason": _holder.fallback_reason,
    }


def reset_provider_cache() -> None:
    """Test helper."""
    _holder.provider = None
    _holder.fallback_reason = None
