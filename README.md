# Agentic Web-Based Digital Product Recommendation System Using RAG and LoRA Fine-Tuning

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.143+-green.svg)](https://fastapi.tiangolo.com)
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
| **Existing intelligence** (`src/retrieval`, `src/recommendation`, `src/lora`, `src/optimization`) | BM25/vector retrieval, RRF, MMR, constraint filtering, composite scoring/explanations, LoRA training/inference, deterministic-first routing, caching, tool guard, guardrails, MCP. |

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
- **Webz cohort analytics**: corpus, product and market scoring over on-demand scans (`src/webz/`, `POST /api/webz/scan`).
- **Saved vault and history**: saved products and past recommendation runs, stored for the single local user.
- **AI Draft Studio**: generate product concepts from a brief using Google Gemini (`/api/draft/generate`) with a deterministic local fallback so it works offline.

---

## 🔓 No Accounts

There is no sign-up, sign-in, session, token, role or scope system, and no `/api/auth/*` route. Routes import `LOCAL_USER_ID` (`src/api/identity.py`, always `"local"`) instead of resolving a caller, so there is no user parameter to authenticate, authorize or validate.

- The saved list, Vault, history, App Store tracking and preference pairs are all stored under the constant `local` user id. There is no `data/users.json`.
- MCP tools over HTTP are ungated; `TOOL_SCOPES` is gone.
- Requests are throttled per client IP (`src/api/rate_limit.py`); the throttle helpers take only the request, not a user.
- `/api` responses are still `Cache-Control: no-store`, and the security headers and SSRF guard are unchanged.
- `AUTH_*`, `SMTP_*`, `SEED_DEV_USERS`, `OAUTH_STATE_FILE` and `USERS_DATA_FILE` are no longer read; delete them from an existing `.env`.

> **Deployment note:** with accounts gone, anyone who can reach the app can read and modify the saved data and trigger crawls and training. Run it on a trusted network, or put an authenticating proxy in front of it.

---

## 🖥️ Web App Surfaces

The FastAPI app serves the built React SPA (`frontend/dist`) at `/`, so one origin runs both the API and the UI. Every route is public.

| Route | Purpose |
| --- | --- |
| `/` | Discover: the evidence-grounded recommendation chat, chain runner, and shortlist |
| `/vault` | Saved products with live-web/catalog provenance |
| `/history` | Past discovery runs, replayable in the studio |
| `/radar` | Cross-market opportunity radar over App Store search phrases |
| `/create` | Draft a new catalog product from a brief (AI Draft Studio) |
| `/serve` | Customer evidence drafts: friction quotes, persona, and product fit |
| `/tuning` | Reranker improvement loop and LoRA training controls |
| `/producthunt` | Daily Product Hunt leaderboard with MCP/OSS flags |
| `/dashboard` | Isolated observability console (also built from `observability-dashboard/`) |

API groups: `/api/recommend`, `/api/products`, `/api/evaluate`, `/api/audit`, `/api/runs`, `/api/appstore/*`, `/api/webz/*`, `/api/mcp`. Interactive docs are at `/docs`.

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

## 🛠️ Quick Start

### 1. Installation

```bash
git clone https://github.com/mjohnraza/semester-project
cd semester-project

# Python dependencies
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
# optional real dense embeddings:
# pip install -e ".[embeddings]"
```

`pydantic-ai-slim[openai]>=1.0,<2` and `langgraph>=1.0,<2` are declared in `pyproject.toml`; the commands above install them. No lockfile is committed, so pip resolves current compatible versions.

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
| `AI_AGENT_ENABLED` | `false` | Master switch for the PydanticAI advisors. |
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
# Terminal 1: API server (serves the built React SPA at /)
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --reload

# Terminal 2: Frontend dev server (optional, for hot reload during development)
cd frontend && npm install && npm run dev

# Terminal 3: Observability dashboard dev server (optional, port 5174)
cd observability-dashboard && npm install && npm run dev
```

The dashboard dev server proxies `/api` to `http://127.0.0.1:8000` by default; set `VITE_API_TARGET` if the API runs elsewhere. In the built app, FastAPI serves the dashboard at `/dashboard`.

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
python -m pip install "transformers>=4.48,<5" "peft>=0.14,<1" "accelerate>=1.0,<2" "datasets>=2.17,<5"
python scripts/serve_lora_openai.py --host 127.0.0.1 --port 8001
```

Keep `datasets` below 5.0. `datasets` 5.x requires `huggingface-hub>=1.31`, which `transformers` 4.x rejects, and the mismatch surfaces as `ImportError: cannot import name 'BucketNotFoundError'`. The training endpoint reports that as HTTP 501 with the installed versions and the remediation.

It loads `BASE_LLM_MODEL` plus `LORA_ADAPTER_PATH` and serves them as `VLLM_MODEL` (`semester-lora` by default). The shim ignores tool calls, so keep `AI_AGENT_OUTPUT_MODE=prompted`.

CPU generation is far slower than GPU vLLM. Start the API with raised deadlines, or the ranking step times out:

```bash
AGENT_STEP_TIMEOUT_SECONDS=120 AGENT_TOTAL_TIMEOUT_SECONDS=300 AI_AGENT_TIMEOUT_SECONDS=120 VLLM_TIMEOUT_SECONDS=240 python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
```

Expect roughly 60–90 seconds per recommendation. This shim is for local development, not production; it has no batching, streaming, tool parsing, or GPU acceleration. If `torchvision` was built for a different torch version, uninstall it before importing Transformers.

### 3. CLI Usage

The project provides a rich CLI (`src/cli.py`) with multiple commands:

```bash
# Search / recommendation
python -m src.cli search "open source vector database under $50" --budget 50 --open-source --top-k 5

# Start web server
python -m src.cli serve --host 127.0.0.1 --port 8000 --reload

# Run benchmark evaluation
python -m src.cli evaluate --output benchmark_report.json

# Check LoRA training/inference readiness
python -m src.cli doctor

# Download base model (SmolLM2-135M-Instruct)
python -m src.cli download-base-model --target models/base/SmolLM2-135M-Instruct

# Train LoRA adapter
python -m src.cli train-lora

# List archived adapter versions
python -m src.cli list-adapter-versions

# Rollback to a previous adapter version
python -m src.cli rollback-adapter <version_name>

# Inspect audit telemetry
python -m src.cli audit --limit 20
```

### 4. Testing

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

Current suite status: **256 passed, 1 skipped** (offline, no model server).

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
- `tests/test_security.py`, `tests/test_rate_limit.py` — SSRF guard, security headers, and per-IP request throttles.
- `tests/test_appstore_*.py` — demand/difficulty scoring, tracked boards, store persistence, and the opportunity radar routes.
- `tests/test_retrieval*.py`, `tests/test_recommendation.py`, `tests/test_ranking_agent.py` — hybrid retrieval, constraint reranking, MMR, and Pareto profiles.
- `tests/test_lora.py`, `tests/test_lora_shim.py`, `tests/test_vllm_client.py` — adapter training/inference, the CPU OpenAI shim, and reranker fallbacks.
- `tests/test_api.py`, `tests/test_cli.py`, `tests/test_stores.py`, `tests/test_maintenance_and_export.py` — HTTP surfaces, CLI entry points, persistence, and run export.

---

## ⚙️ Configuration Reference

Key environment variables (from `.env.example`):

```bash
# Application
APP_ENV=development
DEBUG=true
PORT=8000
HOST=0.0.0.0

# Sentry (optional)
SENTRY_DSN=
SENTRY_ENVIRONMENT=development
SENTRY_TRACES_SAMPLE_RATE=1.0

# OpenTelemetry (optional)
OTEL_EXPORTER_OTLP_ENDPOINT=
OTEL_ENABLE_AUDIT_LOG=true
OTEL_AUDIT_LOG_FILE=audit_telemetry.log

# Web fetching
FIRECRAWL_API_KEY=
WEB_SEARCH_ENABLED=true
ALLOW_PRIVATE_URL_FETCH=false
EVIDENCE_LIVE_VERIFICATION=false

# Firebase (optional): Firestore REST mirror for saved customer profiles + evidence
FIREBASE_PROJECT_ID=
FIREBASE_API_KEY=
FIREBASE_CUSTOMER_COLLECTION=customer_profiles

# Qdrant (open source): ranks crawled friction sentences by similarity to the brief.
# Unset QDRANT_URL runs Qdrant in-process (:memory:), so no server is required.
QDRANT_ENABLED=true
QDRANT_URL=
QDRANT_API_KEY=
QDRANT_COLLECTION=customer_evidence_quotes

# Retrieval
EMBEDDING_BACKEND=auto
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2

# LoRA
BASE_LLM_MODEL=models/base/SmolLM2-135M-Instruct
LORA_ADAPTER_PATH=models/adapters/lora_recommender
LORA_TRAINING_ENABLED=false
LORA_ALLOW_MODEL_DOWNLOAD=false
LORA_DATASET_FILE=data/lora_train_dataset.jsonl

# vLLM
VLLM_BASE_URL=http://127.0.0.1:8001/v1
VLLM_MODEL=semester-lora
VLLM_API_KEY=
VLLM_TIMEOUT_SECONDS=45.0

# Cost controls
DETERMINISTIC_FIRST_ENABLED=true
MODEL_ROUTING_ENABLED=true
CACHE_ENABLED=true
AGENT_MAX_STEPS=8
AGENT_STEP_TIMEOUT_SECONDS=60.0
AGENT_TOTAL_TIMEOUT_SECONDS=120.0

# PydanticAI
AI_AGENT_ENABLED=false
AI_AGENT_MODEL=
AI_AGENT_OUTPUT_MODE=prompted
AI_AGENT_TIMEOUT_SECONDS=8.0
AI_AGENT_TOKEN_BUDGET=0
AI_AGENT_CACHE_ENABLED=true
AI_AGENT_CONNECT_TIMEOUT_SECONDS=1.0
AI_AGENT_PROBE_TIMEOUT_SECONDS=0.4
AI_AGENT_MAX_RETRIES=1
AI_AGENT_FAILURE_COOLDOWN_SECONDS=60.0

# LangGraph
LANGGRAPH_CHECKPOINTING=true
LANGGRAPH_CHECKPOINT_DB=data/workflow_runs.sqlite3
EVIDENCE_LEDGER_DB=data/evidence_ledger.sqlite3
AGENT_MAX_VERIFICATION_RETRIES=2

# Rate limits
RECOMMEND_RATE_LIMIT_PER_MINUTE=40
CRAWL_RATE_LIMIT_PER_MINUTE=10

# CORS
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000
```

---

## 🧩 Customer evidence: an agentic RAG loop on Qdrant

Asking the chat for a *customer profile* runs four steps, and nothing becomes a profile field without a quote behind it:

1. **Plan** — two rounds of queries are derived from the brief: the pain itself, plus a complaint query and first-person phrasings of it.
2. **Retrieve** — those queries run in parallel against two kinds of source. Web search (DuckDuckGo, or Firecrawl when `FIRECRAWL_API_KEY` is set) returns pages that are then crawled — up to eight across distinct domains, so one rate-limited host cannot eat the budget. Alongside it, the keyless first-person channels in `src/research/complaint_sources.py` return text written by the person in the situation: **Hacker News** comments (Algolia), **Stack Exchange** questions (freelancing, workplace) and **GitHub issues**.
3. **Index and retrieve again** — every friction sentence from every source is embedded with the project's own backend (`EMBEDDING_BACKEND` / `EMBEDDING_MODEL`: sentence-transformers, 384 dense dimensions for all-MiniLM-L6-v2, or the TF-IDF vectorizer fitted on the scan), stored in **Qdrant** in a collection named per dimension, and queried against the brief. If fewer than two passages are first-person, the agent *reformulates and runs a second round* instead of returning blog advice. The trace lists every round, its queries and its decision.
4. **Verify** — a source must mention the persona (`freelance designers`) before any of its sentences can be quoted, and its quotes must be about the problem, so a Stack Exchange question from an employee itemising their employer's invoices is dropped as a different customer. A sentence then has to pass four general rules: a prose shape (no code, template, fragment or heading), the writer's voice rather than a directive to the reader (`Treat it like any other invoice…`), the customer's situation rather than a product claim (`…resolves most late payments`, `all-in-one`), and two signals of friction — friction vocabulary plus the brief's problem word or the persona speaking in the first person. First-person passages are ranked first, second person next, and each source shows its quotes, whether they are the customer's own words, and how it was fetched. Read but unusable posts are counted in the trace, not listed as evidence. When the scan yields nothing usable the artifact says the fields are hypotheses instead of dressing them up as evidence.

### Qdrant setup ([qdrant.tech](https://qdrant.tech/), [llms.txt](https://qdrant.tech/llms.txt))

Qdrant is open source (Apache-2.0) and is used here as the vector store for those passages. Nothing is required to try it — the client runs Qdrant's own **local mode in-process** (`:memory:`) when `QDRANT_URL` is unset:

```bash
# 1. Self-hosted (no account): the same engine as a server
docker run -p 6333:6333 -v "$(pwd)/data/qdrant:/qdrant/storage" qdrant/qdrant
#    .env: QDRANT_URL=http://127.0.0.1:6333

# 2. Qdrant Cloud: install the qcloud CLI, log in once in a browser, let it
#    create the cluster and write QDRANT_URL + QDRANT_API_KEY into .env
curl -fsSL https://raw.githubusercontent.com/qdrant/qcloud-cli/main/install.sh | sh
qcloud auth login
qcloud cluster list
```

Signing up for Cloud needs a human; everything after it is scriptable. Check a key with `curl -H "api-key: $QDRANT_API_KEY" "$QDRANT_URL"`. The stack only needs the two variables: a collection (`customer_evidence_quotes_<dimension>`) is created on the first scan so switching embedders never mixes vector spaces, and points are keyed by a stable id so re-scanning the same sentence updates it instead of duplicating. If the cluster or the model is unavailable the draft still returns, reports `retrieval.vector_store = "lexical"` with `embedder: "none"`, and ranks by word overlap.

### What is open source here

| Component | Role | License |
| --- | --- | --- |
| This project | FastAPI + React recommendation app | MIT |
| [Qdrant](https://qdrant.tech/) | Vector search over crawled evidence | Apache-2.0 |
| FastAPI, Pydantic, uvicorn | API and models | MIT |
| LangGraph / OpenTelemetry | Workflow engine, tracing | MIT / Apache-2.0 |
| React, Vite | Front end | MIT |
| scikit-learn, rank-bm25, numpy | Retrieval scoring | BSD-3-Clause / BSD / BSD |
| sentence-transformers | Optional dense embeddings | Apache-2.0 |

**Not** open source, and optional: Firecrawl (crawl/search API), Firebase/Firestore (profile mirror), InsForge, Harness Router, Asymptote, Sentry. Each is gated behind its own environment variable and the app works without all of them — the guarded local HTTP fetcher replaces Firecrawl, and the JSON store in `data/` is the source of truth.

---

## 📡 API Reference

### Recommendation
- `POST /api/recommend` — Run the multi-agent recommendation workflow. `ranker` accepts `auto` (cost-aware routing), `deterministic` (never invokes the model) or `lora` (insists on the adapter and reports `lora-not-configured` / `lora-timeout` instead of silently falling back); the choice is part of the cache key, so switching it forces a fresh run.
- `GET /api/products` — List verified products (with optional `category` and `max_price` filters)
- `GET /api/products/{product_id}` — Get product details

### Saved / Vault / History
- `GET /api/saved` — List saved shortlist
- `POST /api/saved` — Bookmark a catalog product
- `DELETE /api/saved/{product_id}` — Remove from shortlist
- `GET /api/vault` — List Vault items
- `POST /api/vault` — Save product snapshot to Vault
- `DELETE /api/vault/{product_id}` — Remove from Vault
- `GET /api/history` — List search history
- `DELETE /api/history` — Clear history

### Crawl & Create
- `POST /api/crawl` — Crawl a public page, extract product, and index it
- `POST /api/products/create` — Create draft product from brief (AI Draft Studio)
- `POST /api/draft/generate` — Generate product concept from brief (uses Gemini or local fallback)

### Evaluation & Audit
- `GET /api/evaluate` — Run benchmark evaluation (Zero-shot vs RAG vs LoRA+RAG)
- `GET /api/audit` — Retrieve audit events (optional `trace_id` filter)
- `GET /api/runs/{trace_id}/export` — Download run as Markdown decision memo
- `GET /api/runs/compare?a=...&b=...` — Compare two runs

### LoRA
- `GET /api/lora/status` — Adapter artifacts and training readiness
- `POST /api/lora/train` — Trigger PEFT/QLoRA training

### MCP
- `POST /api/mcp` — JSON-RPC 2.0 endpoint (`initialize`, `tools/list`, `tools/call`)

### App Store
- `GET /api/appstore/apps` — Tracked apps
- `POST /api/appstore/apps` — Track a new app
- `GET /api/appstore/keywords` — Keyword boards
- `POST /api/appstore/keywords` — Add keyword to board
- `POST /api/appstore/check` — Run demand/difficulty check
- `GET /api/appstore/opportunities` — Cross-market opportunity radar

### Webz
- `POST /api/webz/scan` — On-demand cohort scan

### Health
- `GET /api/health` — Service health, capabilities, and telemetry status

---

## 📁 Project Structure

```
semester-project/
├── src/
│   ├── api/                    # FastAPI routes and app factory
│   │   ├── app.py              # Application with SPA serving, OTEL, Sentry
│   │   ├── routes.py           # All /api/* endpoints
│   │   ├── appstore_routes.py  # App Store intelligence endpoints
│   │   ├── rate_limit.py       # Per-IP sliding window throttle
│   │   └── identity.py         # LOCAL_USER_ID constant
│   ├── agents/                 # LangGraph workflow + PydanticAI agents
│   │   ├── graph.py            # StateGraph compilation & routing
│   │   ├── orchestrator.py     # AgenticWorkflowOrchestrator
│   │   ├── state.py            # Typed WorkflowState & AgentState
│   │   ├── ai_runtime.py       # PydanticAI advisors (requirement, research, ranking, evidence)
│   │   ├── contracts.py        # Typed agent output models
│   │   ├── requirement_analyzer.py
│   │   ├── web_researcher.py
│   │   ├── retrieval_agent.py
│   │   ├── ranking_agent.py
│   │   ├── verifier_agent.py
│   │   ├── persistence.py      # SQLite checkpoints + run storage
│   │   └── base.py             # Base agent class
│   ├── appstore/               # App Store market intelligence
│   │   ├── service.py          # Orchestration layer
│   │   ├── store.py            # SQLite persistence
│   │   ├── scoring.py          # Demand/difficulty algorithms
│   │   └── demand.py           # Apple search endpoint integration
│   ├── webz/                   # Webz cohort analytics
│   │   ├── corpus.py           # Review corpus management
│   │   ├── product.py          # Product-level scoring
│   │   ├── market.py           # Market-level scoring
│   │   ├── scoring.py          # Composite scoring
│   │   ├── store.py            # SQLite persistence
│   │   └── routes.py           # /api/webz/* endpoints
│   ├── retrieval/              # Hybrid RAG retrieval stack
│   │   ├── pipeline.py         # Orchestration: BM25 + dense → RRF → MMR
│   │   ├── hybrid_retriever.py # Main retriever class
│   │   ├── bm25_search.py      # Sparse BM25 index
│   │   ├── vector_store.py     # Dense embeddings (sentence-transformers or TF-IDF)
│   │   └── reranker.py         # Cross-encoder reranking
│   ├── recommendation/         # Scoring, explanations, Pareto studio
│   │   ├── engine.py           # Composite scoring + Pareto profiles
│   │   ├── explainer.py        # Pros/cons/evidence narratives
│   │   └── export.py           # Markdown export & run comparison
│   ├── optimization/           # Cost-control layers
│   │   ├── cache.py            # Response/retrieval/embedding/tool caches
│   │   ├── context.py          # Context window engineering
│   │   ├── deterministic.py    # DeterministicFirst router
│   │   ├── guardrails.py       # Step/total budgets, token caps
│   │   ├── model_router.py     # Model tier selection
│   │   └── tool_guard.py       # Loop/timeout guards for outbound calls
│   ├── lora/                   # LoRA fine-tuning & inference
│   │   ├── trainer.py          # PEFT/QLoRA training
│   │   ├── inference.py        # Local CPU/GPU inference
│   │   ├── vllm_client.py      # vLLM OpenAI-compatible client
│   │   ├── dataset.py          # Training data preparation
│   │   ├── evaluation.py       # Fixture benchmark (nDCG, MRR, Precision)
│   │   ├── versions.py         # Adapter versioning/rollback
│   │   └── bootstrap.py        # Base model download
│   ├── data/                   # Ingestion & catalog
│   │   ├── loader.py           # Seed catalog + persistence
│   │   ├── crawler.py          # Guarded HTTP + schema extraction
│   │   ├── preprocessor.py     # Text cleaning/normalization
│   │   ├── saved_store.py      # Saved/Vault/History persistence
│   │   └── persistence.py      # JSONL file stores
│   ├── evidence/               # Evidence ledger
│   │   └── ledger.py           # Claim verification tracking
│   ├── models/                 # Pydantic models
│   │   ├── product.py          # DigitalProduct, Pricing, Category
│   │   ├── query.py            # UserQuery (input schema)
│   │   ├── recommendation.py   # RecommendationResponse, RecommendationItem
│   │   ├── user_data.py        # Saved/Vault/History records
│   │   ├── preference.py       # Preference pairs & feedback
│   │   ├── evaluation.py       # Benchmark report models
│   │   └── telemetry.py        # Audit event models
│   ├── telemetry/              # OpenTelemetry & Sentry
│   │   ├── otel_audit.py       # Audit logger with trace IDs
│   │   └── sentry_setup.py     # Sentry initialization
│   ├── security/               # SSRF guard & URL validation
│   │   └── url_guard.py        # Private range blocking
│   ├── mcp/                    # Model Context Protocol server
│   │   ├── server.py           # JSON-RPC 2.0 over stdio/HTTP
│   │   └── client.py           # MCP client for testing
│   ├── evaluation/             # Benchmark harness
│   │   └── harness.py          # Comparative evaluation runner
│   ├── config.py               # Pydantic Settings (all env vars)
│   └── cli.py                  # Rich CLI entry point
├── frontend/                   # React 19 + TypeScript + Vite SPA
│   ├── src/
│   │   ├── pages/              # OpportunityRadar, Vault, History, Create, AppStore, Lab, Evaluate, Audit
│   │   ├── components/         # Reusable UI components
│   │   ├── services/           # API client
│   │   └── types/              # TypeScript interfaces
│   └── dist/                   # Built output (served by FastAPI)
├── data/                       # SQLite databases + JSONL stores
├── tests/                      # Pytest suite (256 tests)
├── scripts/                    # Utility scripts (audit_example, benchmark, serve_lora_openai)
├── benchmarks/                 # Baseline vs LangGraph metrics
├── docs/                       # Architecture documentation
├── pyproject.toml              # Project metadata & dependencies
├── .env.example                # Environment template
└── README.md
```

---

## ⚠️ Remaining limitations

- Checkpoints use LangGraph's in-process `MemorySaver`; they make a run inspectable and resumable while the process lives, but they are **not durable** across restarts. A durable saver is a configuration change, not implemented here.
- Verification retries only re-run when a **hard** evidence conflict exists (missing/invalid URL, name or price absent from the captured page); soft claims (freshness notes, model review concerns) are reported, not retried.
- The fixture benchmark is small and self-authored; it detects regressions, not real-world quality.
- If no model server is configured, PydanticAI agents are skipped by design; the deterministic path is fully functional and reports the fallback.
- On Windows without vLLM, the CPU shim (`scripts/serve_lora_openai.py`) is significantly slower and lacks batching/streaming/tool parsing.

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

Recommendation runs are persisted to `LANGGRAPH_CHECKPOINT_DB`; completed runs can be downloaded as a Markdown memo at `GET /api/runs/{trace_id}/export` and compared at `GET /api/runs/compare?a=...&b=...`. The evaluation dataset in `data/evaluation/queries.jsonl` is derived from catalog attributes (`catalog_derived_v1`), not human relevance labels; the harness reports that provenance with every result.