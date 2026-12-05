"""Draft copy comes from the concept, never from the brief's instruction."""
from src.api.draft_copy import DRAFT_NAME, draft_description, draft_subject, draft_tagline


def test_draft_name_is_the_product_name():
    assert DRAFT_NAME == "Your Next Digital Product"


def test_radar_brief_becomes_concept_copy():
    brief = (
        'Build an app for the App Store search phrase "camera" in the Germany '
        '(DE, de-DE) storefront, scanned under the "photography" category.'
    )

    assert draft_subject(brief) == "camera demand in Germany's App Store"

    tagline = draft_tagline(brief)
    assert "Build an app" not in tagline
    assert tagline.startswith("A focused concept for camera")

    description = draft_description(brief)
    assert description.startswith(
        "Your Next Digital Product is a buildable concept for camera demand in Germany's App Store."
    )
    assert "Build an app" not in description
    assert "search phrase" not in description


def test_chat_brief_does_not_repeat_the_request():
    brief = "I want to create a digital product for busy freelance designers"

    assert draft_subject(brief) == "busy freelance designers"
    assert draft_tagline(brief) == "A focused concept for busy freelance designers"
    description = draft_description(brief)
    assert "I want to" not in description
    assert "create a digital product" not in description.lower()


def test_empty_brief_still_produces_copy():
    assert draft_subject("") == "your next idea"
    assert draft_tagline("")
    assert draft_description("")
