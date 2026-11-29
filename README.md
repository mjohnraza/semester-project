# Agentic Web-Based Digital Product Recommendation System Using RAG and LoRA Fine-Tuning

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-green.svg)](https://fastapi.tiangolo.com)
[![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-Audit%20Enabled-orange.svg)](https://opentelemetry.io/)
[![Sentry](https://img.shields.io/badge/Sentry-Monitored-darkred.svg)](https://sentry.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

## 📌 Project Overview
The **Agentic Web-Based Digital Product Recommendation System** is an intelligent, multi-agent platform designed to discover, evaluate, compare, and recommend digital products (AI tools, SaaS platforms, developer tools, vector databases, APIs, and online courses) according to users' specific requirements, budgets, tech stacks, and constraints.

The system combines:
1. **Web Data Collection**: Extracted from public sources with Firecrawl, or a guarded HTTP fetcher when Firecrawl is not configured. Crawls are SSRF-checked and refused rather than replaced with synthetic records.
2. **Hybrid RAG Retrieval**: BM25 keyword matching fused with vector cosine similarity via reciprocal rank fusion. Real dense sentence embeddings are used when `sentence-transformers` is installed (`uv pip install -e ".[embeddings]"`); otherwise lexical TF-IDF vectors are used and reported as such.
3. **Multi-Agent Orchestration**: Specialized agents for Requirement Analysis, Live Web Research, Candidate Retrieval, Multi-factor Ranking, and Evidence Verification.
4. **LoRA/QLoRA Fine-Tuning Pipeline**: Tailored for open-weight instruction LLMs (e.g., LLaMA-3, Mistral) to deliver consistent rankings and grounded, structured explanations without hallucinations.
5. **Production Observability**: Built-in Sentry error tracking and OpenTelemetry audit tracing for end-to-end provenance and compliance.
6. **Modern Web UI & FastAPI**: Interactive dashboard, agent stage panel, audit explorer, and a measured comparative benchmark view.

---

## 👥 Team Information
* **Muhammad John Raza** (23k0069) – Team Lead
* **Urooj Baloch** (23k0071) – Team Member
* **Zoha Ahmed** (23k23i2555) – Team Member

---

## 🏛️ System Architecture

```mermaid
flowchart TD
    User([User Query / Constraints]) --> API[FastAPI Async Gateway]
    API --> OTEL[OpenTelemetry Audit & Sentry Tracer]
    OTEL --> Orchestrator[Agentic Workflow Orchestrator]

    subgraph Agentic Collective
        Orchestrator --> ReqAgent[1. Requirement Analysis Agent]
        ReqAgent --> WebAgent[2. Web Research Agent (Firecrawl / guarded HTTP)]
        WebAgent --> RetAgent[3. Hybrid Retrieval Agent (BM25 + Semantic Vector)]
        RetAgent --> RankAgent[4. Product Ranking Agent (Multi-factor & LoRA Adapter)]
        RankAgent --> VerifAgent[5. Evidence Verification Agent]
    end

    subgraph Data & Models
        Seed[(Verified Product Repository)] --> RetAgent
        Adapters[(LoRA Fine-Tuned Weights)] --> RankAgent
        Web[(Live Web / MCP transport)] --> WebAgent
    end

    VerifAgent --> RecResponse[Ranked Recommendations with Verified Source Links]
    RecResponse --> UI[Modern Interactive Dashboard / REST API]
    RecResponse --> AuditLog[(OpenTelemetry Audit Trace Log)]
```

---

## 🚀 Key Features
- **Deterministic & Async Performance**: Powered by Python 3.11+, `uv`, and FastAPI async pipelines.
- **MCP Server**: JSON-RPC 2.0 `initialize`, `tools/list`, `tools/call` over stdio (`python -m src.mcp`) and HTTP (`POST /api/mcp`), exposing `search_products`, `crawl_product_page`, `rank_recommendations`, `verify_product_claims`, and `get_audit_telemetry`.
- **Hybrid Search Engine**: BM25 token-level matching plus vector cosine similarity, RRF fusion, a stopword-aware relevance gate, and a deterministic constraint reranker. A cross-encoder model is not installed; no cross-encoder reranking is claimed.
- **Evidence-Grounded Explanations**: Every recommendation includes pros, cons, pricing breakdown, confidence scores, and source URLs.
- **OpenTelemetry Audit Logs**: Tracks trace IDs, span IDs, agent stages, and audit actions for total traceability.
- **Sentry Integration**: Continuous error diagnostics and performance metrics.
- **Comprehensive Benchmarks**: Includes evaluation scripts testing nDCG@5, MRR, Precision@K, and constraint satisfaction across Zero-shot, RAG, and LoRA variants.

---

## 🧮 Cost-Control Layers

The workflow applies seven production cost controls, implemented under `src/optimization/`. Responses now expose `deterministic`, `cache_hit`, `model_tier`, `model_routing_reason`, and `guardrails` so routing decisions stay auditable.

1. **Deterministic first** — exact product IDs and structured catalog lookups/filters bypass web research and model reranking when `DETERMINISTIC_FIRST_ENABLED=true`.
2. **Model tiering** — ranking selects a small/mid/large model alias from query complexity via `MODEL_TIER_SMALL`, `MODEL_TIER_MID`, `MODEL_TIER_LARGE` (blank falls back to `VLLM_MODEL`).
3. **Context engineering** — only surviving candidates and provenance enter ranking; evidence and audit notes are bounded by `CONTEXT_MAX_EVIDENCE_ENTRIES` and `CONTEXT_MAX_NOTES`.
4. **Tool-call optimization** — web-search, URL-fetch, and live-verification calls are cached, validated, and loop-guarded by `TOOL_LOOP_WINDOW_SECONDS` and `TOOL_LOOP_MAX_REPEATS`.
5. **Async/parallel execution** — BM25 and vector retrieval run together; independent URL fetches and verification re-fetches run concurrently.
6. **Caching** — response, retrieval, query-embedding, and tool-result caches with bounded TTLs (`RESPONSE_CACHE_TTL_SECONDS`, `RETRIEVAL_CACHE_TTL_SECONDS`, `TOOL_CACHE_TTL_SECONDS`, `EMBEDDING_CACHE_MAX_ENTRIES`). Catalog reloads clear all pipeline caches.
7. **Guardrails and early exit** — maximum stage count, per-stage and total timeouts, and early exit when retrieval yields nothing via `AGENT_MAX_STEPS`, `AGENT_STEP_TIMEOUT_SECONDS`, and `AGENT_TOTAL_TIMEOUT_SECONDS`.

New cost-control settings are added under `src/config.py` and examples in `.env.example`:

- `DETERMINISTIC_FIRST_ENABLED` — enable catalog-only routing for lookups and filters.
- `MODEL_TIER_SMALL` / `MODEL_TIER_MID` / `MODEL_TIER_LARGE` — per-tier model aliases (blank == `VLLM_MODEL`).
- `CACHE_ENABLED` / `RESPONSE_CACHE_TTL_SECONDS` / `RESPONSE_CACHE_MAX_ENTRIES`
- `RETRIEVAL_CACHE_TTL_SECONDS` / `RETRIEVAL_CACHE_MAX_ENTRIES`
- `EMBEDDING_CACHE_MAX_ENTRIES`
- `TOOL_CACHE_TTL_SECONDS` / `TOOL_CACHE_MAX_ENTRIES` / `TOOL_LOOP_WINDOW_SECONDS` / `TOOL_LOOP_MAX_REPEATS`
- `AGENT_MAX_STEPS` / `AGENT_STEP_TIMEOUT_SECONDS` / `AGENT_TOTAL_TIMEOUT_SECONDS`
- `CONTEXT_MAX_EVIDENCE_ENTRIES` / `CONTEXT_MAX_EVIDENCE_CHARS` / `CONTEXT_MAX_NOTES`

New or updated source modules:

- `src/optimization/` — caching, deterministic routing, model-tier router, context compaction, tool-guard, and workflow guardrails.
- `src/optimization/cache.py` — bounded TTL caches with `response_cache`, `retrieval_cache`, `embedding_cache`, `tool_cache`, invalidation on catalog reload, and `clear_pipeline_caches()`.
- `src/optimization/deterministic.py` — exact-ID lookups and structured catalog filters that skip search and model calls.
- `src/optimization/model_router.py` — explicit small/mid/large model selection per request.
- `src/optimization/context.py` — context compaction that keeps only surviving candidates and bounded evidence excerpts.
- `src/optimization/tool_guard.py` — cache, output validation, and repeat-loop guards for tool calls.
- `src/optimization/guardrails.py` — step-count, per-stage and total-timeout limits with early exit.
- `src/agents/orchestrator.py` — deterministic fast path, context compaction, caching, and guardrails wired into the workflow.
- `src/agents/ranking_agent.py` — model-tier routing, deterministic skip of the model, and tier-informed ranking result.
- `src/agents/web_researcher.py` — guarded, cached, parallel direct-URL fetches and guarded web search.
- `src/agents/verifier_agent.py` — parallel, guarded live verification calls.
- `src/retrieval/hybrid_retriever.py` — concurrent BM25 + vector retrieval and retrieval cache.
- `src/retrieval/vector_store.py` — query-embedding cache with corpus-aware keys.
- `src/lora/vllm_client.py` — optional `model_name` parameter on rerank.
- `src/agents/state.py`, `src/models/recommendation.py` — new cost-control diagnostics fields.
- `src/config.py` — new cost-control settings.
- `tests/test_optimization.py` — new tests for routing, tiering, caching, tools guards, and guardrail limits.
- `.env.example` — examples for the new settings.
- `README.md` — documented cost-control layers.

---

## 🛠️ Quick Start with `uv`

### 1. Installation
Ensure you have [`uv`](https://docs.astral.sh/uv/) installed:
```bash
# Clone the repository
git clone https://github.com/mjohnraza/semester-project.git
cd semester-project

# Create a virtual environment and install dependencies
uv venv --python 3.11
# Activate environment:
# On Windows:
.venv\Scripts\activate
# On Linux/macOS:
source .venv/bin/activate

# Install the project and dependencies
uv pip install -e ".[dev]"
```

### 2. Environment Configuration
Copy `.env.example` to `.env` and set your desired keys (optional defaults are provided for offline development):
```bash
cp .env.example .env
```

### 3. Run the Web Application
```bash
recommender serve --port 8000
# or directly via uvicorn:
uvicorn src.api.app:app --reload --host 0.0.0.0 --port 8000
```
Open your browser at `http://localhost:8000` to explore the recommendation dashboard.

**Google sign-in (Auth0) requires the exact page origin.** Auth0 matches `redirect_uri` byte-for-byte against the application's *Allowed Callback URLs*, and `localhost` and `127.0.0.1` are different origins. The SPA sends `window.location.origin` by default, so `http://127.0.0.1:8000` fails with *“Callback URL mismatch”* unless it is registered.

In Auth0 → Applications → your SPA → Settings, register every origin you open:

| Setting | Example values |
| --- | --- |
| Allowed Callback URLs | `http://localhost:8000, http://127.0.0.1:8000, http://localhost:5173, http://127.0.0.1:5173` |
| Allowed Logout URLs | same list |
| Allowed Web Origins | same list |

Alternatively set `VITE_AUTH0_REDIRECT_URI` in `frontend/.env` to one registered URL (for example `http://localhost:8000`) and rebuild the SPA with `npm run build`.

### 3a. Train the LoRA / QLoRA adapter (optional, real PEFT training)

The trainer performs genuine fine-tuning: it loads a causal-LM base model, tokenizes the
instruction JSONL, applies a PEFT `LoraConfig`, runs a Transformers `Trainer` with an
evaluation split, and saves real adapter weights. It never fabricates metrics.

```bash
# Optional training stack (torch, transformers, peft, datasets, accelerate)
uv pip install -e ".[lora]"

# QLoRA 4-bit additionally needs CUDA + bitsandbytes:
#   uv pip install bitsandbytes
```

Configuration in `.env`:

```dotenv
LORA_TRAINING_ENABLED=true
# Point at a local model directory, or enable a Hugging Face download:
LORA_TRAINING_MODEL="Qwen/Qwen2.5-0.5B-Instruct"
LORA_ALLOW_MODEL_DOWNLOAD=true
LORA_DATASET_FILE="data/lora_train_dataset.jsonl"
# The curated starter dataset is tiny; a few dozen epochs are often needed
# before the adapter reliably emits JSON rankings.
LORA_TRAIN_EPOCHS=20
```

Download a small CPU-friendly base model (required for adapter inference; the
base model is intentionally not committed). SmolLM2-135M-Instruct (~270 MB):
```bash
mkdir -p models/base/SmolLM2-135M-Instruct
cd models/base/SmolLM2-135M-Instruct
for f in config.json model.safetensors tokenizer.json tokenizer_config.json generation_config.json special_tokens_map.json; do
  curl -fL -o "$f" "https://www.modelscope.cn/api/v1/models/HuggingFaceTB/SmolLM2-135M-Instruct/repo?Revision=master&FilePath=$f"
done
cd ../../..
```
Then point training at it:
```dotenv
LORA_TRAINING_MODEL="models/base/SmolLM2-135M-Instruct"
LORA_ALLOW_MODEL_DOWNLOAD=false
```
`GET /api/lora/status` only reports `adapter_loaded: true` when both the adapter
weights and this base model directory exist; otherwise it reports
`base_model_available: false` and the LoRA arm falls back to RAG. Train with
`recommender train-lora` or `POST /api/lora/train` (admin scope).

Check the local setup before training:
```bash
recommender doctor
recommender download-base-model
```

Adapter snapshots are archived under `models/adapters/archive/` before each new
training run; restore one with `recommender rollback-adapter <version>`.

The base model (SmolLM2-135M-Instruct) is distributed by Hugging Face under
its own license. Keep its license terms and any required attribution when
redistributing or deploying this project; model weights are intentionally not
committed to this repository.

Then run training from the CLI or the admin Lab:

```bash
recommender train-lora
# or: POST /api/lora/train with an admin token carrying admin:lora
```

Real measured losses, device, quantization mode, sample counts, and the adapter file list
are written to `models/adapters/lora_recommender/training_manifest.json` alongside the PEFT
`adapter_config.json` and `adapter_model.safetensors`. `GET /api/lora/status` only reports
`adapter_loaded: true` when both the PEFT config and an adapter weight file exist.

If the ML stack, base model, or dataset is unavailable, `POST /api/lora/train` returns
HTTP 501 with the exact blocker and remediation instead of reporting a fake successful run.
Training uses `LORA_TRAINING_MODEL` when set, otherwise `BASE_LLM_MODEL` (the 8B Llama
model is gated and too large for CPU fine-tuning; use a small model for local runs).

### 3b. Serve the fine-tuned LoRA adapter with vLLM (optional)
vLLM hosts the adapter behind an OpenAI-compatible API on its own port, `8001`. The FastAPI app keeps `PORT` (`8000`); never point `VLLM_BASE_URL` at the app port or ranking requests hit the SPA instead of the model.
```bash
vllm serve unsloth/Qwen2.5-3B-Instruct --host 127.0.0.1 --port 8001 \
  --enable-lora --max-loras 1 --max-lora-rank 16 \
  --lora-modules semester-lora=/path/to/lora_recommender
```
Then set `VLLM_BASE_URL="http://127.0.0.1:8001/v1"` (default), `VLLM_MODEL="semester-lora"`, and `VLLM_API_KEY` if the server was started with `--api-key`. If vLLM listens somewhere else (another port or a tunnel URL), change only `VLLM_BASE_URL`; nothing else hard-codes 8001.

The API port comes from `PORT` (used by `recommender serve` and `.env`). For the Vite dev server, set `VITE_API_TARGET="http://127.0.0.1:<port>"` in `frontend/.env` when the API is not on 8000.

`POST /api/recommend` reports which ranker produced the order in `model_adapter_used`:
- `semester-lora` — the vLLM adapter answered.
- `heuristic-only` — vLLM is not configured, so deterministic scoring is used.
- `heuristic-fallback-vllm-error` — the service was unreachable or returned invalid JSON.

Mandatory constraints (category, budget, license, required features) are applied locally before any candidate reaches the model; prices, licenses, evidence links, and explanations still come from the verified product records.

### 4. Run CLI Queries
```bash
recommender search "Need an open-source vector database for Python with metadata filtering" --budget 0
```

### 5. Run Evaluation Benchmarks
```bash
recommender evaluate
```

The benchmark is measured on every run, not pre-baked:

- **No-retrieval baseline** — catalog products ordered by stored popularity (a deterministic
  zero-shot proxy; no LLM is called).
- **Hybrid RAG** — the production retriever plus constraint reranker.
- **LoRA + RAG** — the same retrieval, then the trained adapter when real weight files exist;
  without an adapter the arm mirrors RAG and the report says so.

All arms run under the same hard constraints, latency is timed per arm, precision divides by the
items actually returned, and the report includes the definition of every metric. The four-query
test set is a smoke benchmark, not a research dataset.

### 5a. MCP server
```bash
# stdio transport (for an MCP client process)
python -m src.mcp

# HTTP transport (JSON-RPC 2.0, authenticated)
curl -X POST http://127.0.0.1:8000/api/mcp \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

### 5b. Local accounts and security defaults

Scope-labelled endpoints require authentication (`AUTH_ENFORCE_ALL=true` by default). Known-password
development accounts are **not** created unless both `APP_ENV=development` and `SEED_DEV_USERS=true`
are set; otherwise register an account on the login page. Outbound crawls reject loopback, private,
link-local and non-http(s) targets on every redirect (`ALLOW_PRIVATE_URL_FETCH=true` exists only for a
local lab). Audit events hash e-mail addresses, mask credentials, rotate by size, and can be read back
by trace id after a restart.

### 6. Run Test Suite
```bash
pytest
```

---

## 📁 Repository Structure
```
semester-project/
├── .agent/skills/                      # Antigravity agent skills definitions
│   ├── digital-product-researcher/
│   ├── rag-hybrid-retriever/
│   ├── lora-recommender-evaluator/
│   └── audit-telemetry-inspector/
├── data/
│   └── seed_products.json              # Verified 16-product repository with provenance
├── src/
│   ├── agents/                         # Multi-agent collective (Analysis, Research, Retrieval, Ranking, Verifier)
│   ├── api/                            # FastAPI async routes and endpoints
│   ├── auth/                           # OAuth 2.0 + PKCE server, RBAC, rate limiting, durable token state
│   ├── data/                           # Ingestion, Firecrawl/guarded HTTP, normalization, atomic persistence
│   ├── lora/                           # LoRA/QLoRA fine-tuning configs, dataset prep, evaluation
│   ├── mcp/                            # MCP JSON-RPC server (stdio + HTTP)
│   ├── models/                         # Pydantic schemas (Product, Query, Recommendation, Telemetry)
│   ├── recommendation/                 # Multi-factor constraint matching and grounded explainer
│   ├── retrieval/                      # Hybrid BM25 + vector store + relevance gate + reranker
│   ├── security/                       # SSRF-safe URL validation and bounded fetch
│   ├── telemetry/                      # Sentry & OpenTelemetry audit logging
│   ├── web/                            # Legacy HTML shell (served only if frontend/dist is absent)
│   ├── config.py                       # App settings
│   └── cli.py                          # CLI command center
├── frontend/                           # React 19 + Vite dashboard (lazy-loaded routes)
├── tests/                              # Pytest suite (backend, stores, CLI, rate limiting)
├── pyproject.toml                      # uv project specification
└── README.md
```

---

## 🔬 Research & LoRA Experiments
The project fine-tunes open-weight instruction models using Low-Rank Adaptation (LoRA) and, when a CUDA device and `bitsandbytes` are available, 4-bit QLoRA:
- **Implementation**: `src/lora/trainer.py` uses `transformers.Trainer` + `peft.get_peft_model`, tokenizes instruction/response pairs, masks the prompt in the loss, evaluates on a held-out split, and saves the adapter with `save_pretrained`.
- **Adapter Hyperparameters**: `r=16`, `lora_alpha=32`, `lora_dropout=0.05`, targeting attention projection layers (`q_proj`, `v_proj`, `k_proj`, `o_proj` and MLP projections when present).
- **Objective**: Improve multi-factor ranking consistency, constraint adherence (budget/license), and eliminate hallucinated features by grounding rankings directly on retrieved source evidence.
- **Reporting**: losses in the API/CLI come from the actual training and evaluation loop and are stored in `training_manifest.json`. The curated 4-sample starter dataset is a smoke test, not a research dataset; supply a real JSONL dataset before drawing conclusions.

---

## 📄 License
This project is licensed under the MIT License.
