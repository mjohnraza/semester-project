"""Tests for the vLLM LoRA client and deterministic constraint filters."""
import httpx
import pytest

from src.lora.vllm_client import (
    VLLMLoRAClient,
    filter_hard_constraints,
    parse_ranked_ids,
)
from src.models.product import (
    DigitalProduct,
    PricingDetail,
    PricingModel,
    ProductCategory,
)
from src.models.query import UserQuery


def _product(
    product_id: str,
    *,
    category: ProductCategory = ProductCategory.VECTOR_DATABASES,
    price: float | None = 0.0,
    free_tier: bool = True,
    pricing_model: PricingModel = PricingModel.OPEN_SOURCE,
    license_name: str | None = "Apache-2.0",
    features: list[str] | None = None,
) -> DigitalProduct:
    return DigitalProduct(
        id=product_id,
        name=product_id,
        tagline="tagline",
        category=category,
        description="description",
        features=features if features is not None else ["HNSW Vector Indexing"],
        pricing=PricingDetail(
            model=pricing_model,
            starting_price_usd_monthly=price,
            free_tier_available=free_tier,
        ),
        license=license_name,
        source_url=f"https://example.com/{product_id}",
    )


def test_parse_ranked_ids_drops_unknown_and_appends_omitted():
    content = '```json\n{"ranked_ids": ["qdrant", "made-up", "chroma", "qdrant"]}\n```'
    assert parse_ranked_ids(content, ["chroma", "qdrant", "weaviate"]) == [
        "qdrant",
        "chroma",
        "weaviate",
    ]


def test_parse_ranked_ids_rejects_malformed_payload():
    with pytest.raises(ValueError):
        parse_ranked_ids("not json", ["a"])
    with pytest.raises(ValueError):
        parse_ranked_ids('{"ids": []}', ["a"])


def test_filter_hard_constraints_enforces_license_budget_category_and_features():
    query = UserQuery(
        raw_query="open-source vector database with metadata filtering and zero budget",
        category=ProductCategory.VECTOR_DATABASES,
        max_monthly_budget=0,
        must_have_open_source=True,
        required_features=["metadata"],
        include_web_search=False,
    )
    oss = _product("oss", features=["Metadata filtering"])
    proprietary = _product(
        "proprietary", pricing_model=PricingModel.PAID, license_name="Proprietary"
    )
    over_budget = _product("over-budget", price=49.0, free_tier=False)
    wrong_category = _product("course", category=ProductCategory.ONLINE_COURSES)

    eligible = filter_hard_constraints(
        query,
        [(oss, 0.9), (proprietary, 0.8), (over_budget, 0.7), (wrong_category, 0.6)],
    )

    assert [product.id for product, _score in eligible] == ["oss"]


def test_filter_hard_constraints_allows_unknown_price_only_with_free_tier():
    query = UserQuery(raw_query="vector db", max_monthly_budget=10, include_web_search=False)
    unknown_price_free_tier = _product(
        "unknown-free", price=None, pricing_model=PricingModel.FREEMIUM, license_name="MIT"
    )
    unknown_price_no_free_tier = _product(
        "unknown-paid",
        price=None,
        free_tier=False,
        pricing_model=PricingModel.CONTACT_SALES,
        license_name="Proprietary",
    )

    eligible = filter_hard_constraints(
        query,
        [(unknown_price_free_tier, 0.5), (unknown_price_no_free_tier, 0.4)],
    )

    assert [product.id for product, _score in eligible] == ["unknown-free"]


def test_client_is_disabled_without_base_url():
    assert VLLMLoRAClient(base_url="").enabled is False


def test_client_strips_trailing_slash_from_base_url():
    client = VLLMLoRAClient(base_url="http://127.0.0.1:8001/v1/")

    assert client.enabled is True
    assert client.base_url == "http://127.0.0.1:8001/v1"


def test_default_vllm_base_url_uses_the_vllm_port_not_the_api_port():
    from src.config import Settings

    assert Settings.model_fields["vllm_base_url"].default == "http://127.0.0.1:8001/v1"
    assert Settings.model_fields["port"].default == 8000


@pytest.mark.asyncio
async def test_rerank_requires_configured_base_url():
    client = VLLMLoRAClient(base_url="")

    with pytest.raises(RuntimeError):
        await client.rerank(UserQuery(raw_query="db"), [(_product("a"), 0.5)])


@pytest.mark.asyncio
async def test_rerank_returns_model_order_and_sends_adapter_alias(monkeypatch):
    client = VLLMLoRAClient(base_url="http://127.0.0.1:8001/v1", model_name="semester-lora")
    payloads = []

    async def fake_completion(payload, headers):
        payloads.append(payload)
        return '{"ranked_ids": ["chroma", "qdrant"]}'

    monkeypatch.setattr(client, "_chat_completion", fake_completion)
    candidates = [(_product("qdrant"), 0.9), (_product("chroma"), 0.5)]

    order = await client.rerank(UserQuery(raw_query="oss vector db"), candidates)

    assert order == ["chroma", "qdrant"]
    assert payloads[0]["model"] == "semester-lora"
    assert "qdrant" in payloads[0]["messages"][1]["content"]


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "request failed",
                request=httpx.Request("POST", "http://127.0.0.1:8001/v1/chat/completions"),
                response=httpx.Response(self.status_code),
            )

    def json(self) -> dict:
        return self._payload


@pytest.mark.asyncio
async def test_chat_completion_retries_without_response_format_on_400(monkeypatch):
    calls = []

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc_info):
            return False

        async def post(self, url, headers=None, json=None):
            calls.append(json)
            if len(calls) == 1:
                return _FakeResponse(400, {})
            return _FakeResponse(
                200, {"choices": [{"message": {"content": '{"ranked_ids": ["b"]}'}}]}
            )

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    client = VLLMLoRAClient(base_url="http://127.0.0.1:8001/v1")

    order = await client.rerank(
        UserQuery(raw_query="db"),
        [(_product("a"), 0.9), (_product("b"), 0.5)],
    )

    assert order == ["b", "a"]
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]
