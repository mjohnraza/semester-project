"""Tests for recommendation engine, constraint scoring, and grounded explainer."""



from datetime import datetime, timedelta, timezone







import pytest



from src.data.loader import catalog



from src.models.product import DigitalProduct, PricingDetail, PricingModel, ProductCategory



from src.models.query import UserQuery



from src.recommendation.engine import RecommendationEngine



from src.recommendation.explainer import RecommendationExplainer











def _collected_product(collected_at):



    return DigitalProduct(



        id="audit-probe",



        name="Audit Probe",



        tagline="Provenance probe for explainer tests",



        category=ProductCategory.VECTOR_DATABASES,



        description="Vector database with metadata filtering for audit tests.",



        features=["Metadata filtering"],



        pricing=PricingDetail(starting_price_usd_monthly=0.0),



        source_url="https://example.com/audit-probe",



        collected_at=collected_at,



    )











def test_recommendation_engine_constraint_filtering():



    engine = RecommendationEngine()



    prods = catalog.get_all()



    scored = [(p, 0.85) for p in prods]







    # Query with strict zero budget and open source requirement



    query = UserQuery(



        raw_query="vector database",



        max_monthly_budget=0.0,



        must_have_open_source=True,



        top_k=5,



    )







    items = engine.process_recommendations(scored, query)



    assert len(items) > 0







    top_item = items[0]



    # Top item should have high score and free or open-source tier



    assert top_item.score > 0



    assert top_item.budget_fit_score >= 0.65



    assert len(top_item.pros) > 0



    assert len(top_item.evidence_links) > 0



    assert top_item.evidence_links[0].startswith("http")











def test_novelty_note_flags_stale_products_with_their_real_age():



    product = _collected_product(datetime.now(timezone.utc) - timedelta(days=400))







    result = RecommendationExplainer().generate_explanation(



        product, UserQuery(raw_query="vector database"), 90.0



    )







    assert "Indexed 400 days ago" in result["novelty_note"]



    assert "verify current pricing/features" in result["novelty_note"]



    assert "Recently indexed" not in result["novelty_note"]











def test_novelty_note_stays_quiet_between_fresh_and_stale():



    product = _collected_product(datetime.now(timezone.utc) - timedelta(days=200))







    result = RecommendationExplainer().generate_explanation(



        product, UserQuery(raw_query="vector database"), 90.0



    )







    assert result["novelty_note"] == ""











def test_novelty_note_reports_fresh_products_and_handles_naive_timestamps():



    explainer = RecommendationExplainer()



    fresh = _collected_product(datetime.now(timezone.utc) - timedelta(days=10))



    naive = _collected_product(
        datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=500)
    )

    fresh_result = explainer.generate_explanation(fresh, UserQuery(raw_query="vector database"), 80.0)
    naive_result = explainer.generate_explanation(naive, UserQuery(raw_query="vector database"), 80.0)

    assert "Recently indexed (10 days ago)" in fresh_result["novelty_note"]
    assert "Indexed 500 days ago" in naive_result["novelty_note"]


def test_most_economical_reranker_prefers_smaller_plans():
    engine = RecommendationEngine()


    a = DigitalProduct(


        id="small",


        name="Small plan",


        tagline="Single-user vector database",


        category=ProductCategory.VECTOR_DATABASES,


        description="Entry plan",


        features=["metadata filtering"],


        pricing=PricingDetail(


            model=PricingModel.PAID,


            starting_price_usd_monthly=25.0,


            free_tier_available=True,


            seat_price_usd_monthly=0.0,


            seats_included=1,


            usage_price_usd_per_1k=0.0,


            requests_included=0,


            overage_price_usd_per_1k=0.0,


            overage_enabled=False,


        ),


        source_url="https://example.com/1",


    )


    b = DigitalProduct(


        id="big",


        name="Big plan",


        tagline="Enterprise vector database",


        category=ProductCategory.VECTOR_DATABASES,


        description="Enterprise plan",


        features=["metadata filtering", "hybrid search"],


        pricing=PricingDetail(


            model=PricingModel.PAID,


            starting_price_usd_monthly=100.0,


            free_tier_available=True,


            seat_price_usd_monthly=20.0,


            seats_included=5,


            usage_price_usd_per_1k=0.50,


            requests_included=100_000,


            overage_price_usd_per_1k=0.75,


            overage_enabled=True,


        ),


        source_url="https://example.com/2",


    )





    query = UserQuery(


        raw_query="open-source vector database with metadata filtering",


        must_have_open_source=False,


        team_size=10,


        monthly_requests=200_000,


        most_economical=True,


    )





    # Heuristic retrieval scores both equally; the engine's composite score is


    # the same for both, so the economic re-rank is the only discriminator.


    items = engine.process_recommendations([(a, 0.85), (b, 0.85)], query)





    assert items[0].product.id == "small"


    assert items[0].economic_rank == 1


    assert items[0].expected_monthly_cost_usd == 0.0


    assert items[1].product.id == "big"


    assert items[1].economic_rank == 2


    # Big plan: 5 remaining seats * $20 = $100 seats; 100k usage * $0.50/1k = $50

    # usage; 100k overages * $0.75/1k = $75 overage; total = $225.0

    assert items[1].expected_monthly_cost_usd == 225.0

    # * 0.5 per 1k = 50; total = 150 / 1.0 = 150.0


    assert items[1].expected_monthly_cost_usd == 225.0








def test_most_economical_respects_hard_budget():


    engine = RecommendationEngine()


    cheap = DigitalProduct(


        id="cheap",


        name="Cheap",


        tagline="Always under budget",


        category=ProductCategory.VECTOR_DATABASES,


        description="Cheap plan",


        features=[],


        pricing=PricingDetail(


            model=PricingModel.PAID,


            starting_price_usd_monthly=1.0,


            free_tier_available=False,


            seat_price_usd_monthly=0.0,


            seats_included=0,


            usage_price_usd_per_1k=0.0,


            requests_included=0,


            overage_price_usd_per_1k=0.0,


            overage_enabled=False,


        ),


        source_url="https://example.com/cheap",


    )


    expensive = DigitalProduct(


        id="expensive",


        name="Expensive",


        tagline="Above budget",


        category=ProductCategory.VECTOR_DATABASES,


        description="Expensive plan",


        features=[],


        pricing=PricingDetail(


            model=PricingModel.PAID,


            starting_price_usd_monthly=300.0,


            free_tier_available=False,


            seat_price_usd_monthly=0.0,


            seats_included=0,


            usage_price_usd_per_1k=0.0,


            requests_included=0,


            overage_price_usd_per_1k=0.0,


            overage_enabled=False,


        ),


        source_url="https://example.com/expensive",


    )





    query = UserQuery(


        raw_query="vector database",


        max_monthly_budget=50.0,


        most_economical=True,


    )





    items = engine.process_recommendations([(cheap, 0.5), (expensive, 0.9)], query)





    # Expensive product is above the $50 ceiling and is dropped.


    assert [item.product.id for item in items] == ["cheap"]








def test_no_economical_candidate_falls_back_to_composite():


    engine = RecommendationEngine()


    over = DigitalProduct(


        id="over",


        name="Over budget",


        tagline="Over the ceiling",


        category=ProductCategory.VECTOR_DATABASES,


        description="Over",


        features=[],


        pricing=PricingDetail(


            model=PricingModel.PAID,


            starting_price_usd_monthly=200.0,


            free_tier_available=False,


            seat_price_usd_monthly=0.0,


            seats_included=0,


            usage_price_usd_per_1k=0.0,


            requests_included=0,


            overage_price_usd_per_1k=0.0,


            overage_enabled=False,


        ),


        source_url="https://example.com/over",


    )





    query = UserQuery(


        raw_query="vector database",


        max_monthly_budget=25.0,


        most_economical=True,


    )





    items = engine.process_recommendations([(over, 0.9)], query)





    assert items == []








def test_economical_disabled_keeps_original_composite_order():


    engine = RecommendationEngine()


    cheap = DigitalProduct(


        id="cheap",


        name="Cheap",


        tagline="Cheap",


        category=ProductCategory.VECTOR_DATABASES,


        description="Cheap",


        features=[],


        pricing=PricingDetail(starting_price_usd_monthly=10.0, free_tier_available=False),


        source_url="https://example.com/cheap",


    )


    expensive = DigitalProduct(


        id="expensive",


        name="Expensive",


        tagline="Expensive",


        category=ProductCategory.VECTOR_DATABASES,


        description="Expensive",


        features=[],


        pricing=PricingDetail(starting_price_usd_monthly=5.0, free_tier_available=False),


        source_url="https://example.com/expensive",


    )





    query = UserQuery(raw_query="vector database", most_economical=False)





    # Expensive starts at 5 (cheaper advertised), cheap at 10.


    # Composite ranker will rank cheap first.


    items = engine.process_recommendations([(cheap, 0.8), (expensive, 0.7)], query)





    assert [item.product.id for item in items] == ["cheap", "expensive"]



