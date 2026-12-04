"""Existing-data improvement loop for product ranking.

Each iteration scores a small grid of reranker weights against this workspace's
only trustworthy labels: products the user actually saved or vaulted after a
discovery. The app's own top result is kept as *weak evidence* — visible in the
report but excluded from every score — so the loop cannot call itself better by
agreeing with itself. It stops after two iterations without improvement; the
winner can be applied to live reranking and is used to write an
instruction-tuning dataset for the LoRA adapter.

Nothing here fabricates a metric: with no saved or vaulted labels the loop
refuses to run, and adapter training reports the same readiness blockers as
``/api/lora/status``.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# The workspace is single-user. Keep the id local: importing src.api.identity
# would execute src/api/__init__ (which imports the app) and create a cycle.
LOCAL_USER_ID = "local"

from src.config import settings
from src.data.customer_store import customer_store
from src.data.loader import catalog
from src.data.persistence import atomic_write_json
from src.data.saved_store import history_store, saved_store, vault_store
from src.evaluation.harness import ndcg_at_k
from src.lora.dataset import LoRADatasetGenerator
from src.lora.trainer import LoRATrainer, LoRATrainingUnavailable, training_readiness
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.retrieval.reranker import DEFAULT_WEIGHTS, ProductReranker, active_weights

logger = logging.getLogger(__name__)

# Coarse search space: relevance vs. price emphasis. Small enough to evaluate
# exhaustively on every iteration, large enough to move the ranking.
WEIGHT_GRID: List[Dict[str, float]] = [
    {"base": 0.45, "price": 0.35, "feature": 0.10, "popularity": 0.10},
    {"base": 0.35, "price": 0.45, "feature": 0.10, "popularity": 0.10},
    {"base": 0.55, "price": 0.25, "feature": 0.10, "popularity": 0.10},
    {"base": 0.40, "price": 0.35, "feature": 0.15, "popularity": 0.10},
    {"base": 0.50, "price": 0.30, "feature": 0.15, "popularity": 0.05},
]

_STATE_LOCK = threading.Lock()
_LOOP_LOCK = threading.Lock()
_STATE: Dict[str, Any] = {
    "running": False,
    "stage": "idle",
    "started_at": None,
    "finished_at": None,
    "error": None,
    "last_run": None,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_last_run() -> Optional[Dict[str, Any]]:
    path = Path(settings.tuning_loop_file)
    try:
        runs = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return runs[-1] if isinstance(runs, list) and runs else None


_STATE["last_run"] = _load_last_run()


def _append_run(run: Dict[str, Any]) -> None:
    path = Path(settings.tuning_loop_file)
    try:
        runs = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(runs, list):
            runs = []
    except (OSError, ValueError):
        runs = []
    runs.append(run)
    atomic_write_json(path, runs[-20:])


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _lexical_score(query: str, product: DigitalProduct) -> float:
    """Cheap base relevance so the reranker has something to reorder."""
    query_terms = _tokens(query)
    if not query_terms:
        return 0.0
    document = " ".join(
        [product.name, product.description or "", " ".join(product.features)]
    )
    document_terms = _tokens(document)
    if not document_terms:
        return 0.0
    overlap = len(query_terms & document_terms)
    return round(overlap / ((len(query_terms) ** 0.5) * (len(document_terms) ** 0.5)), 6)


def _rank(query: str, products: Dict[str, DigitalProduct], weights: Dict[str, float]) -> List[str]:
    candidates = [
        (product, _lexical_score(query, product)) for product in products.values()
    ]
    ranked = ProductReranker.rerank(
        candidates,
        UserQuery(raw_query=query),
        top_k=min(5, len(candidates)),
        weights=weights,
    )
    return [product.id for product, _ in ranked]


def collect_examples(limit: int = 200) -> List[Dict[str, Any]]:
    """Build labelled queries from this workspace's own history and saves."""
    products = {product.id: product for product in catalog.get_all()}
    saved = {item.product_id for item in saved_store.list_for_user(LOCAL_USER_ID)}
    vaulted = {item.product_id for item in vault_store.list_for_user(LOCAL_USER_ID)}

    examples: List[Dict[str, Any]] = []
    for entry in reversed(history_store.list_for_user(LOCAL_USER_ID, limit=limit)):
        top_ids = [
            str(item.get("id"))
            for item in entry.top_items
            if isinstance(item, dict) and item.get("id")
        ]
        positives = [product_id for product_id in top_ids if product_id in saved or product_id in vaulted]
        label_source = "saved_or_vaulted"
        if not positives and top_ids and top_ids[0] in products:
            positives = [top_ids[0]]
            label_source = "app_top1"
        positives = [product_id for product_id in positives if product_id in products]
        if not positives:
            continue
        examples.append(
            {
                "query": entry.query,
                "positive_ids": positives[:3],
                "label_source": label_source,
                "weak": label_source == "app_top1",
                "history_id": entry.id,
            }
        )
    return examples


def strong_examples(examples: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Only saved/vaulted labels count as evidence of relevance."""
    return [example for example in examples if not example.get("weak")]


def weak_examples(examples: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """App top-1 matches: reported, never scored."""
    return [example for example in examples if example.get("weak")]


def _score(
    weights: Dict[str, float],
    examples: List[Dict[str, Any]],
    products: Dict[str, DigitalProduct],
) -> Dict[str, Any]:
    trusted = strong_examples(examples)
    hits = 0
    ndcgs: List[float] = []
    for example in trusted:
        ranked = _rank(example["query"], products, weights)
        relevant = set(example["positive_ids"])
        if relevant & set(ranked):
            hits += 1
        ndcgs.append(ndcg_at_k(ranked, relevant, k=5))
    count = len(trusted)
    return {
        "hit_rate_at_5": round(hits / count, 4) if count else 0.0,
        "ndcg_at_5": round(sum(ndcgs) / count, 4) if count else 0.0,
        "examples": count,
        "weak_excluded": len(examples) - count,
    }


def _better(candidate: Dict[str, Any], incumbent: Dict[str, Any]) -> bool:
    if candidate["hit_rate_at_5"] > incumbent["hit_rate_at_5"] + 1e-9:
        return True
    return (
        abs(candidate["hit_rate_at_5"] - incumbent["hit_rate_at_5"]) <= 1e-9
        and candidate["ndcg_at_5"] > incumbent["ndcg_at_5"] + 1e-9
    )


def build_dataset(
    examples: Optional[List[Dict[str, Any]]] = None,
    products: Optional[Dict[str, DigitalProduct]] = None,
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Write an instruction dataset from existing data ranked by the reranker."""
    products = products or {product.id: product for product in catalog.get_all()}
    examples = collect_examples() if examples is None else examples
    examples = strong_examples(examples)
    weights = weights or active_weights() or DEFAULT_WEIGHTS

    rows: List[Dict[str, Any]] = []
    for example in examples:
        ranked_ids = _rank(example["query"], products, weights)
        candidates = [products[product_id] for product_id in ranked_ids if product_id in products]
        if len(candidates) < 2:
            continue
        rows.append(
            LoRADatasetGenerator.generate_instruction_example(
                user_prompt=example["query"],
                candidates=candidates,
                preferred_ranking=[product.id for product in candidates],
                explanation=(
                    "Ranked by the workspace reranker using existing user data "
                    f"({example['label_source']} labels)."
                ),
            )
        )

    path = Path(settings.tuning_dataset_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )
    return {
        "path": str(path),
        "records": len(rows),
        "label_sources": sorted({example["label_source"] for example in examples}),
    }


def run_loop(iterations: int = 3, train: bool = False, apply_weights: bool = True) -> Dict[str, Any]:
    """Run the bounded improvement loop and persist its result."""
    if not _LOOP_LOCK.acquire(blocking=False):
        raise RuntimeError("An improvement loop is already running.")

    started_at = _now()
    with _STATE_LOCK:
        _STATE.update(
            {
                "running": True,
                "stage": "collecting",
                "started_at": started_at,
                "finished_at": None,
                "error": None,
            }
        )

    try:
        products = {product.id: product for product in catalog.get_all()}
        all_examples = collect_examples()
        examples = strong_examples(all_examples)
        if not examples:
            raise ValueError(
                "No saved or vaulted products yet. App top-1 matches are weak evidence "
                "and do not count towards improvement; save or vault a result first."
            )

        current = dict(active_weights() or DEFAULT_WEIGHTS)
        baseline = _score(current, examples, products)
        best = baseline
        best_weights = current
        history: List[Dict[str, Any]] = []
        stagnant = 0
        maximum = max(1, min(int(iterations), settings.tuning_max_iterations))

        for index in range(1, maximum + 1):
            with _STATE_LOCK:
                _STATE["stage"] = f"scoring iteration {index}"
            scored = [
                (_score(candidate, examples, products), dict(candidate))
                for candidate in WEIGHT_GRID
            ]
            candidate_score, candidate_weights = max(
                scored,
                key=lambda pair: (pair[0]["hit_rate_at_5"], pair[0]["ndcg_at_5"]),
            )
            improved = _better(candidate_score, best)
            if improved:
                best = candidate_score
                best_weights = candidate_weights
                stagnant = 0
            else:
                stagnant += 1
            history.append(
                {
                    "iteration": index,
                    "hit_rate_at_5": candidate_score["hit_rate_at_5"],
                    "ndcg_at_5": candidate_score["ndcg_at_5"],
                    "improved": improved,
                    "weights": candidate_weights,
                    "examples": candidate_score["examples"],
                }
            )
            if stagnant >= 2:
                break

        with _STATE_LOCK:
            _STATE["stage"] = "building dataset"
        dataset = build_dataset(examples, products, best_weights)

        training: Dict[str, Any] = {
            "status": "skipped",
            "reason": "Adapter training was not requested for this run.",
        }
        if train:
            readiness = training_readiness()
            if not readiness["ready"]:
                training = {
                    "status": "blocked",
                    "reason": "; ".join(readiness["blockers"]),
                }
            else:
                with _STATE_LOCK:
                    _STATE["stage"] = "training adapter"
                try:
                    manifest = LoRATrainer().train(dataset["path"])
                    training = {
                        "status": "trained",
                        "adapter_path": manifest.get("adapter_path"),
                        "train_loss": manifest.get("train_loss"),
                        "eval_loss": manifest.get("eval_loss"),
                        "num_samples": manifest.get("num_samples"),
                    }
                except LoRATrainingUnavailable as exc:
                    training = {"status": "blocked", "reason": exc.reason}
                except Exception as exc:  # noqa: BLE001 - reported in the run record
                    training = {
                        "status": "failed",
                        "reason": f"{exc.__class__.__name__}: {exc}",
                    }

        # Weights are only worth applying when they beat the baseline on the
        # trusted labels. A no-improvement run keeps the default configuration
        # and must not report itself as tuned.
        improved = _better(best, baseline)
        weights_applied = bool(apply_weights and improved)
        if weights_applied:
            atomic_write_json(settings.tuning_active_weights_file, best_weights)

        run = {
            "status": "completed",
            "started_at": started_at,
            "finished_at": _now(),
            "iterations_requested": iterations,
            "iterations_run": len(history),
            "baseline": baseline,
            "best": best,
            "improved": improved,
            "best_weights": best_weights,
            "weights_applied": weights_applied,
            "weights_kept": "tuned" if weights_applied else "default",
            "dataset": dataset,
            "training": training,
            "iterations": history,
            "weak_examples": len(weak_examples(all_examples)),
            "label_sources": sorted({example["label_source"] for example in examples}),
        }
        _append_run(run)
        with _STATE_LOCK:
            _STATE.update(
                {
                    "running": False,
                    "stage": "idle",
                    "finished_at": run["finished_at"],
                    "last_run": run,
                }
            )
        return run
    except Exception as exc:
        with _STATE_LOCK:
            _STATE.update(
                {
                    "running": False,
                    "stage": "idle",
                    "finished_at": _now(),
                    "error": str(exc),
                }
            )
        logger.warning("Improvement loop failed: %s", exc)
        raise
    finally:
        _LOOP_LOCK.release()


def tuning_status() -> Dict[str, Any]:
    """Everything the Fine-Tuning page and dashboard need in one call."""
    dataset_path = Path(settings.tuning_dataset_file)
    dataset_records = 0
    if dataset_path.exists():
        try:
            dataset_records = sum(
                1 for line in dataset_path.read_text(encoding="utf-8").splitlines() if line.strip()
            )
        except OSError:
            dataset_records = 0

    with _STATE_LOCK:
        state = {key: value for key, value in _STATE.items()}

    applied = active_weights()
    all_examples = collect_examples()
    trusted = strong_examples(all_examples)
    return {
        "state": state,
        "catalog_size": len(catalog.get_all()),
        "data_sources": {
            "history_entries": len(history_store.list_for_user(LOCAL_USER_ID, limit=200)),
            "saved_products": len(saved_store.list_for_user(LOCAL_USER_ID)),
            "vault_items": len(vault_store.list_for_user(LOCAL_USER_ID)),
            "customer_profiles": len(customer_store.list_for_user(LOCAL_USER_ID)),
        },
        "examples_available": len(trusted),
        "weak_examples_available": len(all_examples) - len(trusted),
        "dataset": {
            "path": str(dataset_path),
            "records": dataset_records,
            "exists": dataset_path.exists(),
        },
        "active_weights": applied or DEFAULT_WEIGHTS,
        "weights_applied": applied is not None,
        "weight_grid": WEIGHT_GRID,
        "training": training_readiness(),
        "last_run": state.get("last_run"),
    }


def loop_history(limit: int = 10) -> List[Dict[str, Any]]:
    path = Path(settings.tuning_loop_file)
    try:
        runs = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(runs, list):
        return []
    return runs[-limit:][::-1]
