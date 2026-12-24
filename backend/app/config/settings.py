"""Application configuration with strict production/staging fail-closed validation."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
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
    metrics_scrape_token: str = ""

    # Security & Auth
    secret_key: str = Field(
        default="dev-only-insecure-secret-key-change-before-production-deployment-2026",
        min_length=16,
    )
    access_token_expire_minutes: int = Field(default=60, ge=5, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)
    password_min_length: int = Field(default=10, ge=8, le=128)
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    enable_public_registration: bool = False
    default_document_visibility: Literal["private", "restricted", "tenant"] = "private"
    enable_demo_seed: bool = False
    enable_investor_demo: bool = True
    demo_admin_email: str = "admin"
    demo_admin_password: str = "admin"
    demo_user_email: str = "analyst@contextual.local"
    demo_user_password: str = "ChangeMe!User2026"
    enable_pii_redaction: bool = False
    max_upload_size_mb: int = Field(default=25, ge=1, le=250)
    allowed_upload_extensions: str = (
        ".txt,.md,.markdown,.html,.htm,.json,.xml,.csv,.xlsx,.pdf,.docx,.pptx"
    )
    rate_limit_requests_per_minute: int = Field(default=120, ge=10, le=10000)
    auth_rate_limit_per_minute: int = Field(default=20, ge=5, le=1000)
    trust_proxy_headers: bool = False
    trusted_proxy_ips: str = "127.0.0.1"

    # Database
    database_url: str = "sqlite+aiosqlite:///./data/contextual_retrieval.db"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_echo: bool = False
    db_auto_create_tables: bool = True
    db_enforce_rls_context: bool = False
    ingestion_mode: Literal["inline", "durable"] = "inline"
    worker_lease_seconds: int = Field(default=90, ge=6, le=3600)
    index_generation: str = "v1"
    provider_timeout_seconds: float = Field(default=30, ge=1, le=180)
    provider_max_concurrency: int = Field(default=8, ge=1, le=64)
    provider_retry_budget: int = Field(default=1, ge=0, le=3)

    # Object Storage
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_path: str = "./data/object_storage"
    s3_endpoint_url: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_bucket_name: str = "contextual-documents"
    s3_region: str = "us-east-1"

    # Cache / Queue
    cache_backend: Literal["memory", "redis"] = "memory"
    redis_url: str = "redis://localhost:6379/0"
    cache_default_ttl_seconds: int = Field(default=300, ge=10, le=86400)

    # Provider fallback policy (strictly explicit — never silent)
    allow_provider_fallback: bool = False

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
    contextualizer_prompt_version: str = "ctx-prompt-v1.1"
    contextualizer_max_context_chars: int = Field(default=420, ge=64, le=1600)
    contextualizer_batch_size: int = Field(default=8, ge=1, le=64)
    contextualizer_concurrency: int = Field(default=4, ge=1, le=16)
    anthropic_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"

    # Generation
    llm_provider: Literal[
        "local_grounded", "openai_compatible", "anthropic", "ollama"
    ] = "local_grounded"
    llm_model_name: str = "local-grounded-synthesizer-v1"
    llm_prompt_version: str = "gen-prompt-v1.1"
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
    retrieval_min_dense_similarity: float = Field(default=0.01, ge=0.0, le=1.0)
    retrieval_enable_mmr: bool = True
    retrieval_mmr_lambda: float = Field(default=0.7, ge=0.0, le=1.0)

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

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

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
        if self.storage_backend == "local":
            Path(self.storage_local_path).mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite"):
            raw_path = self.database_url.split("///", maxsplit=1)[-1]
            if raw_path and raw_path != ":memory:":
                Path(raw_path).parent.mkdir(parents=True, exist_ok=True)

    def assert_production_safe(self) -> None:
        """Fail closed when staging/production deployment uses unsafe settings."""
        if self.app_env not in {"production", "staging"}:
            return

        errors: list[str] = []

        lower_key = self.secret_key.lower()
        if (
            len(self.secret_key) < 32
            or "change" in lower_key
            or "insecure" in lower_key
            or "dev-only" in lower_key
            or lower_key in {"secret", "changeme"}
        ):
            errors.append("Invalid or default SECRET_KEY (must be >=32 random characters).")

        if self.enable_demo_seed:
            errors.append("ENABLE_DEMO_SEED must be false in staging/production.")
        if self.app_debug:
            errors.append("APP_DEBUG must be false in staging/production.")
        if self.enable_public_registration:
            errors.append("ENABLE_PUBLIC_REGISTRATION must be false in staging/production.")
        if self.database_url.startswith("sqlite"):
            errors.append("SQLite is prohibited in staging/production; configure PostgreSQL.")
        if not self.is_postgres:
            errors.append("Production requires PostgreSQL.")
        if self.storage_backend != "s3" or self.cache_backend != "redis":
            errors.append("Production requires S3 storage and Redis cache.")
        if self.ingestion_mode != "durable":
            errors.append("Production requires durable ingestion workers.")
        if self.db_auto_create_tables:
            errors.append("Production requires migrations; disable DB_AUTO_CREATE_TABLES.")
        if self.trust_proxy_headers and (not self.trusted_proxy_ips or "*" in self.trusted_proxy_ips):
            errors.append("Trusted proxies must be explicitly allowlisted.")
        if not self.cookie_secure:
            errors.append("COOKIE_SECURE must be true in staging/production.")
        if self.default_document_visibility == "tenant":
            errors.append("DEFAULT_DOCUMENT_VISIBILITY must be 'private' or 'restricted' in staging/production.")
        if "*" in self.cors_origin_list:
            errors.append("Wildcard CORS origins are prohibited in staging/production.")
        if any("localhost" in o or "127.0.0.1" in o for o in self.cors_origin_list):
            errors.append("Loopback CORS origins are not allowed in staging/production.")
        if any(o.startswith("http://") for o in self.cors_origin_list):
            errors.append("CORS origins must use HTTPS in staging/production.")

        if self.storage_backend == "s3":
            if not (self.s3_access_key and self.s3_secret_key and self.s3_bucket_name):
                errors.append("S3 storage credentials and bucket name must be set.")
            if self.s3_access_key == "minioadmin" or "change" in self.s3_secret_key.lower():
                errors.append("Default S3/MinIO credentials are prohibited in staging/production.")

        # Validate enabled cloud provider API keys
        if self.embedding_provider == "voyage" and not self.voyage_api_key:
            errors.append("VOYAGE_API_KEY is required when embedding_provider=voyage.")
        if self.embedding_provider == "jina" and not self.jina_api_key:
            errors.append("JINA_API_KEY is required when embedding_provider=jina.")
        if self.embedding_provider == "openai_compatible" and not self.openai_api_key:
            errors.append("OPENAI_API_KEY is required when embedding_provider=openai_compatible.")
        if self.contextualizer_provider == "anthropic" and not self.anthropic_api_key:
            errors.append("ANTHROPIC_API_KEY is required when contextualizer_provider=anthropic.")
        if self.contextualizer_provider == "openai_compatible" and not self.openai_api_key:
            errors.append("OPENAI_API_KEY is required when contextualizer_provider=openai_compatible.")
        if self.llm_provider == "anthropic" and not self.anthropic_api_key:
            errors.append("ANTHROPIC_API_KEY is required when llm_provider=anthropic.")
        if self.llm_provider == "openai_compatible" and not self.openai_api_key:
            errors.append("OPENAI_API_KEY is required when llm_provider=openai_compatible.")
        if self.reranker_provider == "cohere" and not self.cohere_api_key:
            errors.append("COHERE_API_KEY is required when reranker_provider=cohere.")
        if self.reranker_provider == "voyage" and not self.voyage_api_key:
            errors.append("VOYAGE_API_KEY is required when reranker_provider=voyage.")

        # Prevent default/trivial passwords remaining configured
        if self.enable_demo_seed and (
            self.demo_admin_password.lower() in {"admin", "password", "changeme"}
            or "change" in self.demo_admin_password.lower()
        ):
            errors.append("Trivial admin password detected.")

        if errors:
            raise RuntimeError("Unsafe deployment configuration:\n- " + "\n- ".join(errors))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return Settings()
