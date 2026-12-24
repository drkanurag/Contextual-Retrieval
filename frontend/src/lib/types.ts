export interface UserSummary {
  id: string;
  email: string;
  full_name: string;
  tenant_id: string;
  role: string;
  is_active: boolean;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in_minutes: number;
  user: UserSummary;
}

export interface DocumentSummary {
  id: string;
  source_id: string;
  title: string;
  filename: string;
  mime_type: string;
  file_extension: string;
  file_size_bytes: number;
  language: string;
  domain_tag: string;
  visibility: string;
  status: string;
  active_version: number;
  latest_version: number;
  chunk_count: number;
  page_count: number;
  content_hash: string;
  quality_report: Record<string, unknown>;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentVersionSummary {
  id: string;
  version_number: number;
  status: string;
  is_active: boolean;
  chunking_strategy: string;
  chunk_size: number;
  chunk_overlap: number;
  embedding_model_version: string;
  contextualization_model_version: string;
  prompt_version: string;
  created_at: string;
  activated_at: string | null;
}

export interface ChunkSummary {
  chunk_id: string;
  document_id: string;
  document_version: number;
  chunk_position: number;
  section_heading: string;
  page_number: number;
  source_location: string;
  original_text: string;
  generated_context: string;
  contextualized_text: string;
  token_count: number;
  contains_prompt_injection_signal: boolean;
}

export interface JobSummary {
  id: string;
  document_id: string;
  document_version_id: string;
  status: string;
  stage_progress: number;
  attempts: number;
  max_attempts: number;
  cancel_requested: boolean;
  stage_timings: Record<string, number>;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface SearchHit {
  source_id: string;
  chunk_id: string;
  document_id: string;
  document_version: number;
  title: string;
  section: string;
  page_number: number;
  source_location: string;
  original_text: string;
  generated_context: string;
  dense_rank: number | null;
  dense_score: number | null;
  bm25_rank: number | null;
  bm25_score: number | null;
  rrf_score: number;
  rerank_score: number | null;
  final_rank: number;
  matched_terms: string[];
}

export interface SearchResponse {
  retrieval_run_id: string;
  query: string;
  intent: string;
  mode: string;
  entities: string[];
  exact_identifiers: string[];
  cache_hit: boolean;
  used_reranker_fallback: boolean;
  latency_ms: number;
  stage_latencies_ms: Record<string, number>;
  total_authorized_documents: number;
  results: SearchHit[];
}

export interface Citation {
  source_id: string;
  chunk_id: string;
  document_id: string;
  document_version: number;
  title: string;
  page_number: number;
  section: string;
  original_excerpt: string;
  source_location: string;
  verified: boolean;
}

export interface QueryResponse {
  conversation_id: string;
  message_id: string;
  retrieval_run_id: string;
  query: string;
  intent: string;
  answer: string;
  evidence_status: string;
  citations: Citation[];
  conflicting_evidence: string[];
  limitations: string[];
  model_version: string;
  token_usage: Record<string, number>;
  latency_ms: number;
  stage_latencies_ms: Record<string, number>;
  prompt_injection_flagged: boolean;
}

export interface ConversationItem {
  id: string;
  title: string;
  created_at: string;
  updated_at?: string;
}

export interface EvaluationExperiment {
  code: string;
  label: string;
  mode: string;
  use_reranker: boolean;
  precision_at_k: number;
  recall_at_k: number;
  hit_rate_at_k: number;
  mrr: number;
  mrr_ci95: [number, number];
  ndcg_at_k: number;
  map: number;
  retrieval_failure_rate: number;
  abstention_accuracy: number | null;
  citation_accuracy: number | null;
  latency_p50_ms: number;
  latency_p95_ms: number;
  latency_p99_ms: number;
}

export interface EvaluationRunRecord {
  id: string;
  name: string;
  status: string;
  dataset_version: string;
  created_at: string;
  model_info?: Record<string, string>;
  experiments?: EvaluationExperiment[];
  report?: {
    top_k: number;
    corpus_doc_count: number;
    total_chunks_indexed: number;
    index_build_time_ms: number;
    disclosure: string;
    experiments: EvaluationExperiment[];
    failure_cases: Array<Record<string, unknown>>;
    models: Record<string, string>;
  };
}
