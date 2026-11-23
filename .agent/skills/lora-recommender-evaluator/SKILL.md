---
name: lora-recommender-evaluator
description: LoRA/QLoRA fine-tuning configuration, training dataset generation, and comparative ranking evaluation.
---

# LoRA Recommender Evaluator Skill

Evaluates and fine-tunes open-weight LLMs (e.g., LLaMA-3, Mistral) for digital product recommendation ranking and structured rationale generation.

## When to Use
- When creating curated instruction-tuning datasets from product retrieval queries.
- When configuring LoRA adapters (`r=16`, `lora_alpha=32`, `target_modules=["q_proj", "v_proj"]`).
- When benchmarking models against Zero-shot and RAG baselines using nDCG@5, MRR, and Precision@K.

## Metrics Computed
- **nDCG@5**: Normalized Discounted Cumulative Gain at rank 5.
- **MRR**: Mean Reciprocal Rank of first relevant item.
- **Precision@K**: Fraction of top-K recommendations that are strictly relevant.
- **Hallucination Rate**: Ratio of ungrounded feature claims detected.

## Usage Example
```bash
recommender evaluate
```
