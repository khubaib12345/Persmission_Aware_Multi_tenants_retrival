"""Application settings.

All infrastructure settings come from environment variables / ``.env``.
Secrets have no usable production defaults; development-only defaults are
explicitly guarded by ``ALLOW_DEV_AUTH`` and ``ENVIRONMENT``.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env",), env_file_encoding="utf-8", extra="ignore")

    # --- Identity ---------------------------------------------------------
    app_name: str = "SecureRAG Enterprise"
    environment: Literal["development", "test", "staging", "production"] = "development"
    api_prefix: str = "/api/v1"
    app_origin: str = "http://127.0.0.1:5173"

    auth_mode: Literal["dev", "oidc"] = "dev"
    allow_dev_auth: bool = True
    dev_auth_secret: str = "dev-only-insecure-secret-change-me"
    dev_token_ttl_seconds: int = 60 * 60 * 8
    dev_issuer: str = "securerag-dev"
    dev_audience: str = "securerag-api"

    oidc_issuer: str = ""
    oidc_audience: str = "securerag-api"
    oidc_jwks_cache_seconds: int = 600

    # --- Database ---------------------------------------------------------
    # Runtime role: NOT a superuser, subject to row-level security.
    database_url: str = (
        "postgresql+psycopg://securerag_app:securerag_app_password@localhost:55432/securerag"
    )
    # Migration/seed role: owns the schema. Never used to serve API requests.
    database_admin_url: str = (
        "postgresql+psycopg://securerag:securerag_dev_password@localhost:55432/securerag"
    )
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_statement_timeout_ms: int = 15000

    # --- Storage ----------------------------------------------------------
    storage_backend: Literal["local", "minio"] = "local"
    storage_local_root: str = "data/storage"
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = "securerag-documents"
    minio_secure: bool = False
    max_upload_bytes: int = 20 * 1024 * 1024

    # --- Embeddings -------------------------------------------------------
    embedding_provider: Literal["auto", "sentence_transformers", "hashing"] = "auto"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dimension: int = 384
    embedding_batch_size: int = 32

    # --- Chunking ---------------------------------------------------------
    chunk_size_tokens: int = 800
    chunk_overlap_tokens: int = 120

    # --- Retrieval --------------------------------------------------------
    retrieval_top_k: int = 8
    retrieval_candidate_multiplier: int = 4
    retrieval_min_similarity: float = 0.05
    # Minimum cosine similarity for a retrieved chunk to be considered topically
    # relevant to the user question. Authorized chunks below this threshold cannot
    # support an answer, even though they remain visible as retrieval candidates.
    retrieval_relevance_threshold: float = 0.25
    retrieval_cache_ttl_seconds: int = 0  # 0 disables the query cache
    max_context_chunks: int = 8

    # --- LLM --------------------------------------------------------------
    llm_provider: Literal["auto", "ollama", "openai_compatible", "extractive", "none"] = "auto"
    llm_model: str = "llama3.1:8b"
    ollama_base_url: str = "http://127.0.0.1:11434"
    openai_base_url: str = "https://freebuff.com/api/v1/paid"
    openai_api_key: str = ""
    openai_model: str = "claude-3-5-haiku"
    llm_timeout_seconds: float = 120.0
    llm_max_output_tokens: int = 900
    llm_temperature: float = 0.1
    # Ollama defaults to a 2048-token window, which silently drops the beginning of a
    # RAG prompt (including the top-ranked chunk). Retrieve up to 8 chunks (~7k tokens).
    llm_num_ctx: int = 16384

    # --- Observability ----------------------------------------------------
    langfuse_enabled: bool = False
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"
    trace_prompt_preview_chars: int = 0  # deliberately 0: no prompt text sent externally
    log_level: str = "INFO"
    log_json: bool = True

    # --- Rate limiting ----------------------------------------------------
    rate_limit_per_minute: int = 120
    chat_rate_limit_per_minute: int = 30

    # --- Evaluation -------------------------------------------------------
    release_gate_recall_at_5: float = 0.85
    release_gate_faithfulness: float = 0.90
    release_gate_p95_latency_ms: int = 3000

    # --- Security ---------------------------------------------------------
    max_retrieval_top_k: int = 50
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    # --- Developer testing (never available in production) ----------------
    # Enables the developer-only inspection/impersonation API and the
    # "Developer Testing Lab" in the frontend. It is refused outright when
    # ENVIRONMENT=production, when AUTH_MODE=oidc, or when the caller is not on
    # the explicit identity allowlist. It does not weaken any authorization
    # code path; it only allows an authorised developer to *observe* real
    # decisions and to obtain a real token for a seeded test identity.
    dev_testing_enabled: bool = False
    dev_testing_identities: str = ""  # comma-separated emails

    @field_validator("dev_auth_secret")
    @classmethod
    def _validate_secret(cls, value: str) -> str:
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def dev_testing_identity_emails(self) -> set[str]:
        return {
            item.strip().lower()
            for item in self.dev_testing_identities.split(",")
            if item.strip()
        }

    @property
    def dev_testing_available(self) -> bool:
        """Developer tooling is only usable in a development-mode process."""
        return (
            self.dev_testing_enabled
            and self.environment != "production"
            and self.auth_mode == "dev"
            and self.allow_dev_auth
        )

    def validate_runtime(self) -> None:
        """Fail fast on unsafe or unusable configuration."""
        problems: list[str] = []
        if self.environment == "production":
            if self.allow_dev_auth:
                problems.append("ALLOW_DEV_AUTH must be false in production")
            if self.auth_mode == "dev":
                problems.append("AUTH_MODE must be 'oidc' in production")
            if self.dev_auth_secret.startswith("dev-only"):
                problems.append("DEV_AUTH_SECRET still set to a development placeholder")
            if not self.oidc_issuer:
                problems.append("OIDC_ISSUER is required in production")
            if "securerag_app_password" in self.database_url:
                problems.append("DATABASE_URL uses the example development password")
        if self.chunk_overlap_tokens >= self.chunk_size_tokens:
            problems.append("CHUNK_OVERLAP_TOKENS must be smaller than CHUNK_SIZE_TOKENS")
        if self.auth_mode == "dev" and not self.allow_dev_auth:
            problems.append("AUTH_MODE=dev requires ALLOW_DEV_AUTH=true")
        if self.environment == "production" and self.dev_testing_enabled:
            problems.append("DEV_TESTING_ENABLED must be false in production")
        if self.dev_testing_enabled and self.auth_mode != "dev":
            problems.append("DEV_TESTING_ENABLED requires AUTH_MODE=dev")
        if problems:
            raise RuntimeError("Invalid configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
