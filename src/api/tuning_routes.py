"""Fine-tuning and reranker improvement-loop API.

The loop is a real optimization run over this workspace's own history: it scores
reranker weight configurations, can apply the winner, and can optionally train a
LoRA adapter from the resulting dataset when the ML stack is ready.
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.tuning.loop import build_dataset, loop_history, run_loop, tuning_status

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tuning", tags=["tuning"])


class LoopRequest(BaseModel):
    iterations: int = Field(default=3, ge=1, le=5)
    train: bool = Field(
        default=False, description="Train a LoRA adapter from the generated dataset"
    )
    apply_weights: bool = Field(
        default=True, description="Apply the winning reranker weights to live ranking"
    )


@router.get("/status")
async def get_tuning_status():
    """Data sources, dataset, readiness, active weights and the last loop run."""
    return await asyncio.to_thread(tuning_status)


@router.get("/loop/history")
async def get_loop_history(limit: int = 10):
    """Recent improvement-loop runs, newest first."""
    return {"items": loop_history(max(1, min(limit, 20)))}


@router.post("/dataset")
async def rebuild_dataset():
    """Rebuild the instruction dataset from existing data and the reranker."""
    dataset = await asyncio.to_thread(build_dataset)
    if dataset["records"] == 0:
        raise HTTPException(
            status_code=422,
            detail={
                "error": "no_labelled_history",
                "message": (
                    "No usable history yet. Run a few discoveries, then save or vault "
                    "a result so the dataset has relevance labels."
                ),
            },
        )
    return dataset


@router.post("/loop", status_code=202)
async def start_loop(req: LoopRequest):
    """Start the improvement loop in the background."""
    state = (await asyncio.to_thread(tuning_status))["state"]
    if state.get("running"):
        raise HTTPException(
            status_code=409,
            detail={
                "error": "loop_in_progress",
                "message": "An improvement loop is already running.",
            },
        )

    async def _run() -> None:
        try:
            await asyncio.to_thread(
                run_loop,
                iterations=req.iterations,
                train=req.train,
                apply_weights=req.apply_weights,
            )
        except Exception:  # noqa: BLE001 - state carries the failure to the client
            logger.exception("Improvement loop run failed")

    asyncio.create_task(_run())
    return {
        "status": "started",
        "iterations": req.iterations,
        "train": req.train,
        "apply_weights": req.apply_weights,
    }
