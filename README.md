# Agentic Web-Based Digital Product Recommendation System Using RAG and LoRA Fine-Tuning

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-green.svg)](https://fastapi.tiangolo.com)
[![LangGraph](https://img.shields.io/badge/LangGraph-workflow%20engine-1c3d5a.svg)](https://langchain-ai.github.io/langgraph/)
[![PydanticAI](https://img.shields.io/badge/PydanticAI-typed%20agents-e92063.svg)](https://ai.pydantic.dev/)
[![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-Audit%20Enabled-orange.svg)](https://opentelemetry.io/)
[![Sentry](https://img.shields.io/badge/Sentry-Monitored-darkred.svg)](https://sentry.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

## 📌 Project Overview

**A recommendation engine you can audit.** Every shortlist is retrieved from a verified catalog plus live vendor pages, checked against your budget and must-have features, and every claim carries a source URL, a verification method, and a confidence level — not an opaque chat answer.

**Who it's for:** students, indie developers, and small engineering teams choosing AI tools, SaaS platforms, developer tools, vector databases, APIs, or online courses. The target outcome is a defensible shortlist in about 10 minutes with zero unverified prices, instead of roughly 3 hours across affiliate listicles and stale pricing pages.

**Scope:** the constraint engine (monthly budget ceiling, free-tier/open-source requirement, mandatory features, preferred stack) is built and tested for technical catalog products — AI tools, developer tools, APIs/SDKs, vector databases, and SaaS platforms. Online courses and downloadable templates are crawled and recommended, but their constraints are softer because seat-based and per-download pricing is not modeled.

### How it's different from G2/Capterra and ChatGPT

- **vs. review directories (G2, Capterra):** those rankings are shaped by vendor placement and review volume. Here a ranking is reproducible: sparse BM25 and dense vector retrieval are fused with reciprocal rank fusion, then reranked on *your* budget and mandatory features, and per-stage counts stay available in retrieval diagnostics.
- **vs. ChatGPT + web search:** a chat answer cannot tell you which price it read, or when. Here prices and features come from the crawled vendor page, and anything unconfirmed is labelled — snippet-only evidence is downgraded to Low confidence and listed in `uncertain_claims` instead of being presented as verified.
- **vs. both:** the workflow is auditable end to end. Each recommendation reports its `source_url`, `evidence_links`, `verification_methods` (`catalog_record`, `captured_page`, `live_refetch`, `search_snippet`, or `record_only`), a confidence level, and a trace ID.

### How it works

1. **Grounded ingestion** — Firecrawl (or a guarded HTTP fetcher) plus Shopify/Amazon page parsers. A page with no usable product evidence raises `CrawlError`; nothing is fabricated.
2. **Hybrid retrieval** — query normalization and synonym expansion, concurrent BM25 + vector search, weighted RRF, name deduplication, relevance gate, constraint-aware reranking, and MMR diversity.
3. **LangGraph orchestration** — a typed `StateGraph` runs Requirement Analysis → Web Research → Retrieval → Ranking → Evidence Verification → Finalize, with conditional routing, retry budgets, checkpoints, and early exits.
4. **PydanticAI agents** — requirement analysis, research planning, ranking notes, and evidence review are typed PydanticAI agents with validated outputs. Retrieval and ranking order remain deterministic.
5. **Optional LoRA adapter** — an open-weight instruction adapter can replace the deterministic ranker for generation; when no adapter or vLLM endpoint is configured, ranking falls back to deterministic scoring and reports `model_adapter_used = "heuristic-only"` rather than claiming a model ran.

> **Benchmark honesty note:** the comparative evaluation is a **fixture-based regression benchmark**, not an independent study. Its queries and expected product IDs are authored by this project (`src/lora/evaluation.py`), so the nDCG@5, MRR, Precision@K, and hallucination figures measure changes against our own fixtures. They are useful for detecting regressions; they are not evidence of real-world superiority.

---

## 👥 Team Information
* **Muhammad John Raza** (23k0069) – Team Lead
* **Urooj Baloch** (23k0071) – Team Member
* **Zoha Ahmed** (23k23i2555) – Team Member

---

## 🏛️ System Architecture

```mermaid
flowchart TD
    User --> API[FastAPI Async Gateway]
    API --> Cache{Response cache hit?}
    Cache -->|yes| Response
    Cache -->|no| Graph[LangGraph StateGraph<br/>typed state + MemorySaver]
    API --> OTEL[OpenTelemetry Audit & Sentry]

    subgraph LangGraph Workflow
        Graph --> Req[1 requirements<br/>deterministic parser<br/>PydanticAI RequirementAdvisor]
        Req -->|deterministic lookup| Rank
        Req -->|needs discovery| Research[2 web_research<br/>guarded search/fetch<br/>PydanticAI ResearchAdvisor]
        Research --> Retrieval[3 retrieval<br/>BM25 + dense + RRF + MMR]
        Retrieval -->|candidates| Rank[4 ranking<br/>hard constraints + engine<br/>optional vLLM LoRA<br/>PydanticAI RankingAdvisor]
        Retrieval -->|none| Final
        Rank -->|items| Verify[5 verification<br/>deterministic evidence rules<br/>PydanticAI EvidenceAdvisor]
        Rank -->|none| Final
        Verify -->|passed| Final[6 finalize<br/>drop unsupported]
        Verify -->|failed + retryable<br/>bounded| Verify
    end

    subgraph Data & Models
        Catalog[Verified product catalog] --> Retrieval
        Adapters[LoRA adapter / vLLM] --> Rank
        Web[Live web + optional news] --> Research
    end

    Final --> Response[RecommendationResponse<br/>items + audit trace + guardrails]
    Response --> API
    Response --> AuditLog[OpenTelemetry audit log]
```

### Workflow responsibilities

| Component | Responsibility |
| --- | --- |
| **LangGraph** (`src/agents/graph.py`) | Execution engine: nodes, conditional routing, skip decisions, verification retry loop, bounded steps/deadlines, checkpointing, safe termination. |
| **PydanticAI** (`src/agents/ai_runtime.py`, `src/agents/contracts.py`) | Typed LLM agents: structured outputs, dependency injection, retries, output validation, centralized vLLM/OpenAI-compatible provider configuration. |
| **Existing intelligence** (`src/retrieval`, `src/recommendation`, `src/lora`, `src/optimization`) | BM25/vector retrieval, RRF, MMR, constraint filtering, composite scoring/explanations, LoRA/vLLM, deterministic-first routing, caching, tool guard, guardrails, MCP. |

The detailed node/state/routing reference is in [`docs/workflow-architecture.md`](docs/workflow-architecture.md).

---

## 🚀 Key Features
- **LangGraph is the execution engine**: `AgenticWorkflowOrchestrator.run_workflow` compiles and invokes a `StateGraph`; the old hand-written stage sequence is gone.
- **PydanticAI typed agents**: requirement refinement, research planning, ranking notes, and evidence review return validated Pydantic models. Failures degrade to deterministic behaviour with an audit note.
- **Deterministic intelligence preserved**: BM25 + dense retrieval, RRF, relevance gate, constraint reranking, MMR, recommendations engine, LoRA training/inference, and vLLM reranking are unchanged.
- **Auditable routing**: responses expose `guardrails.engine`, `completed_stages`, `stage_trace`, `verification_attempts`, `steps`, and notes.
- **MCP Server**: JSON-RPC 2.0 `initialize`, `tools/list`, `tools/call` over stdio (`python -m src.mcp`) and HTTP (`POST /api/mcp`), with `rank_recommendations` using the LangGraph workflow.
- **Evidence-Grounded Explanations**: every recommendation includes pros, cons, pricing breakdown, confidence scores, and source URLs.
- **OpenTelemetry / Sentry**: trace IDs, agent spans, and audit events remain wired through the workflow.
- **Fixture-based regression benchmark**: nDCG@5, MRR, Precision@K, constraint satisfaction, and grounding; queries and gold labels are self-authored.
- **Pareto decision studio**: `RecommendationResponse.pareto_frontier` carries four trade-off profiles — best overall, best value, most verified, and best open source — computed across price, evidence, openness, and feature coverage (`src/recommendation/engine.py`).
- **App Store intelligence**: tracked apps, keyword boards per storefront, demand/difficulty scoring from Apple's public search endpoint, and a cross-market opportunity radar (`src/appstore/`, `POST /api/appstore/opportunities`).
- **Webz cohort analytics**: user-scoped corpus, product and market scoring over on-demand scans (`src/webz/`, `POST /api/webz/scan`).
- **Saved vault and history**: per-user saved products and past recommendation runs, both scoped to the signed-in account.

---

## 🔐 Authentication

The app has exactly one identity path: its own **OAuth 2.0 Authorization Code + S256 PKCE** server with email/password accounts. Google and GitHub sign-in have been removed, and no external identity provider (or Auth0 tenant) is contacted.

| Capability | Endpoint |
| --- | --- |
| OIDC discovery | `GET /api/auth/.well-known/openid-configuration` |
| Provider list (local only) | `GET /api/auth/oauth/providers` |
| Authorization request + consent | `GET /oauth/authorize`, `POST /api/auth/oauth/authorize/decision` |
| Token exchange / refresh / password grant | `POST /api/auth/oauth/token` |
| Sign in | `POST /api/auth/login` |
| Register + 6-digit email verification | `POST /api/auth/register`, `/verify-email`, `/resend-verification` |
| Session identity / revoke | `GET /api/auth/me`, `POST /api/auth/oauth/revoke` |

- Access tokens are HS256 JWTs issued by `src/auth/oauth_server.py`; refresh tokens and revoked `jti`s are stored in SQLite (`src/auth/oauth_state.py`) so a restart cannot resurrect a revoked session.
- New accounts confirm a 6-digit email code before the first sign-in. Without SMTP configured (`SMTP_HOST`, `SMTP_USER`, ...) the code is returned in the API response for local development.
- RBAC scopes (`viewer` → `analyst` → `admin`) are enforced by `require_scopes` in `src/auth/dependencies.py`; every `/api` response is `Cache-Control: no-store`.
- The frontend keeps the session in `localStorage`, refreshes it against `/api/auth/oauth/token`, and registers a bearer-token accessor with the API client.
- No Google/GitHub/Auth0 environment variables are read. `GOOGLE_OAUTH_*`, `GITHUB_OAUTH_*` and `AUTH0_*` may be deleted from `.env` if an older copy still has them.

---

## 🖥️ Web App Surfaces

The FastAPI app serves the built React SPA (`frontend/dist`) at `/`, so one origin runs both the API and the UI.

| Route | Purpose | Required scope |
| --- | --- | --- |
| `/` | Opportunity radar: scan app categories across storefronts and rank phrase-market pairs | signed in |
| `/vault` | Saved products for the current account | `read:products` |
| `/history` | Past recommendation runs | `read:products` |
| `/catalog` | Verified product catalog with recommendation search | `read:products` |
| `/create` | Draft a new catalog product from a brief | `read:products` |
| `/appstore` | App Store intelligence: apps, keyword boards, checks, and market queries | `read:products` |
| `/admin-lab` | LoRA adapter status and training controls | `admin:lora` |
| `/evaluate` | Fixture benchmark and model comparison | `read:evaluate` |
| `/audit` | Audit log with trace IDs | `read:audit` |
| `/access` | Session and role details | signed in |
| `/login`, `/oauth/authorize`, `/oauth/callback` | Email sign-in, consent screen, PKCE token exchange | public |

API groups: `/api/recommend`, `/api/products`, `/api/evaluate`, `/api/audit`, `/api/runs`, `/api/appstore/*`, `/api/webz/*`, `/api/mcp`, and `/api/auth/*`. Interactive docs are at `/docs`.

---

## 🔎 Example: one auditable recommendation

Run the real workflow offline against the seed catalog (web search and live re-fetch disabled so the output is reproducible):

```bash
WEB_SEARCH_ENABLED=false EVIDENCE_LIVE_VERIFICATION=false python scripts/audit_example.py
```

Recorded output from this repository (2026-11-30):

```json
{
  "query": "open source vector database with metadata filtering under $50",
  "retrieval_count": 3,
  "model_adapter_used": "heuristic-fallback-vllm-error",
  "deterministic": false,
  "items": [
    {
      "rank": 1,
      "product": "ChromaDB",
      "score": 99.82,
      "pricing": { "model": "Open Source", "starting_price_usd_monthly": 0.0 },
      "source_url": "https://www.trychroma.com",
      "evidence_links": ["https://www.trychroma.com", "https://docs.trychroma.com"],
      "verification_methods": ["catalog_record"],
      "confidence_level": "High",
      "uncertain_claims": [],
      "novelty_note": "Recently indexed (today) — good candidate if you want current market coverage."
    }
  ]
}
```

Read it as an audit trail: `source_url` and `evidence_links` are the cited pages, `verification_methods: ["catalog_record"]` says the claim was checked against the verified catalog record, and `confidence_level` reflects that evidence. `model_adapter_used` reports the vLLM fallback honestly because no LoRA server was reachable during the run.

---

## 🧮 Cost-Control Layers

The workflow applies seven production cost controls, implemented primarily in `src/optimization/` with parallel execution wired into retrieval, web research, and verification. Responses expose `deterministic`, `cache_hit`, `model_tier`, `model_routing_reason`, and `guardrails` so routing decisions stay auditable.

1. **Deterministic first** — exact product IDs and structured catalog lookups/filters return catalog candidates directly, skip web research and retrieval, and never call a model (including the PydanticAI requirement advisor).
2. **Model tiering** — ranking picks a small/mid/large model alias from query complexity via `MODEL_TIER_SMALL`, `MODEL_TIER_MID`, `MODEL_TIER_LARGE` (blank falls back to `VLLM_MODEL`).
3. **Context engineering** — only surviving candidates and a bounded excerpt of provenance enter ranking; evidence and audit notes are capped by `CONTEXT_MAX_EVIDENCE_ENTRIES`, `CONTEXT_MAX_EVIDENCE_CHARS`, and `CONTEXT_MAX_NOTES`.
4. **Tool-call optimization** — web-search, URL-fetch, and live-verification calls are cached, validated, and loop-guarded by `TOOL_LOOP_WINDOW_SECONDS` and `TOOL_LOOP_MAX_REPEATS`.
5. **Async/parallel execution** — BM25 and vector retrieval run together; independent URL fetches and verification re-fetches run concurrently.
6. **Caching** — response, retrieval, query-embedding, and tool-result caches with bounded TTLs; catalog reloads clear all pipeline caches.
7. **Guardrails and early exit** — LangGraph enforces `AGENT_MAX_STEPS`, per-stage `AGENT_STEP_TIMEOUT_SECONDS`, and the total `AGENT_TOTAL_TIMEOUT_SECONDS`; empty candidates terminate at `finalize`; verification retries are bounded by `AGENT_MAX_VERIFICATION_RETRIES`.

PydanticAI adds two more safeguards: a short **connectivity probe** (`AI_AGENT_PROBE_TIMEOUT_SECONDS`) and a **failure cooldown** (`AI_AGENT_FAILURE_COOLDOWN_SECONDS`) so an absent vLLM costs one bounded probe instead of seconds on every stage.

---

## 🛠️ Quick Start with `uv`

### 1. Installation

```bash
git clone <this-repository>
cd "ai eng project"

uv venv
uv pip install -e ".[dev]"
# optional real dense embeddings:
# uv pip install -e ".[embeddings]"
```

`pydantic-ai-slim[openai]>=1.0,<2` and `langgraph>=1.0,<2` are declared in `pyproject.toml`; the commands above install them. No lockfile is committed, so `uv` resolves current compatible versions.

Copy the environment template and adjust it:

```bash
cp .env.example .env
```

### 2. Model / provider configuration

The PydanticAI agents use the **existing vLLM OpenAI-compatible endpoint**, so there is one place to configure models:

| Variable | Default | Meaning |
| --- | --- | --- |
| `VLLM_BASE_URL` | `http://127.0.0.1:8001/v1` | OpenAI-compatible base URL (vLLM on its own port; not the FastAPI port). |
| `VLLM_MODEL` | `semester-lora` | Served model alias used by the LoRA reranker and by default by PydanticAI. |
| `VLLM_API_KEY` | empty | Optional bearer token for the vLLM server. |
| `AI_AGENT_ENABLED` | `true` | Master switch for the PydanticAI advisors. |
| `AI_AGENT_MODEL` | empty | Overrides `VLLM_MODEL` for PydanticAI only. |
| `AI_AGENT_OUTPUT_MODE` | `prompted` | Structured-output mode. `prompted` works with any vLLM LoRA (no tool parser); `tool` requires `--enable-auto-tool-choice`; `native` requires `response_format` support. |
| `AI_AGENT_TOKEN_BUDGET` | `0` | Per-request token cap; `0` disables it. |
| `AI_AGENT_CACHE_ENABLED` | `true` | Cache advisor results by prompt/model. |
| `LANGGRAPH_CHECKPOINT_DB` | `data/workflow_runs.sqlite3` | SQLite checkpoints and persisted runs. |
| `AI_AGENT_TIMEOUT_SECONDS` | `8` | Per-call model timeout. |
| `AI_AGENT_CONNECT_TIMEOUT_SECONDS` | `1` | TCP connect timeout for the provider HTTP client. |
| `AI_AGENT_PROBE_TIMEOUT_SECONDS` | `0.4` | Reachability probe before the first model call. |
| `AI_AGENT_MAX_RETRIES` | `1` | Structured-output validation retries. |
| `AI_AGENT_FAILURE_COOLDOWN_SECONDS` | `60` | Skip model calls after a provider failure. |
| `LANGGRAPH_CHECKPOINTING` | `true` | Keep an in-process `MemorySaver` checkpoint per trace. |
| `AGENT_MAX_VERIFICATION_RETRIES` | `2` | Extra strict verification passes after the first. |

With no vLLM server at `VLLM_BASE_URL`, the workflow still runs: advisors are skipped after one bounded probe, ranking uses the deterministic engine, and `guardrails.notes` / logs say why.

Start the API and frontend:

```bash
uv run uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --reload
# in another terminal
cd frontend && npm install && npm run dev
```

To use the fine-tuned LoRA adapter in the LangGraph workflow, serve it with vLLM on its own port and make the adapter the model alias:

```bash
vllm serve <base-model> --host 127.0.0.1 --port 8001 \
  --enable-lora \
  --lora-modules semester-lora=/path/to/models/adapters/lora_recommender
```

```bash
VLLM_BASE_URL=http://127.0.0.1:8001/v1
VLLM_MODEL=semester-lora
AI_AGENT_OUTPUT_MODE=prompted
```

The ranking node already uses that adapter for ordering through `VLLMLoRAClient`; the agent nodes use it too because `AI_AGENT_MODEL` defaults to `VLLM_MODEL`. `prompted` needs no tool parser, which is what a plain LoRA vLLM server usually lacks. Only add `--enable-auto-tool-choice --tool-call-parser <parser>` and set `AI_AGENT_OUTPUT_MODE=tool` if you prefer tool-call output. Do not point `VLLM_BASE_URL` at port 8000 (the FastAPI app).

#### Windows without vLLM (CPU shim)

vLLM does not run natively on Windows. If the local SmolLM2 adapter and CPU PyTorch are available, `scripts/serve_lora_openai.py` exposes the same `/v1/chat/completions` contract on port 8001:

```bash
python -m pip install "transformers>=4.48,<5" "peft>=0.14,<1" "accelerate>=1.0,<2"
python scripts/serve_lora_openai.py --host 127.0.0.1 --port 8001
```

It loads `BASE_LLM_MODEL` plus `LORA_ADAPTER_PATH` and serves them as `VLLM_MODEL` (`semester-lora` by default). The shim ignores tool calls, so keep `AI_AGENT_OUTPUT_MODE=prompted`.

CPU generation is far slower than GPU vLLM. Start the API with raised deadlines, or the ranking step times out:

```bash
AGENT_STEP_TIMEOUT_SECONDS=120 AGENT_TOTAL_TIMEOUT_SECONDS=300 AI_AGENT_TIMEOUT_SECONDS=120 VLLM_TIMEOUT_SECONDS=240 SEED_DEV_USERS=true python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
```

Expect roughly 60–90 seconds per recommendation. This shim is for local development, not production; it has no batching, streaming, tool parsing, or GPU acceleration. If `torchvision` was built for a different torch version, uninstall it before importing Transformers.


### 3. Testing

```bash
# Full deterministic suite (PydanticAI is disabled; no network or model server needed)
python -m pytest tests/ -q

# Optional live provider connectivity check (real model call)
RUN_AI_AGENT_INTEGRATION=1 \
AI_INTEGRATION_BASE_URL=http://127.0.0.1:8001/v1 \
AI_INTEGRATION_MODEL=semester-lora \
python -m pytest tests/test_ai_provider_integration.py -q
```

Type-check and build the frontend with `cd frontend && npm run build`.

Current suite status: **190 passed, 1 skipped** (offline, no model server).

Workflow metrics compared with the preserved pre-LangGraph baseline:

```bash
python scripts/benchmark_workflow.py
```

The script reads `benchmarks/baseline_workflow.json` and writes `benchmarks/langgraph_workflow.json`. Measured on the four fixture queries (2026-11-30):

| Metric | Custom orchestrator (baseline) | LangGraph workflow |
| --- | --- | --- |
| nDCG@5 | 1.0 | 1.0 |
| MRR | 1.0 | 1.0 |
| Precision@5 | 1.0 | 1.0 |
| Constraint satisfaction | 1.0 | 1.0 |
| Avg latency | 2277.5 ms | 2396.2 ms |

No model server was reachable during either run, so the language-model token count and estimated cost for this benchmark are **0**; the latency delta is the one-time provider probe plus graph overhead, not model inference.

---

## 🧪 Test coverage of the integration

- `tests/test_pydantic_agents.py` — typed outputs, gap-fill rules, invented-feature rejection, advisor failures, evidence-review constraints.
- `tests/test_langgraph_workflow.py` — every node, deterministic research/retrieval skips, empty-candidate termination, verification retry budgets, strict evidence filtering, stage timeouts, state preservation, checkpoints, API and MCP integration.
- `tests/test_ai_provider_integration.py` — real provider connectivity (opt-in only).
- `tests/test_auth.py`, `tests/test_security.py`, `tests/test_rate_limit.py` — PKCE flow and replay protection, email verification, RBAC scopes, revocation, security headers, and throttles. Only the built-in provider is expected; no external SSO branch is advertised.
- `tests/test_appstore_*.py` — demand/difficulty scoring, tracked boards, store persistence, and the opportunity radar routes.
- `tests/test_retrieval*.py`, `tests/test_recommendation.py`, `tests/test_ranking_agent.py` — hybrid retrieval, constraint reranking, MMR, and Pareto profiles.
- `tests/test_lora.py`, `tests/test_lora_shim.py`, `tests/test_vllm_client.py` — adapter training/inference, the CPU OpenAI shim, and reranker fallbacks.
- `tests/test_api.py`, `tests/test_cli.py`, `tests/test_stores.py`, `tests/test_maintenance_and_export.py` — HTTP surfaces, CLI entry points, persistence, and run export.

---

## ⚠️ Remaining limitations

- Checkpoints use LangGraph's in-process `MemorySaver`; they make a run inspectable and resumable while the process lives, but they are **not durable** across restarts. A durable saver is a configuration change, not implemented here.
- Verification retries only re-run when a **hard** evidence conflict exists (missing/invalid URL, name or price absent from the captured page); soft claims (freshness notes, model review concerns) are reported, not retried.
- The fixture benchmark is small and self-authored; it detects regressions, not real-world quality.
- If no model server is configured, PydanticAI agents are skipped by design; the deterministic path is fully functional and reports the fallback.

---

## 📄 License

MIT

## Evaluation, audit, and maintenance

| Task | Command |
| --- | --- |
| Validate the evaluation set | `python scripts/evaluate.py` |
| Run the workflow evaluation | `python scripts/evaluate.py --run --limit 40` |
| Re-fetch queued evidence claims | `python scripts/verify_evidence.py --limit 10` |
| Check stale catalog sources | `python scripts/refresh_catalog.py --limit 10` |

Recommendation runs are persisted to `LANGGRAPH_CHECKPOINT_DB`; completed runs can be downloaded as a Markdown memo at `GET /api/runs/{trace_id}/export` and compared at `GET /api/runs/compare?a=...&b=...` (both require `read:products`). The evaluation dataset in `data/evaluation/queries.jsonl` is derived from catalog attributes (`catalog_derived_v1`), not human relevance labels; the harness reports that provenance with every result.
