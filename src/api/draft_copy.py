"""Product copy for generated drafts.

A brief is an *instruction* ("Build an app for …", "I want to create …"), so it
must never be pasted straight into the draft's tagline or description: the copy
is about the concept, not about the request that asked for it. These helpers
turn that instruction into a short subject the copy can be written around.
"""
from __future__ import annotations

import re

DRAFT_NAME = "Your Next Digital Product"

_TAGLINE_LIMIT = 70

# "I want to create a digital product for …" -> strip the ask, keep the subject.
_INSTRUCTION = re.compile(
    r"^\s*(?:please\s+)?(?:i\s+(?:want|need|would\s+like)\s+to\s+)?"
    r"(?:build|create|make|design|develop|draft|generate|launch|ship|write|expand)\s+"
    r"(?:me\s+)?(?:a|an|the|some)?\s*",
    re.IGNORECASE,
)

_FILLER = {
    "app", "apps", "product", "products", "digital", "thing", "tool", "tools",
    "please", "that", "which", "using", "into", "from", "with",
}

_QUOTED = re.compile(r"[“\"]([^”\"]{2,60})[”\"]")
_STOREFRONT = re.compile(r"\bin the ([A-Z][\w' -]{1,30}?)\s*\([A-Z]{2}")


def draft_subject(brief: str) -> str:
    """A short noun phrase describing what the concept is about."""
    text = " ".join((brief or "").split())
    if not text:
        return "your next idea"

    quoted = _QUOTED.search(text)
    if quoted:
        subject = quoted.group(1).strip()
        storefront = _STOREFRONT.search(text)
        if storefront:
            return f"{subject} demand in {storefront.group(1).strip()}'s App Store"
        return subject

    audience = re.search(r"\bfor\s+([^.,;\n]{4,60})", text)
    if audience:
        return audience.group(1).strip().rstrip(".").strip()

    cleaned = _INSTRUCTION.sub("", text).strip(" ,.;:")
    words = [word for word in cleaned.split() if word.lower().strip(".,;:") not in _FILLER][:6]
    return " ".join(words).rstrip(".,;:").strip() or "your next idea"


def draft_tagline(brief: str) -> str:
    """One line of product copy, never the brief's command wording."""
    tagline = f"A focused concept for {draft_subject(brief)}"
    if len(tagline) > _TAGLINE_LIMIT:
        tagline = tagline[: _TAGLINE_LIMIT - 3].rstrip() + "..."
    return tagline


def draft_description(brief: str) -> str:
    """Two sentences of product copy built around the concept's subject."""
    subject = draft_subject(brief)
    return (
        f"{DRAFT_NAME} is a buildable concept for {subject}. "
        "It keeps one clear core experience, a free tier to start, and room to "
        "stand apart from what already exists, so the next step is validating "
        "demand rather than copying an app that already ranks."
    )
