# Cost-Control Layers (`src/optimization/`)

Seven production cost layers wired into the agent workflow. Each is small,
optional, and auditable through response/audit fields (`deterministic`,
`cache_hit`, `model_tier`, `model_routing_reason`, `guardrails`). These are
debugging/audit fields; the public ranker contract lives in
`model_adapter_used`.

## What exists

- **Layer 1 — deterministic first**: `src/optimization/deterministic.py`
- **Layer 2 — model tiering**: `src/optimization/model_router.py`
- **Layer 3 — context engineering**: `src/optimization/context.py`
- **Layer 4 — tool-call optimization**: `src/optimization/tool_guard.py`
- **Layer 5 — async/parallel**: already in `src/retrieval/hybrid_retriever.py`,
  `src/agents/web_researcher.py`, `src/agents/verifier_agent.py`
- **Layer 6 — caching**: `src/optimization/cache.py`
- **Layer 7 — guardrails/early exit**: `src/optimization/guardrails.py` (budgets)
  and the LangGraph nodes in `src/agents/graph.py` (stage/deadline enforcement,
  early exit, bounded verification retries)

## Current shape of each layer

### Layer 1: deterministic first
Exact product-id lookups and structured catalog filters (after requirement
analysis) return catalog candidates directly and skip web research and model
reranking. The intent is to route *lookup/filter* queries, not build a broad
classifier. A deterministic path can still select `model_tier=small`; that
selects routing metadata, not a model call.

Current entry points:
- `DeterministicPlan.handled` plus `DeterministicPlan.reason`
- `state.deterministic_path`, `state.deterministic_reason`

Known limitations:
- Rule-based verb/good-terms heuristics are fragile on phrasing.
- It only trusts catalog constraints; it does not trust parsed intent.

### Layer 2: model tiering
Ranking picks a small/mid/large model alias from query complexity. Blank
aliases fall back to `VLLM_MODEL`, so the default behavior does not change.
Tiering is routing metadata; it does not itself imply a model was invoked.

Current entry points:
- `ModelDecision.tier`, `ModelDecision.model`, `ModelDecision.reason`
- `state.model_tier`, `state.model_routing_reason`

Current routing signals:
- number of constraints, query word count, eligible candidate count

Known limitations:
- No tier for the retrieval or requirement-analysis stage.
- Thresholds are mostly manually calibrated.
- Dedicated LoRA adapter per tier is not modeled.

### Layer 3: context engineering
Only surviving candidates and a bounded excerpt of evidence are carried
forward before ranking. Audit notes are capped.

Current entry points:
- `state.context_summary`
- `CONTEXT_MAX_EVIDENCE_ENTRIES`, `CONTEXT_MAX_EVIDENCE_CHARS`, `CONTEXT_MAX_NOTES`

Known limitations:
- Only truncation, not summarization.
- History from previous turns is not modeled here.
- `context_summary` is internal state, not surfaced in the response.

### Layer 4: tool-call optimization
Tool calls are cached, validated, and guarded against repeated identical calls.

Current entry points:
- `ToolCallGuard.run_sync` / `run_async`
- `RepeatedToolCallError`, `ToolOutputInvalidError`

Current guards:
- tool-result cache
- repeat-loop window + max repeats
- output validator

Known limitations:
- Loop detection counts key reuse, not semantic divergence (intentional for now).
- Validator is manual per call site.
- No input validation before dispatch.

### Layer 5: async/parallel
Independent operations are dispatched concurrently. This already happens for:

- BM25 + vector retrieval
- direct URL fetches
- live verification fetches

Known limitations:
- No shared result cache across stages is modeled beyond the existing caches.
- Streaming is not modeled.

### Layer 6: caching
Bounded TTL caches cover responses, retrieval results, query embeddings, and
tool results. Catalog reloads clear the pipeline caches.

Current caches:
- `response_cache`
- `retrieval_cache`
- `embedding_cache`
- `tool_cache`

Current support:
- `make_cache_key`, `clear_pipeline_caches`, cache stats

Known limitations:
- Invalidation is mostly global clears, not fine-grained per-product or
  per-crawled-page (intentional for now).
- No embargo window for external search results.
- Cache key serialization uses `default=str`, which is broad.

### Layer 7: guardrails and early exit
Workflow guardrails enforce a maximum stage count, per-stage timeout, and total
request timeout. Early exit is applied when there is nothing to rank/verify.

Current entry points:
- `WorkflowGuard`, `WorkflowLimitExceeded`, `WorkflowTimeout`
- `state.guardrail_notes`

Known limitations:
- No explicit confidence-based stopping beyond “nothing to rank/verify”.
- Thresholds are mostly manually calibrated.
- No escalation path.
