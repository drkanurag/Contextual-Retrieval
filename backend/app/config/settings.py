"""Application configuration powered by Pydantic Settings."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Contextual Retrieval AI Platform"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_debug: bool = False
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"

    # Security & Auth
    secret_key: str = Field(
        default="dev-only-insecure-secret-key-change-before-production-deployment-2026",
        min_length=16,
    )
    access_token_expire_minutes: int = Field(default=60, ge=5, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)
    password_min_length: int = Field(default=10, ge=8, le=128)
    enable_demo_seed: bool = True
    demo_admin_email: str = "admin@contextual.local"
    demo_admin_password: str = "ChangeMe!Admin2026"
    demo_user_email: str = "analyst@contextual.local"
    demo_user_password: str = "ChangeMe!User2026"
    enable_pii_redaction: bool = False
    max_upload_size_mb: int = Field(default=25, ge=1, le=250)
    allowed_upload_extensions: str = (
        ".txt,.md,.markdown,.html,.htm,.json,.xml,.csv,.xlsx,.pdf,.docx,.pptx"
    )
    rate_limit_requests_per_minute: int = Field(default=120, ge=10, le=10000)

    # Database
    database_url: str = "sqlite+aiosqlite:///./data/contextual_retrieval.db"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_echo: bool = False

    # Object Storage
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_path: str = "./data/object_storage"
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_bucket_name: str = "contextual-documents"
    s3_region: str = "us-east-1"

    # Cache / Queue
    cache_backend: Literal["memory", "redis"] = "memory"
    redis_url: str = "redis://localhost:6379/0"
    cache_default_ttl_seconds: int = Field(default=300, ge=10, le=86400)

    # Embeddings
    embedding_provider: Literal[
        "local_hashed", "sentence_transformers", "voyage", "jina", "openai_compatible"
    ] = "local_hashed"
    embedding_model_name: str = "local-hashed-ngram-v1"
    embedding_dimension: int = Field(default=384, ge=32, le=4096)
    embedding_batch_size: int = Field(default=32, ge=1, le=512)
    voyage_api_key: str = ""
    jina_api_key: str = ""
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"

    # Contextualization
    contextualizer_provider: Literal[
        "local_extractive", "openai_compatible", "anthropic", "ollama"
    ] = "local_extractive"
    contextualizer_model_name: str = "local-extractive-v1"
    contextualizer_prompt_version: str = "ctx-prompt-v1.0"
    contextualizer_max_context_chars: int = Field(default=320, ge=64, le=1200)
    contextualizer_batch_size: int = Field(default=8, ge=1, le=64)
    anthropic_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"

    # Generation
    llm_provider: Literal[
        "local_grounded", "openai_compatible", "anthropic", "ollama"
    ] = "local_grounded"
    llm_model_name: str = "local-grounded-synthesizer-v1"
    llm_prompt_version: str = "gen-prompt-v1.0"
    llm_max_tokens: int = Field(default=1024, ge=128, le=8192)
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    llm_timeout_seconds: int = Field(default=30, ge=5, le=180)

    # Reranker
    reranker_provider: Literal[
        "local_cross_scorer", "bge_reranker", "cohere", "voyage", "none"
    ] = "local_cross_scorer"
    reranker_model_name: str = "local-lexical-semantic-reranker-v1"
    reranker_top_n: int = Field(default=20, ge=1, le=200)
    reranker_timeout_seconds: float = Field(default=10.0, ge=0.5, le=60.0)
    cohere_api_key: str = ""

    # Retrieval defaults
    retrieval_default_top_k: int = Field(default=10, ge=1, le=100)
    retrieval_dense_weight: float = Field(default=0.55, ge=0.0, le=10.0)
    retrieval_bm25_weight: float = Field(default=0.45, ge=0.0, le=10.0)
    retrieval_rrf_k: int = Field(default=60, ge=1, le=500)
    retrieval_min_score_threshold: float = Field(default=0.0, ge=0.0, le=1.0)
    retrieval_enable_mmr: bool = True
    retrieval_mmr_lambda: float = Field(default=0.7, ge=0.0, le=1.0)
    retrieval_use_contextual_index: bool = True

    # Chunking defaults
    chunking_default_strategy: str = "structure_aware"
    chunking_default_size: int = Field(default=512, ge=64, le=4096)
    chunking_default_overlap: int = Field(default=64, ge=0, le=1024)

    # Feature flags
    feature_knowledge_graph: bool = True
    feature_structured_sql_retrieval: bool = True
    feature_industrial_module: bool = True
    feature_query_rewriting: bool = True
    feature_multimodal_ocr: bool = False

    # Search backend
    bm25_backend: Literal["local_memory", "opensearch"] = "local_memory"
    opensearch_url: str = "http://localhost:9200"

    # Observability
    enable_prometheus: bool = True
    enable_otel: bool = False
    otel_exporter_otlp_endpoint: str = "http://localhost:4317"

    @field_validator("secret_key")
    @classmethod
    def validate_secret_in_prod(cls, v: str) -> str:
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def allowed_extensions_set(self) -> set[str]:
        return {
            ext.strip().lower() if ext.strip().startswith(".") else f".{ext.strip().lower()}"
            for ext in self.allowed_upload_extensions.split(",")
            if ext.strip()
        }

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    def ensure_local_dirs(self) -> None:
        Path(self.storage_local_path).mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite"):
            raw_path = self.database_url.split("///", maxsplit=1)[-1]
            if raw_path and raw_path != ":memory:":
                Path(raw_path).parent.mkdir(parents=True, exist_ok=True)

    def assert_production_safe(self) -> None:
        if self.app_env == "production":
            insecure_markers = ("CHANGE_ME", "dev-only-insecure", "secret")
            lower = self.secret_key.lower()
            if len(self.secret_key) < 32 or any(m.lower() in lower for m in insecure_markers):
                raise RuntimeError(
                    "Refusing to start in production with a default or weak SECRET_KEY."
                )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return Settings()
