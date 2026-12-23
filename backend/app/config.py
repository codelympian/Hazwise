"""Application settings, loaded once from environment variables (and .env).

Every tunable lives here so nothing is hardcoded elsewhere. Model IDs in
particular are only ever read from these settings.
"""

import os
import re
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core.rate import Rate, parse_rate
from app.retrieval.types import RetrievalMode

# A limit written "<count>/<period>" in .env, e.g. 20/10m; "off" for none (ADR-092).
# NoDecode: .env gives "20/10m" as plain text. Without it pydantic-settings tries to
# read a dataclass field as JSON and startup fails.
RateSetting = Annotated[Rate, NoDecode, BeforeValidator(parse_rate)]

INSECURE_SECRET = "change-me"  # noqa: S105 - placeholder value we refuse outside development


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Backend runs from backend/ on the host, so look one level up for the repo .env.
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = True

    # NoDecode: skip pydantic-settings' JSON parsing so the validator below can split CSV.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    jwt_secret: str = INSECURE_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480
    session_cookie_name: str = "hazwise_session"
    cookie_secure: bool = False

    # Password reset by emailed link (ADR-091). The link points at the frontend.
    frontend_url: str = "http://localhost:3000"
    password_reset_expire_minutes: int = Field(default=30, ge=5, le=24 * 60)
    # At most one reset email per address in this many seconds, whoever asks.
    password_reset_cooldown_s: int = Field(default=60, ge=0, le=3600)

    # Rate limits (ADR-092). Over a limit the API answers 429 with Retry-After.
    # Counted in Redis in fixed windows; if Redis is down, requests go through.
    rate_limit_enabled: bool = True
    rate_limit_login_ip: RateSetting = Field(default="20/10m", validate_default=True)
    # Failed sign-ins per email, from anywhere: slows password guessing on one account.
    rate_limit_login_email: RateSetting = Field(default="10/10m", validate_default=True)
    rate_limit_register_ip: RateSetting = Field(default="5/1h", validate_default=True)
    rate_limit_password_reset_ip: RateSetting = Field(default="5/15m", validate_default=True)
    rate_limit_password_reset_confirm_ip: RateSetting = Field(
        default="10/15m", validate_default=True
    )
    # Per signed-in user: each assistant question and analysis run calls the LLM.
    rate_limit_assistant_user: RateSetting = Field(default="60/1h", validate_default=True)
    rate_limit_analysis_user: RateSetting = Field(default="20/1h", validate_default=True)
    # Uploads and reprocessing (CPU for parsing and embedding).
    rate_limit_documents_user: RateSetting = Field(default="30/1h", validate_default=True)

    # Outgoing email through any SMTP server (ADR-092). Blank SMTP_HOST means no email
    # is sent (the worker logs why). Docker Compose points it at Mailpit, which catches
    # every message locally. SMTP_SECURITY: "starttls" upgrades a plain connection
    # (usually port 587), "ssl" is encrypted from the start (usually 465), "none" is for
    # a local catcher only.
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal["none", "starttls", "ssl"] = "none"
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_timeout_s: float = Field(default=10.0, ge=1, le=120)
    mail_from: str = "Hazwise <no-reply@hazwise.local>"

    # 127.0.0.1, not localhost: on Windows "localhost" tries IPv6 first, which compose
    # doesn't publish on, and each connection waits about 2 s (ADR-074).
    database_url: str = "postgresql+asyncpg://hazwise:change-me@127.0.0.1:5433/hazwise"
    redis_url: str = "redis://127.0.0.1:6379/0"

    # LLM provider (spec §5.1). Model IDs only ever come from here (ADR-038).
    llm_provider: Literal["mock", "anthropic", "openai"] = "mock"
    llm_model_strong: str = ""  # chat answers, risk explanations
    llm_model_fast: str = ""  # query rewriting, extraction, eval judging
    # Keys are optional: when blank, each SDK resolves credentials itself
    # (e.g. an `ant auth login` profile for Anthropic).
    anthropic_api_key: SecretStr = SecretStr("")
    openai_api_key: SecretStr = SecretStr("")
    # Reasoning depth per tier (Anthropic `output_config.effort`). Blank = model default.
    llm_effort_strong: Literal["", "low", "medium", "high", "xhigh", "max"] = "medium"
    llm_effort_fast: Literal["", "low", "medium", "high", "xhigh", "max"] = "low"
    # Anthropic server-side refusal fallback per tier. Not every model supports it
    # (Haiku 5.5 doesn't), so it's configurable rather than always on.
    llm_fallbacks_strong: Literal["default", "off"] = "default"
    llm_fallbacks_fast: Literal["default", "off"] = "off"
    llm_max_tokens_answer: int = Field(default=16000, ge=256)
    llm_timeout_s: float = Field(default=120.0, ge=5)
    # Earlier turns sent with a follow-up question (user + assistant messages).
    assistant_history_messages: int = Field(default=6, ge=0, le=40)

    # Embeddings (ADR-021). The model name is fastembed's ID. The weights come from
    # embedding_repo at the pinned embedding_revision (a Hub commit hash).
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_repo: str = "Qdrant/bge-small-en-v1.5-onnx-Q"
    embedding_revision: str = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
    embedding_dim: int = 384
    embedding_max_tokens: int = 512
    model_cache_dir: str = "./.cache/models"
    # Threads per model inference (embedder and reranker), ADR-032. Capped: this laptop is
    # resource-limited, and an explicit value beat onnxruntime's default in the Docker VM.
    embedding_threads: int = Field(default=2, ge=1, le=32)

    # Reranker (ADR-030): local cross-encoder, pinned like the embedder.
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    reranker_revision: str = "a09144355adeed5f58c8ed011d209bf8ee5a1fec"

    # Retrieval (spec §5.3). Every stage is switchable so the eval can compare them.
    # Default (ADR-093): short windows + keyword + BM25, then a small rerank of the best
    # windows. About 1 s more per question than `hybrid`, the default before it (ADR-037).
    # `hybrid_windows` is the same without the rerank, for slower machines.
    retrieval_mode: RetrievalMode = "hybrid_windows_rerank"
    retrieval_candidates: int = 30  # from each of vector and keyword search
    retrieval_top_n: int = 8  # chunks handed to the LLM
    retrieval_neighbours: int = Field(default=4, ge=0, le=8)  # top chunks given their next chunk
    retrieval_max_per_document: int = Field(default=3, ge=0, le=8)  # 0 = no cap (ADR-083)
    # Cross-encoders are slow on CPU (~0.3 s per 350-token passage at 512 tokens), so
    # only the best fused candidates are reranked, each read up to this many tokens.
    rerank_candidates: int = 20
    rerank_max_tokens: int = 256
    window_rerank_candidates: int = Field(default=12, ge=1, le=50)  # hybrid_windows_rerank
    rrf_k: int = 60
    # HNSW candidate list size; iterative scans extend it when filters drop rows (ADR-034).
    hnsw_ef_search: int = Field(default=100, ge=10, le=1000)
    query_expansion: bool = True

    # Chunking (spec §5.2): target ~300-450 tokens, 10-15% overlap, header included.
    chunk_target_tokens: int = 400
    chunk_overlap_ratio: float = 0.12

    # Storage and uploads
    storage_local_path: str = "./storage"
    max_upload_mb: int = 20
    # Ingestion job timeout. A document stuck in `processing` longer than this is stale:
    # its job is assumed dead and the document may be taken over (ADR-033). Long because
    # embedding a 200-page report's windows takes minutes on a laptop CPU (ADR-093).
    ingest_job_timeout_s: int = Field(default=1800, ge=30)
    # The same for an analysis run. Shorter, so a lost run is picked up again sooner.
    assessment_job_timeout_s: int = Field(default=600, ge=30)
    synthetic_data_dir: str = "../data/synthetic"  # `make seed` loads the corpus from here

    demo_password: str = "HazwiseDemo!2026"  # noqa: S105 - documented demo-only login

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        # Allow a comma-separated string in .env: CORS_ORIGINS=http://a,http://b
        if isinstance(value, str) and not value.strip().startswith("["):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("embedding_revision")
    @classmethod
    def _revision_is_pinned(cls, value: str) -> str:
        # A blank revision would mean "whatever is newest on the Hub", which makes
        # evaluation results unreproducible. Refuse it.
        if len(value.strip()) != 40:
            raise ValueError("EMBEDDING_REVISION must be a full 40-character Hub commit hash")
        return value.strip()

    @model_validator(mode="after")
    def _refuse_insecure_secret_in_production(self) -> "Settings":
        if self.app_env == "production" and self.jwt_secret == INSECURE_SECRET:
            raise ValueError("JWT_SECRET must be set to a strong value in production")
        if self.app_env == "production" and "*" in self.cors_origins:
            raise ValueError("CORS_ORIGINS must be an explicit allowlist in production")
        if self.app_env == "production" and self.smtp_username and self.smtp_security == "none":
            raise ValueError(
                "SMTP_SECURITY must be starttls or ssl in production: "
                "with none, the SMTP password crosses the network unencrypted"
            )
        if self.app_env == "production" and re.search(
            r"//(localhost|127\.0\.0\.1)([:/]|$)", self.frontend_url
        ):
            raise ValueError(
                "FRONTEND_URL must be the public address in production: reset links use it"
            )
        return self


def worker_max_jobs(settings: Settings) -> int:
    """Concurrent ingestion jobs. Jobs share one model instance and each inference uses
    EMBEDDING_THREADS threads, so cores // threads keeps the total within the core count."""
    return max(1, (os.cpu_count() or 1) // settings.embedding_threads)


@lru_cache
def get_settings() -> Settings:
    return Settings()
