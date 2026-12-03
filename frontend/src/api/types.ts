// Mirrors app/api/schemas.py. Keep in sync when the API contract changes.

export type SearchMode = "semantic" | "keyword" | "hybrid";
export type DocumentStatus = "pending" | "processing" | "ready" | "failed";
export type Visibility = "private" | "tenant" | "restricted";

export interface ServiceInfo {
  version: string;
  environment: string;
  embedding_model: string;
  chat_model: string;
  offline_providers: boolean;
  search_modes: SearchMode[];
  default_search_mode: SearchMode;
  uploads_enabled: boolean;
  max_upload_mb: number;
  /** Uploads are forced to "only me", whatever the form says. */
  uploads_private: boolean;
  /** Uploads are deleted after this many hours (null: kept). */
  upload_retention_hours: number | null;
  uploads_per_day: number | null;
  demo_auth_enabled: boolean;
}

export interface Me {
  user_id: string;
  tenant_id: string;
  roles: string[];
  groups: string[];
  can_upload: boolean;
}

export interface Persona {
  id: string;
  name: string;
  title: string;
  description: string;
  roles: string[];
  groups: string[];
}

export interface DemoToken {
  access_token: string;
  token_type: string;
  expires_in: number;
  persona: string;
}

export interface DocumentOut {
  id: string;
  title: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  status: DocumentStatus;
  visibility: Visibility;
  allowed_groups: string[];
  tags: string[];
  owner_id: string;
  chunk_count: number;
  page_count: number | null;
  embedding_model: string | null;
  error: string | null;
  attempts: number;
  created_at: string;
  updated_at: string;
  processed_at: string | null;
}

export interface DocumentList {
  items: DocumentOut[];
  limit: number;
  offset: number;
}

export interface ChunkOut {
  id: string;
  chunk_index: number;
  content: string;
  token_count: number;
  page_start: number | null;
  page_end: number | null;
  heading: string | null;
  embedding_model: string;
}

export interface SearchHit {
  chunk_id: string;
  document_id: string;
  document_title: string;
  content: string;
  chunk_index: number;
  page_start: number | null;
  page_end: number | null;
  heading: string | null;
  similarity: number | null;
  keyword_rank: number | null;
  fused_score: number;
  rerank_score: number | null;
}

export interface SearchResponse {
  query: string;
  results: SearchHit[];
  timings_ms: Record<string, number>;
}

export interface RetrievalParams {
  top_k?: number;
  mode?: SearchMode;
  similarity_threshold?: number;
  rerank?: boolean;
  rewrite?: boolean;
}

export interface Citation {
  source_id: string;
  document_id: string;
  document_title: string;
  chunk_id: string;
  page_start: number | null;
  page_end: number | null;
  snippet: string;
  score: number;
}

export interface ModelUsage {
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: number;
}

export interface QueryResponse {
  answer: string;
  insufficient_evidence: boolean;
  citations: Citation[];
  usage: { total_tokens: number; cost_usd: number; by_model: ModelUsage[] };
  latency_ms: Record<string, number>;
  prompt_version: string;
  flags: string[];
  request_id: string | null;
  retrieved: SearchHit[] | null;
}

export interface UsageRow {
  day: string;
  chat_model: string;
  queries: number;
  prompt_tokens: number;
  completion_tokens: number;
  embedding_tokens: number;
  cost_usd: number;
  avg_latency_ms: number;
  insufficient_evidence: number;
}

export interface UsageReport {
  scope: string;
  since: string;
  until: string;
  rows: UsageRow[];
  total_queries: number;
  total_cost_usd: number;
}
