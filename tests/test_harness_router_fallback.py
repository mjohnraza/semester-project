"""HarnessRouter local fallback must run the in-process agent stack."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.integrations import registry


@pytest.mark.asyncio
async def test_harness_router_local_fallback_runs(monkeypatch):
    monkeypatch.setattr(registry.settings, "harnessrouter_api_key", None)
    monkeypatch.setattr(registry.settings, "harnessrouter_harness_id", None)

    fake_response = MagicMock()
    fake_response.final_response = "hello from local agent"

    with patch("src.agents.orchestrator.orchestrator.run_workflow", new=AsyncMock(return_value=fake_response)):
        result = await registry.run_harness_task("say hi")

    assert result["ok"] is True
    assert result["local_fallback"] is True
    assert result["status_code"] == 200
    assert "hello from local agent" in result["output"]