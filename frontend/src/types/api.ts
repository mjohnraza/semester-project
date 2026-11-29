export type UserRole = 'viewer' | 'analyst' | 'admin';

export interface UserPublic {
  id: string;
  email: string;
  name: string;
  role: UserRole;
  provider: string;
  email_verified: boolean;
  scopes: string[];
  disabled: boolean;
  created_at: string;
}

export interface RegisterResponse {
  user?: UserPublic | null;
  verification_required: boolean;
  delivery: 'smtp' | 'dev_preview';
  message: string;
  dev_verification_code?: string | null;
}

export interface OAuthTokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  refresh_token?: string | null;
  id_token?: string | null;
  scope: string;
  user: UserPublic;
}

export interface OAuthProviderInfo {
  id: 'local' | 'google' | 'github';
  name: string;
  configured: boolean;
  supports_pkce: boolean;
  authorize_path?: string;
  authorize_url?: string;
  description?: string;
  required_env?: string[];
}

export interface OAuthProvidersResponse {
  providers: OAuthProviderInfo[];
  scope_catalog: Record<string, string>;
  role_scopes: Record<UserRole, string[]>;
}

export interface OAuthSessionInfo {
  session_id: string;
  user_id: string;
  user_email: string;
  role: UserRole;
  client_id: string;
  provider: string;
  scopes: string[];
  created_at: string;
  expires_at: string;
  active: boolean;
  revoked: boolean;
}

export interface PricingDetail {
  model: string;
  starting_price_usd_monthly: number | null;
  free_tier_available: boolean;
  details?: string | null;
}

export interface ProductReview {
  author: string;
  role?: string | null;
  rating: number;
  comment: string;
  source?: string | null;
  date?: string | null;
}

export interface ProductTestimonial {
  quote: string;
  author: string;
  title?: string | null;
  company?: string | null;
  source?: string | null;
}

export interface RatingSummary {
  average_rating: number;
  review_count: number;
  source?: string | null;
}

export interface DigitalProduct {
  id: string;
  name: string;
  tagline: string;
  category: string;
  description: string;
  features: string[];
  pricing: PricingDetail;
  license?: string | null;
  integrations: string[];
  limitations: string[];
  source_url: string;
  documentation_url?: string | null;
  tags: string[];
  target_audience: string[];
  technical_stack: string[];
  popularity_score: number;
  verified: boolean;
  collected_at: string;
  provenance_source: string;
  rating_summary?: RatingSummary | null;
  reviews?: ProductReview[];
  testimonials?: ProductTestimonial[];
}

export interface RecommendationItem {
  product: DigitalProduct;
  rank: number;
  score: number;
  semantic_similarity: number;
  feature_match_score: number;
  budget_fit_score: number;
  explanation: string;
  pros: string[];
  cons: string[];
  key_reasons: string[];
  evidence_links: string[];
  confidence_level: string;
  uncertain_claims: string[];
}

export interface RecommendationResponse {
  query_id: string;
  original_query: string;
  parsed_intent: Record<string, unknown>;
  items: RecommendationItem[];
  retrieval_count: number;
  execution_time_ms: number;
  model_adapter_used: string;
  audit_trace_id: string;
}

export interface EvaluationMetrics {
  ndcg_at_5: number;
  mrr: number;
  precision_at_1: number;
  precision_at_3: number;
  precision_at_5: number;
  constraint_satisfaction_rate: number;
  hallucination_score: number;
  avg_latency_ms: number;
}

export interface ModelComparisonReport {
  baseline_zeroshot: EvaluationMetrics;
  baseline_rag: EvaluationMetrics;
  fine_tuned_lora_rag: EvaluationMetrics;
  improvement_ndcg_pct: number;
  improvement_mrr_pct: number;
  summary: string;
  lora_adapter_loaded: boolean;
  evaluation_notes: string[];
  metric_definitions: Record<string, string>;
}

export interface AuditEvent {
  event_id: string;
  trace_id: string;
  span_id: string;
  event_type: string;
  agent_name: string;
  timestamp: string;
  payload: Record<string, unknown>;
  latency_ms?: number | null;
  status: string;
  error_message?: string | null;
}

export interface SavedProductEntry {
  product: DigitalProduct;
  note?: string | null;
  saved_at: string;
}

export interface VaultItemRecord {
  user_id: string;
  product_id: string;
  product: DigitalProduct;
  note?: string | null;
  saved_at: string;
}

export interface HistoryProductSummary {
  id: string;
  name: string;
  url: string;
  category: string;
  score: number;
  source: string;
}

export interface HistoryEntryRecord {
  id: string;
  user_id: string;
  query: string;
  result_count: number;
  top_items: HistoryProductSummary[];
  viewed_at: string;
}

export interface LoRAStatusResponse {
  adapter_loaded: boolean;
  adapter_path?: string;
  adapter_files?: string[];
  base_model: string;
  hyperparameters: Record<string, unknown>;
  training_ready?: boolean;
  training_blockers?: string[];
  training_notes?: string[];
  quantization?: string;
}

export interface CreateProductRequest {
  brief: string;
  category: string;
  model?: { id: string; label: string; source: string } | null;
}

export interface CreateProductResponse {
  product: DigitalProduct;
  model_used: string | null;
}
