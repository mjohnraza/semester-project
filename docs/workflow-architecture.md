# Workflow Architecture: LangGraph + PydanticAI

This document describes the execution engine that replaced the hand-written
stage sequence in `src/agents/orchestrator.py`. It covers the graph state, every
node and edge, the retry/timeout policy, what PydanticAI owns, and what remains
with the existing deterministic intelligence.

## 1. Layering

```
FastAPI / MCP / CLI
        │
        ▼
AgenticWorkflowOrchestrator      response cache, audit event, response contract
        │
        ▼
LangGraph StateGraph             routing, retries, checkpoints, budgets
        │
        ├── RequirementAnalysisAgent ── PydanticAI RequirementAdvisor
        ├── WebResearchAgent         ── PydanticAI ResearchAdvisor
        ├── RetrievalAgent           ── HybridRetriever (no LLM)
        ├── RankingAgent             ── RecommendationEngine + optional vLLM LoRA
        │                              └─ PydanticAI RankingAdvisor (notes only)
        └── EvidenceVerificationAgent ── deterministic evidence rules
                                       └─ PydanticAI EvidenceAdvisor (adds concerns)
```

PydanticAI never decides ordering, prices, features, or evidence status. It
produces typed advisory data that the deterministic layer validates and merges.

## 2. Graph state

`src/agents/graph.py` defines `WorkflowState` (a `TypedDict`):

| Field | Type | Purpose |
| --- | --- | --- |
| `agent_state` | `AgentState` | The existing, now fully typed workflow snapshot (`query`, `parsed_intent`, `retrieved_candidates: list[tuple[DigitalProduct, float]]`, `ranked_items`, notes, flags). |
| `verification_attempts` | `int` | Number of verification passes executed (first + retries). |
| `max_verification_attempts` | `int` | `AGENT_MAX_VERIFICATION_RETRIES + 1`. |
| `verification_retryable` | `bool` | True only when a hard evidence conflict remains, so a retry can change the result. |
| `steps` | `int` | Guarded stage count, bounded by `AGENT_MAX_STEPS`. |
| `started_monotonic` | `float` | Per-run deadline origin (`AGENT_TOTAL_TIMEOUT_SECONDS`). |
| `stage_trace` | `Annotated[list[dict], operator.add]` | Per-stage status, latency, step, note. |
| `errors` | `Annotated[list[str], operator.add]` | Stage failures (also copied into audit notes). |

No module-level mutable workflow state is used. The graph is compiled once per
orchestrator; each invocation starts from a fresh `AgentState` and its own
counters.

## 3. Nodes

| Node | Wraps | Behaviour |
| --- | --- | --- |
| `requirements` | `RequirementAnalysisAgent` | Deterministic parsing, optional PydanticAI gap-fill, then the existing `DeterministicRequestRouter` plan. Deterministic plans set candidates here. |
| `research` | `WebResearchAgent` | Guarded live search/URL fetch. The ResearchAdvisor can declare the catalog sufficient or add up to two queries; a deterministic plan never reaches this node. |
| `retrieval` | `RetrievalAgent` | Unchanged hybrid BM25 + dense + RRF + MMR pipeline and news enrichment. |
| `ranking` | `RankingAgent` | Unchanged hard constraints, `RecommendationEngine`, optional vLLM LoRA ordering, then optional PydanticAI notes for the top three items. |
| `verification` | `EvidenceVerificationAgent` | Existing evidence rules; `strict=True` on retries removes items with hard evidence conflicts; optional PydanticAI review adds concerns (never removes them). |
| `finalize` | none | Drops recommendations without a valid `http(s)` source URL, renumbers ranks, records early-exit notes. |

Each node runs through `_run_stage`, which:

1. enforces `AGENT_MAX_STEPS` and the total deadline;
2. applies `asyncio.wait_for` with `min(AGENT_STEP_TIMEOUT_SECONDS, remaining)`;
3. validates the returned `AgentState` with `model_validate` between stages;
4. degrades to the incoming state with a `Guardrail:` note on timeout/error;
5. appends one `stage_trace` entry.

## 4. Routing

```
START → requirements
requirements ── deterministic + candidates ──────────────→ ranking
             ── deterministic + no candidates ──────────→ finalize
             ── otherwise ──────────────────────────────→ research

research   → retrieval
retrieval  ── candidates → ranking
           ── none       → finalize
ranking    ── items      → verification
           ── none       → finalize
verification ── passed                        → finalize
             ── failed + retryable + budget   → verification (strict)
             ── failed + no retry benefit     → finalize
finalize   → END
```

This preserves the previous optimizations:

- deterministic lookups skip **both** research and retrieval, and never invoke a model;
- research is skipped when the caller disables it, when configuration disables it,
  or when the ResearchAdvisor says the catalog is sufficient;
- empty candidate/ranking sets terminate early instead of running later stages.

## 5. Retry and error policy

- **Model calls**: `AI_AGENT_MAX_RETRIES` structured-output retries inside
  PydanticAI. A provider failure raises nothing to the workflow: the advisor
  returns `None`, trips a shared circuit breaker for
  `AI_AGENT_FAILURE_COOLDOWN_SECONDS`, and the deterministic result stands.
- **Connectivity**: a TCP probe (`AI_AGENT_PROBE_TIMEOUT_SECONDS`) runs before the
  first model construction, so a filtered/absent vLLM port does not add an HTTP
  timeout to every request. The HTTP client itself has no hidden SDK retries and
  a bounded connect timeout.
- **Verification**: the first pass is deterministic. If hard evidence conflicts
  remain, the graph retries with `strict=True` up to
  `AGENT_MAX_VERIFICATION_RETRIES`; the strict pass removes unsupported items so
  the retry can actually succeed. Soft claims are not retried.
- **Stages**: timeout/exception is recorded and the workflow continues; the API
  always receives a valid `RecommendationResponse`.
- **Whole graph**: `asyncio.wait_for` adds `AGENT_STEP_TIMEOUT_SECONDS` of slack to
  `AGENT_TOTAL_TIMEOUT_SECONDS`; on total timeout the orchestrator returns an
  empty, audited response rather than an unhandled error.

## 6. Checkpointing

When `LANGGRAPH_CHECKPOINTING=true` (default), the orchestrator compiles the
graph with LangGraph's `MemorySaver` and invokes it with
`thread_id = <audit_trace_id>`. A checkpoint is written after each superstep, so
`graph.aget_state(config)` returns the latest `agent_state`, step count, and
stage trace. This is in-process persistence only; it is not a durable store.

## 7. PydanticAI contracts

Defined in `src/agents/contracts.py`; all reuse existing enums/models:

| Advisor | Output model | Merge rule |
| --- | --- | --- |
| `RequirementAdvisor` | `RequirementRefinement` | Fills only missing category/budget/OSS/stack; features must match the curated lexicon. Explicit user values always win. Skipped for deterministic requests. |
| `ResearchAdvisor` | `ResearchPlan` | Can skip live search or add at most two queries. |
| `RankingAdvisor` | `RankingNarrative` | Notes for supplied IDs only; cannot reorder or add products; cautions become uncertainty entries. |
| `EvidenceAdvisor` | `EvidenceReview` | Adds concerns for unsupported claims; never clears existing concerns or marks a hard conflict as safe. |

Provider configuration is centralized in `src/agents/ai_runtime.py` and uses the
vLLM OpenAI-compatible endpoint (`VLLM_BASE_URL`, `VLLM_MODEL`, `VLLM_API_KEY`)
with `AI_AGENT_MODEL` as an optional override. No agent constructs its own HTTP
client or reads model names directly.

The fine-tuned LoRA adapter is used in two places: the ranking node's
`VLLMLoRAClient` (ordering) and the PydanticAI advisors, whose model alias
defaults to `VLLM_MODEL` (`semester-lora`). `AI_AGENT_OUTPUT_MODE` selects the
structured-output strategy:

- `prompted` (default) — schema is embedded in the prompt and the response is
  parsed as JSON. Works with any vLLM-served LoRA, including servers without a
  tool-call parser.
- `tool` — PydanticAI output tool calls; requires `--enable-auto-tool-choice` and
  a matching `--tool-call-parser` on vLLM.
- `native` — provider-native structured output (`response_format`/guided JSON).

An unknown mode logs a warning and uses `prompted`.

## 8. Validation and tests

| Concern | Test |
| --- | --- |
| Typed structured output | `test_requirement_advisor_returns_validated_typed_output`, `test_evidence_review_output_type_is_validated` |
| Invalid model output | `test_invalid_structured_output_returns_none_without_raising` |
| Gap-fill / no invented constraints | `test_requirement_refinement_only_fills_gaps_and_rejects_invented_features` |
| Ranking cannot be reordered | `test_ranking_advisor_notes_cannot_add_products_or_reorder` |
| Research/retrieval skip | `test_deterministic_route_skips_research_and_retrieval`, `test_research_and_retrieval_run_when_reasoning_is_required` |
| Empty candidates | `test_empty_candidates_terminate_without_ranking` |
| Verification retry + bound | `test_failed_verification_retries_once_with_strict_rules_then_succeeds`, `test_verification_retries_are_bounded` |
| Timeout recovery | `test_stage_timeout_degrades_and_still_returns` |
| State preservation / checkpoint | `test_workflow_state_is_preserved_between_nodes`, `test_langgraph_checkpoint_is_written_per_run` |
| API / MCP compatibility | `test_api_recommend_uses_the_langgraph_engine`, `test_mcp_rank_tool_uses_the_langgraph_engine` |
| Live provider connectivity | `tests/test_ai_provider_integration.py` (opt-in) |

## 9. Measured comparison

`benchmarks/baseline_workflow.json` was captured from the custom orchestrator
immediately before this integration. `benchmarks/langgraph_workflow.json` is the
LangGraph run over the same four fixture queries, measured with
`scripts/benchmark_workflow.py`.

| Metric | Baseline | LangGraph |
| --- | --- | --- |
| nDCG@5 | 1.0 | 1.0 |
| MRR | 1.0 | 1.0 |
| Precision@1 / @3 / @5 | 1.0 | 1.0 |
| Constraint satisfaction | 1.0 | 1.0 |
| Avg latency | 2277.5 ms | 2396.2 ms |
| Verification passes (total) | n/a | 4 (one per query) |
| Agent execution failures | 0 | 0 |
| Model tokens / cost (benchmark) | 0 / $0 | 0 / $0 |

The benchmark ran without a reachable model server. Those zero token/cost values
are measured absence of calls, not an estimate; a provider-backed run will incur
the provider's own token usage.
