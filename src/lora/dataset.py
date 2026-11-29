"""Instruction-tuning dataset generator for digital product recommendations."""
import itertools
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

from src.data.loader import catalog
from src.models.product import DigitalProduct


class LoRADatasetGenerator:
    """Generates instruction-tuning datasets teaching models grounded recommendation ranking."""

    SYSTEM_PROMPT = (
        "You are an expert agentic digital product recommendation engine. Given user constraints "
        "and retrieved candidate products, rank the products from best to worst match, enforce all hard "
        "constraints (budget, license, category), and provide grounded rationale citing only verified evidence."
    )

    @classmethod
    def generate_instruction_example(
        cls,
        user_prompt: str,
        candidates: List[DigitalProduct],
        preferred_ranking: List[str],
        explanation: str,
    ) -> Dict[str, Any]:
        """Format a single instruction sample into Alpaca/ShareGPT format."""
        candidates_text = "\n\n".join(
            [
                f"- ID: {p.id}\n  Name: {p.name}\n  Category: {p.category.value}\n"
                f"  Pricing: {p.pricing.model.value} (${p.pricing.starting_price_usd_monthly}/mo, Free tier: {p.pricing.free_tier_available})\n"
                f"  License: {p.license}\n  Features: {', '.join(p.features)}\n  URL: {p.source_url}"
                for p in candidates
            ]
        )

        user_content = (
            f"User Request: {user_prompt}\n\n"
            f"Retrieved Candidates:\n{candidates_text}\n\n"
            f"Task: Provide ranked product IDs with detailed grounded rationale."
        )

        response_content = json.dumps(
            {
                "ranked_ids": preferred_ranking,
                "primary_rationale": explanation,
                "evidence_grounded": True,
            },
            indent=2,
        )

        return {
            "instruction": cls.SYSTEM_PROMPT,
            "input": user_content,
            "output": response_content,
        }

    @classmethod
    def create_curated_dataset(cls, output_file: str = "data/lora_train_dataset.jsonl") -> int:
        """Create a curated training set of diverse queries across all domains."""
        products = catalog.get_all()
        prod_map = {p.id: p for p in products}

        samples: List[Dict[str, Any]] = []

        def add_samples(
            user_prompt: str,
            candidates: List[DigitalProduct],
            preferred_ranking: List[str],
            explanation: str,
        ) -> None:
            """Add one example per candidate listing order.

            The target ranking never changes, so the adapter cannot learn to
            copy the order in which the candidates happen to be listed.
            """
            by_id = {product.id: product for product in candidates}
            orders = list(
                dict.fromkeys(
                    tuple(product.id for product in order)
                    for order in itertools.permutations(candidates)
                )
            )
            for order in orders:
                samples.append(
                    cls.generate_instruction_example(
                        user_prompt=user_prompt,
                        candidates=[by_id[product_id] for product_id in order],
                        preferred_ranking=preferred_ranking,
                        explanation=explanation,
                    )
                )

        # Sample 1: Vector DB
        if "qdrant-vector-db" in prod_map and "chroma-vector-db" in prod_map:
            add_samples(
                user_prompt="I need an open-source vector database for Python with metadata filtering and zero budget",
                candidates=[prod_map["qdrant-vector-db"], prod_map["chroma-vector-db"], prod_map.get("pinecone-vector-db", products[0])],
                preferred_ranking=["qdrant-vector-db", "chroma-vector-db", "pinecone-vector-db"],
                explanation="Qdrant and Chroma are 100% open-source under Apache-2.0 with rich filtering; Pinecone is closed-source cloud.",
            )

        # Sample 2: Web Scraping & Crawling
        if "firecrawl-crawler" in prod_map and "playwright-framework" in prod_map:
            add_samples(
                user_prompt="Best tool for web scraping dynamic JavaScript pages to extract markdown for LLMs",
                candidates=[prod_map["firecrawl-crawler"], prod_map["playwright-framework"]],
                preferred_ranking=["firecrawl-crawler", "playwright-framework"],
                explanation="Firecrawl directly outputs clean markdown tailored for LLM contexts; Playwright is ideal for low-level browser automation.",
            )

        # Sample 3: Multi-agent orchestration
        if "langgraph-agent-framework" in prod_map:
            add_samples(
                user_prompt="Framework for building stateful multi-agent workflows with human in the loop",
                candidates=[prod_map["langgraph-agent-framework"]],
                preferred_ranking=["langgraph-agent-framework"],
                explanation="LangGraph offers native cyclic graph orchestration with state persistence and human-in-the-loop checkpoints.",
            )

        # Sample 4: Observability & APM
        if "opentelemetry-standard" in prod_map and "sentry-monitoring" in prod_map:
            add_samples(
                user_prompt="Vendor-neutral standard for audit telemetry and distributed tracing across microservices",
                candidates=[prod_map["opentelemetry-standard"], prod_map["sentry-monitoring"]],
                preferred_ranking=["opentelemetry-standard", "sentry-monitoring"],
                explanation="OpenTelemetry is the vendor-neutral CNCF open standard for traces and audit events, while Sentry excels in application error tracking.",
            )

        # Write to JSONL
        out_path = Path(output_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            for s in samples:
                f.write(json.dumps(s) + "\n")

        return len(samples)


def validate_instruction_dataset(path: str) -> List[str]:
    """Return validation errors for a LoRA instruction dataset (empty means valid)."""
    dataset_path = Path(path)
    errors: List[str] = []
    if not dataset_path.exists():
        return [f"{dataset_path} does not exist"]
    records = 0
    try:
        with open(dataset_path, "r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as exc:
                    errors.append(f"line {line_number}: invalid JSON ({exc})")
                    continue
                if not isinstance(item, dict):
                    errors.append(f"line {line_number}: record must be an object")
                    continue
                missing = {"instruction", "input", "output"} - set(item)
                if missing:
                    errors.append(f"line {line_number}: missing fields {sorted(missing)}")
                    continue
                try:
                    payload = json.loads(item["output"])
                except (TypeError, json.JSONDecodeError) as exc:
                    errors.append(f"line {line_number}: output is not JSON ({exc})")
                    continue
                if not isinstance(payload, dict) or not payload.get("ranked_ids"):
                    errors.append(f"line {line_number}: output must contain ranked_ids")
                    continue
                records += 1
    except OSError as exc:
        return [f"could not read {dataset_path}: {exc}"]
    if records < 2:
        errors.append(f"{dataset_path} has {records} usable record(s); at least 2 are required")
    return errors
