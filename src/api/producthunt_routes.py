"""Serve Product Hunt leaderboard data."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query

from src.producthunt.service import producthunt_service

router = APIRouter(prefix="/api/producthunt", tags=["producthunt"])


@router.get("/leaderboard")
async def get_leaderboard(date: Optional[str] = Query(None, description="YYYY-MM-DD")):
    """Product Hunt's official daily leaderboard (hunted products)."""
    return await producthunt_service.leaderboard(date=date)