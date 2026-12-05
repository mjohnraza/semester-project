/** Shared API response types (no account or session types: the app has none). */
export interface PricingDetail {
  model: string;
  starting_price_usd_monthly: number | null;
  free_tier_available: boolean;
  seat_price_usd_monthly?: number | null;
  seats_included?: number | null;
  usage_price_usd_per_1k?: number | null;
  requests_included?: number | null;
  overage_price_usd_per_1k?: number | null;
  overage_enabled?: boolean;
  expected_monthly_cost_usd?: number | null;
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

export interface CompareRequest {
  product_a_id: string;
  product_b_id: string;
  chosen: 'a' | 'b';
  reason?: string;
  scores?: Record<string, number>;
  context?: Record<string, unknown>;
}

export interface CompareResponse {
  id: string;
  slug: string;
  status: string;
}

export interface FeedbackRequest {
  pair_id: string;
  score: number;
  comment?: string;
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
  proof_links?: { claim: string; verdict: string; source_url: string; source_title: string; passage: string; verification_method: string }[];
  uncertain_claims: string[];
  expected_monthly_cost_usd?: number | null;
  economic_rank?: number | null;
  other_candidates?: DigitalProduct[];
}

export interface ProductSuggestion {
  product: DigitalProduct;
  similarity: number;
  reason: string;
}

export interface SuggestionResponse {
  query: string;
  note: string;
  items: ProductSuggestion[];
}

export type AgentStepStatus =
  | 'pending'
  | 'awaiting_approval'
  | 'running'
  | 'completed'
  | 'declined'
  | 'failed';

export interface AgentRunStepRecord {
  id: string;
  tool: string;
  label: string;
  status: AgentStepStatus;
  detail?: string | null;
  updated_at: string;
}

export interface AgentRunRecord {
  id: string;
  user_id: string;
  title: string;
  prompt: string;
  kind: 'chain' | 'customer';
  status: 'running' | 'completed' | 'attention' | 'declined' | 'failed';
  detail?: string | null;
  created_at: string;
  updated_at: string;
  steps: AgentRunStepRecord[];
}

export interface CustomerDraftEvidence {
  title: string;
  url: string;
  snippet: string;
  source: string;
  /** Sentence quoted from the crawled page, when the page described friction. */
  quote?: string;
  /** Every friction sentence this source contributed, best first. */
  quotes?: string[];
  /** True when the quote is the customer speaking, not a writer about them. */
  first_person?: boolean;
  crawled?: boolean;
  /** How the page was fetched: firecrawl_live or http_fetch. */
  method?: string;
}

export interface CustomerChannelStats {
  /** Posts (or pages) this channel handed back for inspection. */
  posts_read: number;
  /** Posts that yielded at least one sentence passing the filter. */
  posts_quoted: number;
  /** Sentences that passed the filter. */
  quotes_kept: number;
  /** Sentences that survived ranking into the draft. */
  quotes_in_draft: number;
}

export interface CustomerRetrievalRound {
  round: number;
  web_queries: string[];
  complaint_queries: string[];
  web_results: number;
  complaints_read: number;
  /** What this round read and kept, per channel. */
  channels?: Record<string, Partial<CustomerChannelStats>>;
  passages: number;
  first_person_passages: number;
  /** Why the agent stopped or went round again. */
  decision: string;
}

export interface CustomerRetrievalTrace {
  queries: string[];
  pages_attempted: number;
  pages_crawled: number;
  pages_failed: number;
  quotes: number;
  crawl_methods: string[];
  /** First-person posts read from Hacker News, Stack Exchange and GitHub. */
  complaints_read?: number;
  /** Per-channel tally: posts read, quotes kept, quotes used in the draft. */
  channels?: Record<string, CustomerChannelStats>;
  /** Quotes that are the customer's own words. */
  first_person_quotes?: number;
  /** How passages were ranked: qdrant (vector search) or lexical (fallback). */
  vector_store?: 'qdrant' | 'lexical' | 'none';
  /** Which embedder produced the vectors. */
  embedder?: string;
  dimension?: number;
  passages?: number;
  rounds?: CustomerRetrievalRound[];
}

export interface CustomerProfileDraft {
  name: string;
  segment: string | null;
  contact: string | null;
  pain_points: string[];
  symptoms: string[];
  root_cause: string | null;
  notes: string | null;
}

export interface CustomerDraftResponse {
  draft: CustomerProfileDraft;
  brief: string;
  evidence: CustomerDraftEvidence[];
  web_search_used: boolean;
  grounded: boolean;
  web_search_available: boolean;
  inspiration: string;
  note: string;
  /** The agentic RAG trace: retrieve → crawl → select → verify. */
  retrieval?: CustomerRetrievalTrace;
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

export interface DeepEvalMetricResult {
  name: string;
  score: number;
  threshold: number;
  passed: boolean;
  reason: string;
  evaluation_model: string;
}

export interface DeepEvalTestCaseResult {
  query_id: string;
  input: string;
  actual_output: string;
  expected_output?: string | null;
  retrieval_context_count: number;
  retrieval_context_preview: string[];
  passed: boolean;
  metrics: DeepEvalMetricResult[];
}

export interface DeepEvalReport {
  deepeval_version: string;
  judge_mode: string;
  judge_model: string;
  threshold: number;
  total_cases: number;
  passed_cases: number;
  pass_rate: number;
  metric_averages: Record<string, number>;
  test_cases: DeepEvalTestCaseResult[];
  notes: string[];
  execution_time_ms: number;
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
  base_model_available: boolean;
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

export interface AppStoreMarket {
  code: string;
  storefront_id: number;
  language_id: number | null;
  language: string;
  asc_locales: string[];
  name: string;
  flag: string;
  note: string;
  header: string;
}

export interface AppStoreApp {
  app_id: string;
  name: string;
  developer: string;
  icon_url: string;
  store_url: string;
  genre: string;
  kind: 'mine' | 'competitor' | 'brainstorm';
  markets: string[];
  added_at: string;
}

export type AppStoreVerdict =
  | 'unchecked'
  | 'unknown'
  | 'dead'
  | 'swap'
  | 'own'
  | 'push'
  | 'maybe'
  | 'target'
  | 'hard';

export interface AppStoreCell {
  term_id?: string;
  text: string | null;
  hidden?: boolean;
  checked: boolean;
  in_listing: boolean | null;
  verdict: AppStoreVerdict;
  rank?: number | null;
  volume?: number | null;
  difficulty?: number | null;
  density?: number | null;
  checked_at?: string;
}

export interface AppStoreBoardRow {
  concept_id: string | null;
  label: string;
  tier: string;
  cells: Record<string, AppStoreCell>;
}

export interface AppStoreBoard {
  app: AppStoreApp;
  markets: { code: string; name: string; language: string; flag: string }[];
  rows: AppStoreBoardRow[];
  tracked_pairs: number;
}

export interface AppStoreTopApp {
  id: string;
  name: string;
  developer: string;
  icon_url: string;
  rating_count: number | null;
  genre: string;
  store_url: string;
  subtitle?: string | null;
}

export interface AppStoreTermDetail {
  app_id: string;
  text: string;
  storefront: { code: string; name: string; language: string; flag: string };
  checked: boolean;
  verdict: AppStoreVerdict;
  rank: number | null;
  volume: number | null;
  volume_parts?: {
    score: number;
    relevance_component: number;
    hint_depth: number | null;
    hint_boost: number;
    estimated: boolean;
    basis: string;
  };
  difficulty: number | null;
  density?: number;
  hint_depth: number | null;
  top: AppStoreTopApp[];
  history: { day: string; rank: number | null }[];
  in_listing: boolean | null;
  hidden: boolean;
}

export interface AppStoreCheckResult {
  app_id: string;
  day: string;
  pairs_planned: number;
  pairs_checked: number;
  pairs_skipped_today: number;
  pairs_failed: { text: string; storefront: string; error: string }[];
  stopped: string | null;
}

export interface AppStoreQueryMarket {
  storefront: { code: string; name: string; language: string; flag: string };
  volume: number;
  volume_parts: { estimated: boolean; basis: string };
  difficulty: number | null;
  top: AppStoreTopApp[];
  result_count: number;
}

export interface OpportunityTopItem {
  category: string;
  phrase: string;
  storefront: { code: string; name: string; language: string; flag: string };
  score: number;
  opportunity: string;
  verdict: AppStoreVerdict;
  demand_score: number | null;
  difficulty_score: number | null;
  density: number | null;
  rank: number | null;
  reason: string;
  checked_at?: string;
}

export interface OpportunityByDecision {
  [key: string]: OpportunityTopItem[];
}

export interface OpportunityCacheInfo {
  day: string;
  pairs_total: number;
  pairs_cached: number;
  pairs_searched: number;
  served_from: 'memory' | 'cache' | 'mixed' | 'live' | 'browser';
  memory_hit?: boolean;
  forced?: boolean;
  ttl_seconds?: number;
  concurrency?: number;
}

export interface AppStoreOpportunityScan {
  categories: string[];
  storefronts: string[];
  top: OpportunityTopItem[];
  by_decision: OpportunityByDecision;
  errors: Record<string, { storefront: string; error: string }[]>;
  latency: string | null;
  cache?: OpportunityCacheInfo;
  elapsed_ms?: number;
  note: string;
}

export interface AppStoreQueryResult {
  query: string;
  normalized: string;
  markets: AppStoreQueryMarket[];
  errors: { storefront: string; error: string }[];
  related_products: {
    id: string;
    name: string;
    category: string;
    pricing: string;
    source_url: string;
    score: number;
  }[];
  note: string;
}
