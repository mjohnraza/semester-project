"""Tests for App Store scoring: normalization, relevance, demand, difficulty, verdicts."""
from src.appstore.scoring import (
    difficulty,
    keyword_field_terms,
    market_density,
    normalize_text,
    relevance,
    verdict,
    volume,
)


def test_normalization_strips_accents_dashes_and_case():
    assert normalize_text("Café-Über  Tracker") == "cafe uber tracker"
    assert normalize_text("Habit‑Tracker") == "habit tracker"
    assert normalize_text("ＭＯＯＮ") == "moon"


def test_relevance_levels():
    # exact phrase in name + subtitle
    assert relevance("habit tracker", "Habit Tracker", "") == 1.0
    # ordered words in the name
    assert relevance("habit tracker", "Habit & Goal Tracker", "Build routines") == 1.0
    # all words somewhere, one non-stopword in the name
    assert relevance("habit tracker", "Habit Journal", "Plan your day with routines and a tracker") == 0.5
    # nothing relevant
    assert relevance("habit tracker", "Recipe Box", "Cook dinner tonight") == 0.0


def test_relevance_is_plural_tolerant_and_accent_insensitive():
    assert relevance("habit trackers", "Habit Tracker", "") == 1.0
    assert relevance("cafe log", "Café Log", "") == 1.0


def test_relevance_handles_cjk_by_substring():
    assert relevance("习惯", "习惯追踪器", "", "zh-CN") == 1.0
    assert relevance("習慣", "レシピ帳", "", "ja-JP") == 0.0


def test_volume_is_estimated_with_visible_components():
    assert volume([1.0] * 25)["score"] == 100
    partial = volume([1.0] * 5 + [0.0] * 45)
    assert partial["score"] == 20
    assert partial["relevance_component"] == 20.0
    assert partial["estimated"] is True

    boosted = volume([0.5] * 10, hint_depth=3)
    assert boosted["hint_boost"] == 24
    assert boosted["score"] == 44
    assert volume([1.0] * 25, hint_depth=20)["score"] == 100


def test_difficulty_uses_median_top_ten_ratings():
    assert difficulty([100_000]) == 100.0
    assert abs(difficulty([1_000]) - 60.0) < 0.1
    assert abs(difficulty([100]) - 40.0) < 0.2
    assert difficulty([]) is None
    # one giant app does not skew a median
    assert abs(difficulty([100, 100, 100, 100, 1_000_000]) - 40.0) < 0.2
    # small-market density lowers raw difficulty
    assert difficulty([1000], density=0.5) > difficulty([1000], density=1.0)


def test_density_requires_five_comparable_apps_and_clamps():
    assert market_density([0.5, 0.4, 0.6]) == 1.0  # fewer than five -> 1
    assert market_density([0.05] * 5) == 0.05
    assert market_density([2.0] * 5) == 1.0
    assert market_density([0.0001] * 5) == 0.001


def test_verdict_precedence_matches_the_spec():
    assert verdict(checked=False, volume_score=None, difficulty_score=None) == "unchecked"
    assert verdict(checked=True, volume_score=None, difficulty_score=None) == "unknown"
    assert verdict(checked=True, volume_score=5, difficulty_score=20) == "dead"
    assert verdict(checked=True, volume_score=5, difficulty_score=20, in_listing=True) == "swap"
    assert verdict(checked=True, volume_score=40, difficulty_score=80, rank=2) == "own"
    assert verdict(checked=True, volume_score=40, difficulty_score=80, rank=7) == "push"
    assert verdict(checked=True, volume_score=15, difficulty_score=20) == "maybe"
    assert verdict(checked=True, volume_score=40, difficulty_score=55) == "target"
    assert verdict(checked=True, volume_score=40, difficulty_score=56) == "hard"


def test_keyword_field_trimming_keeps_whole_terms_under_limit():
    field = keyword_field_terms("habit,tracker,planner,routine,goals,mood", 20)
    assert field == "habit,tracker,goals"
    assert len(field) <= 20
    assert keyword_field_terms("habit,Habit, habit ", 100) == "habit"
