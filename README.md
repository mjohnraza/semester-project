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
1. **Web Data Collection**: Extracted from public sources with Firecrawl and Playwright MCP.
2. **Hybrid RAG Retrieval**: Integrating BM25 keyword matching with dense semantic vector representations and reciprocal rank fusion.
3. **Multi-Agent Orchestration**: Specialized agents for Requirement Analysis, Live Web Research, Candidate Retrieval, Multi-factor Ranking, and Evidence Verification.
4. **LoRA/QLoRA Fine-Tuning Pipeline**: Tailored for open-weight instruction LLMs (e.g., LLaMA-3, Mistral) to deliver consistent rankings and grounded, structured explanations without hallucinations.
5. **Production Observability**: Built-in Sentry error tracking and OpenTelemetry audit tracing for end-to-end provenance and compliance.
6. **Modern Web UI & FastAPI**: Interactive dashboard, live streaming agent states, audit explorer, and comparative benchmarks.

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
        ReqAgent --> WebAgent[2. Web Research Agent (Firecrawl / Playwright MCP)]
        WebAgent --> RetAgent[3. Hybrid Retrieval Agent (BM25 + Semantic Vector)]
        RetAgent --> RankAgent[4. Product Ranking Agent (Multi-factor & LoRA Adapter)]
        RankAgent --> VerifAgent[5. Evidence Verification Agent]
    end

    subgraph Data & Models
        Seed[(Verified Product Repository)] --> RetAgent
        Adapters[(LoRA Fine-Tuned Weights)] --> RankAgent
        Web[(Live Web / MCP Crawlers)] --> WebAgent
    end

    VerifAgent --> RecResponse[Ranked Recommendations with Verified Source Links]
    RecResponse --> UI[Modern Interactive Dashboard / REST API]
    RecResponse --> AuditLog[(OpenTelemetry Audit Trace Log)]
```

---

## 🚀 Key Features
- **Deterministic & Async Performance**: Powered by Python 3.11+, `uv`, and FastAPI async pipelines.
- **Antigravity MCP & Agent Skills**: Exposes native skills and MCP tools (`search_products`, `crawl_product_page`, `rank_recommendations`, `verify_product_claims`, `audit_trace`).
- **Hybrid Search Engine**: Combines BM25 token-level matching and dense vector cosine similarity with cross-encoder reranking.
- **Evidence-Grounded Explanations**: Every recommendation includes pros, cons, pricing breakdown, confidence scores, and source URLs.
- **OpenTelemetry Audit Logs**: Tracks trace IDs, span IDs, agent stages, and audit actions for total traceability.
- **Sentry Integration**: Continuous error diagnostics and performance metrics.
- **Comprehensive Benchmarks**: Includes evaluation scripts testing nDCG@5, MRR, Precision@K, and constraint satisfaction across Zero-shot, RAG, and LoRA variants.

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

### 3a. Serve the fine-tuned LoRA adapter with vLLM (optional)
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
│   ├── data/                           # Ingestion, Firecrawl, Playwright MCP, normalization
│   ├── lora/                           # LoRA/QLoRA fine-tuning configs, dataset prep, evaluation
│   ├── mcp/                            # MCP Server & client integration
│   ├── models/                         # Pydantic schemas (Product, Query, Recommendation, Telemetry)
│   ├── recommendation/                 # Multi-factor constraint matching and grounded explainer
│   ├── retrieval/                      # Hybrid BM25 + dense vector store + reranker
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
The project investigates fine-tuning open-weight instruction models (e.g. LLaMA-3-8B-Instruct) using Low-Rank Adaptation (LoRA) and QLoRA:
- **Adapter Hyperparameters**: `r=16`, `lora_alpha=32`, `lora_dropout=0.05`, targeting attention projection layers (`q_proj`, `v_proj`, `k_proj`, `o_proj`).
- **Objective**: Improve multi-factor ranking consistency, constraint adherence (budget/license), and eliminate hallucinated features by grounding rankings directly on retrieved source evidence.

---

## 📄 License
This project is licensed under the MIT License.
