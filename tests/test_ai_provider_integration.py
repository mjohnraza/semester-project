"""Live PydanticAI provider connectivity test (opt-in, never part of CI).

Run against a real OpenAI-compatible endpoint (vLLM or hosted):

    RUN_AI_AGENT_INTEGRATION=1 \
    AI_INTEGRATION_BASE_URL=http://127.0.0.1:8001/v1 \
    AI_INTEGRATION_MODEL=semester-lora \
    pytest tests/test_ai_provider_integration.py -q
"""
import os

import pytest
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from src.agents.ai_runtime import RequirementAdvisor, ProviderCircuitBreaker
from src.agents.contracts import RequirementRefinement

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_AI_AGENT_INTEGRATION") != "1",
    reason="Set RUN_AI_AGENT_INTEGRATION=1 with a reachable provider to run.",
)


@pytest.mark.asyncio
async def test_requirement_advisor_against_real_provider():
    base_url = os.getenv("AI_INTEGRATION_BASE_URL", "").strip()
    model_name = os.getenv("AI_INTEGRATION_MODEL", "").strip()
    api_key = os.getenv("AI_INTEGRATION_API_KEY", "local-vllm")
    if not base_url or not model_name:
        pytest.skip("AI_INTEGRATION_BASE_URL and AI_INTEGRATION_MODEL are required.")

    model = OpenAIChatModel(
        model_name,
        provider=OpenAIProvider(base_url=base_url, api_key=api_key),
    )
    advisor = RequirementAdvisor(model, circuit=ProviderCircuitBreaker(cooldown_seconds=0))

    result = await advisor.advise(
        "I need an open source vector database with metadata filtering under $50/month",
        {},
        "integration-trace",
    )

    assert isinstance(result, RequirementRefinement)
