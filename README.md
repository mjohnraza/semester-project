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
    User --> API[FastAPI Async Gateway]
    API --> OTEL[OpenTelemetry Audit & Sentry Tracer]
    OTEL --> Orchestrator[Agentic Workflow Orchestrator]

    subgraph Agentic Collective
        Orchestrator --> ReqAgent[1. Requirement Analysis Agent]
        ReqAgent --> WebAgent[2. Web Research Agent Firecrawl guarded HTTP]
        WebAgent --> RetAgent[3. Hybrid Retrieval Agent BM25 Semantic Vector]
        RetAgent --> RankAgent[4. Product Ranking Agent Multi-factor LoRA Adapter]
        RankAgent --> VerifAgent[5. Evidence Verification Agent]
    end

    subgraph Data & Models
        Seed[Verified Product Repository] --> RetAgent
        Adapters[LoRA Fine-Tuned Weights] --> RankAgent
        Web[Live Web MCP transport] --> WebAgent
    end

    VerifAgent --> RecResponse[Ranked Recommendations Verified Source Links]
    RecResponse --> UI[Modern Interactive Dashboard REST API]
    RecResponse --> AuditLog[OpenTelemetry Audit Trace Log]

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

The workflow applies seven production cost controls, implemented primarily in `src/optimization/` with parallel execution already wired into retrieval, web research, and verification. Responses now expose `deterministic`, `cache_hit`, `model_tier`, `model_routing_reason`, and `guardrails` so routing decisions stay auditable. These are debugging/audit fields, not the public ranker contract; the real ranker result is reported in `model_adapter_used`.

1. **Deterministic first** — exact product IDs and structured catalog lookups/filters return catalog candidates directly and skip web research and model reranking when `DETERMINISTIC_FIRST_ENABLED=true`.
2. **Model tiering** — ranking picks a small/mid/large model alias from query complexity via `MODEL_TIER_SMALL`, `MODEL_TIER_MID`, `MODEL_TIER_LARGE` (blank falls back to `VLLM_MODEL`); tiering is routing metadata and does not itself imply a model ran.
3. **Context engineering** — only surviving candidates and a bounded excerpt of provenance enter ranking; evidence and audit notes are capped by `CONTEXT_MAX_EVIDENCE_ENTRIES`, `CONTEXT_MAX_EVIDENCE_CHARS`, and `CONTEXT_MAX_NOTES`.
4. **Tool-call optimization** — web-search, URL-fetch, and live-verification calls are cached, validated, and loop-guarded by `TOOL_LOOP_WINDOW_SECONDS` and `TOOL_LOOP_MAX_REPEATS`.
5. **Async/parallel execution** — BM25 and vector retrieval run together; independent URL fetches and verification re-fetches run concurrently.
6. **Caching** — response, retrieval, query-embedding, and tool-result caches with bounded TTLs (`RESPONSE_CACHE_TTL_SECONDS`, `RETRIEVAL_CACHE_TTL_SECONDS`, `TOOL_CACHE_TTL_SECONDS`, `EMBEDDING_CACHE_MAX_ENTRIES`); catalog reloads clear all pipeline caches.
7. **Guardrails and early exit** — maximum stage count, per-stage and total timeouts, and early exit when retrieval yields nothing via `AGENT_MAX_STEPS`, `AGENT_STEP_TIMEOUT_SECONDS`, and `AGENT_TOTAL_TIMEOUT_SECONDS`.

These controls are optional and mostly bounded; when they are not configured, ranking still falls back to deterministic scoring and the workflow does not change behavior. A focused reference lives in `src/optimization/README.md`, and `.env.example` shows the new settings (`DETERMINISTIC_FIRST_ENABLED`, `MODEL_TIER_*`, `CACHE_ENABLED`, `RESPONSE_RETRIEVAL_` and `TOOL_*` cache TTLs/limits, `AGENT_MAX_STEPS`/`AGENT_STEP_TIMEOUT_SECONDS`/`AGENT_TOTAL_TIMEOUT_SECONDS`, and `CONTEXT_MAX_*`).

---

## 🛠️ Quick Start with `uv`

### 1. Installation
Ensure you have [`uv`](https://docs.astral.sh/uv/) installed:
