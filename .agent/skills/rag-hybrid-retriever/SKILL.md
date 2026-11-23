---
name: rag-hybrid-retriever
description: Hybrid keyword (BM25) and dense semantic vector search with Reciprocal Rank Fusion (RRF) and constraint reranking.
---

# RAG Hybrid Retriever Skill

Combines sparse lexical search with dense vector similarity to provide high-precision digital product retrieval.

## When to Use
- When matching complex user requirements against indexed product documentation.
- When exact keyword terms (e.g. "Apache-2.0", "FastAPI", "HNSW") must be balanced with conceptual semantic intent.

## Retrieval Stages
1. **Okapi BM25**: Tokenized keyword search across name, features, and tags.
2. **Dense Vector Cosine Similarity**: Sublinear TF-IDF / sentence-transformer embedding matches.
3. **Reciprocal Rank Fusion (RRF)**:
   $$RRF(d) = \sum_{m \in M} \frac{1}{60 + rank_m(d)}$$
4. **Cross-Feature Reranking**: Re-orders candidates based on user budget, category affinity, and verified provenance.

## Usage Example
```python
from src.retrieval.hybrid_retriever import HybridRetriever
from src.models.query import UserQuery

retriever = HybridRetriever()
results = await retriever.retrieve(UserQuery(raw_query="open source vector db with python", max_monthly_budget=0))
```
