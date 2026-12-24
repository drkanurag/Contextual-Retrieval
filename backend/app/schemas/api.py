"""Pydantic v2 API request and response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    error: str
    code: str
    correlation_id: str = "-"
    details: dict[str, Any] = Field(default_factory=dict)


# --- Auth ---
class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=8, max_length=255)


class UserSummary(BaseModel):
    id: str
    email: str
    full_name: str
    tenant_id: str
    role: str
    is_active: bool


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user: UserSummary


# --- Documents ---
class DocumentPermissionItem(BaseModel):
    principal_type: str = Field(pattern="^(user|role)$")
    principal_id: str = Field(min_length=1, max_length=100)
    access_level: str = Field(default="read", pattern="^(read|write|admin)$")


class UpdatePermissionsRequest(BaseModel):
    visibility: str = Field(pattern="^(tenant|restricted|private)$")
    grants: list[DocumentPermissionItem] = Field(default_factory=list, max_length=50)


class ReindexRequest(BaseModel):
    chunking_strategy: str | None = None
    chunk_size: int | None = Field(default=None, ge=64, le=4096)
    chunk_overlap: int | None = Field(default=None, ge=0, le=1024)


class DocumentSummary(BaseModel):
    id: str
    source_id: str
    title: str
    filename: str
    mime_type: str
    file_extension: str
    file_size_bytes: int
    language: str
    domain_tag: str
    visibility: str
    status: str
    active_version: int
    latest_version: int
    chunk_count: int
    page_count: int
    content_hash: str
    quality_report: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    items: list[DocumentSummary]
    total: int
    page: int
    page_size: int


class DocumentVersionSummary(BaseModel):
    id: str
    version_number: int
    status: str
    is_active: bool
    chunking_strategy: str
    chunk_size: int
    chunk_overlap: int
    embedding_model_version: str
    contextualization_model_version: str
    prompt_version: str
    created_at: datetime
    activated_at: datetime | None = None


class ChunkSummary(BaseModel):
    chunk_id: str
    document_id: str
    document_version: int
    chunk_position: int
    section_heading: str
    page_number: int
    source_location: str
    original_text: str
    generated_context: str
    contextualized_text: str
    token_count: int
    contains_prompt_injection_signal: bool


class JobSummary(BaseModel):
    id: str
    document_id: str
    document_version_id: str
    status: str
    stage_progress: float
    attempts: int
    max_attempts: int
    cancel_requested: bool
    stage_timings: dict[str, float] = Field(default_factory=dict)
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


# --- Search & Query ---
class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=10000)
    top_k: int = Field(default=10, ge=1, le=100)
    mode: str = Field(
        default="contextual_hybrid",
        pattern="^(dense|bm25|hybrid|contextual_dense|contextual_bm25|contextual_hybrid)$",
    )
    use_reranker: bool = True
    enable_mmr: bool = True
    dense_weight: float | None = Field(default=None, ge=0.0, le=10.0)
    bm25_weight: float | None = Field(default=None, ge=0.0, le=10.0)
    rrf_k: int | None = Field(default=None, ge=1, le=500)
    document_ids: list[str] | None = Field(default=None, max_length=100)


class SearchHitResponse(BaseModel):
    source_id: str
    chunk_id: str
    document_id: str
    document_version: int
    title: str
    section: str
    page_number: int
    source_location: str
    original_text: str
    generated_context: str
    dense_rank: int | None = None
    dense_score: float | None = None
    bm25_rank: int | None = None
    bm25_score: float | None = None
    rrf_score: float
    rerank_score: float | None = None
    final_rank: int
    matched_terms: list[str] = Field(default_factory=list)


class SearchResponse(BaseModel):
    retrieval_run_id: str
    query: str
    intent: str
    mode: str
    entities: list[str]
    exact_identifiers: list[str]
    cache_hit: bool
    used_reranker_fallback: bool
    latency_ms: float
    stage_latencies_ms: dict[str, float]
    total_authorized_documents: int
    results: list[SearchHitResponse]


class QueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=10000)
    top_k: int = Field(default=8, ge=1, le=100)
    conversation_id: str | None = None
    document_ids: list[str] | None = Field(default=None, max_length=100)
    mode: str = Field(
        default="contextual_hybrid",
        pattern="^(dense|bm25|hybrid|contextual_dense|contextual_bm25|contextual_hybrid)$",
    )
    use_reranker: bool = True


class CitationResponse(BaseModel):
    source_id: str
    chunk_id: str
    document_id: str
    document_version: int
    title: str
    page_number: int
    section: str
    original_excerpt: str
    source_location: str
    verified: bool


class QueryResponse(BaseModel):
    conversation_id: str
    message_id: str
    retrieval_run_id: str
    query: str
    intent: str
    answer: str
    evidence_status: str
    citations: list[CitationResponse]
    conflicting_evidence: list[str]
    limitations: list[str]
    model_version: str
    token_usage: dict[str, int]
    latency_ms: float
    stage_latencies_ms: dict[str, float]
    prompt_injection_flagged: bool = False


class ConversationCreateRequest(BaseModel):
    title: str = Field(default="New Conversation", min_length=1, max_length=255)


class FeedbackRequest(BaseModel):
    message_id: str | None = None
    retrieval_run_id: str | None = None
    rating: int = Field(ge=-1, le=5)
    category: str = Field(default="answer_quality", max_length=64)
    comment: str = Field(default="", max_length=2000)


# --- Evaluation ---
class EvaluationRunRequest(BaseModel):
    name: str = Field(default="Contextual Retrieval Ablation A-G", min_length=2, max_length=200)
    top_k: int = Field(default=5, ge=1, le=20)
    chunk_size: int = Field(default=380, ge=128, le=2048)
    chunk_overlap: int = Field(default=48, ge=0, le=512)


# --- Structured SQL / Industrial ---
class StructuredQueryRequest(BaseModel):
    template: str
    asset_code: str | None = Field(default=None, max_length=64)
    priority: str | None = Field(default=None, max_length=24)
    limit: int = Field(default=50, ge=1, le=200)
