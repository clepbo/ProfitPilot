"""Business profile: what kind of business it is and how it runs.

Asked once while setting up a business (onboarding), stored on
Business.industry and Business.profile, and read by everything that
interprets the business's data: the industry module that reads uploads,
the words the interface uses, and the analytics engine (M5).

Industry-neutral: the questions every business gets are defined here; an
industry can relabel or narrow their options (modules.base.Industry.options),
and a module can add its own questions (IndustryModule.profile_questions).
Always read answers through profile_answers(), which fills in defaults, never
straight from Business.profile.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from modules import base
from modules.base import DEFAULT_TERMS, Industry, IndustryModule, ProfileQuestion

# Keys of the platform questions. The engine reads these.
LOCATIONS = "locations"
CHANNELS = "channels"
COST_TYPES = "cost_types"
# Free text for the "Something else" industry.
INDUSTRY_NOTE = "industry_note"
INDUSTRY_NOTE_MAX = 80

PLATFORM_QUESTIONS: tuple[ProfileQuestion, ...] = (
    ProfileQuestion(
        LOCATIONS,
        "How many {locations} do you run?",
        help="Count every place where you sell or serve customers.",
        type="choice",
        options=(("one", "Just one"), ("few", "2 to 5"), ("many", "6 or more")),
        default="one",
        required=True,
        ask_at="onboarding",
    ),
    ProfileQuestion(
        CHANNELS,
        "How do customers buy from you?",
        help="Pick all that apply.",
        type="multi",
        options=(
            ("in_person", "In person"),
            ("delivery", "Delivery or takeaway"),
            ("online", "Online"),
            ("b2b", "To other businesses"),
        ),
        default=("in_person",),
        ask_at="onboarding",
    ),
    ProfileQuestion(
        COST_TYPES,
        "What are your biggest costs?",
        help="Pick all that apply. We'll look for them in your data.",
        type="multi",
        options=(
            ("stock", "Stock or ingredients"),
            ("staff", "Staff"),
            ("rent", "Rent"),
            ("utilities", "Power and utilities"),
            ("delivery", "Delivery"),
            ("marketing", "Marketing"),
        ),
        default=(),
        ask_at="onboarding",
    ),
)

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class _Words(dict[str, str]):
    """Terms for str.format_map; an unknown {placeholder} is left as it is."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


class ProfileError(ValueError):
    """An answer that isn't allowed. The message is safe to show."""


def _for_industry(question: ProfileQuestion, industry: Industry | None) -> ProfileQuestion:
    """The question in this industry's words: its terms in the label ("How
    many outlets…") and its own option labels."""
    words = _Words({**DEFAULT_TERMS, **dict(industry.terms if industry else ())})
    label = question.label.format_map(words)
    options = dict(industry.options).get(question.key) if industry else None
    return replace(question, label=label, options=options or question.options)


def questions(industry_key: str) -> tuple[ProfileQuestion, ...]:
    """Every question for a business in this industry: the platform's,
    then the module's own."""
    industry = base.get_industry(industry_key)
    module = base.module_for_industry(industry_key)
    platform = tuple(_for_industry(q, industry) for q in PLATFORM_QUESTIONS)
    own = tuple(
        _for_industry(q, industry)
        for q in base.module_questions(module)
        if q.key not in _platform_keys()
    )
    return platform + own


def _platform_keys() -> set[str]:
    return {q.key for q in PLATFORM_QUESTIONS} | {INDUSTRY_NOTE}


def clean_industry(key: str) -> str:
    key = key.strip()
    if base.get_industry(key) is None:
        raise ProfileError("Choose what kind of business this is.")
    return key


def clean_answers(industry_key: str, raw: dict[str, Any]) -> dict[str, Any]:
    """Check answers against the industry's questions. Unknown keys and
    options are refused; multi answers are de-duplicated in option order."""
    asked = {q.key: q for q in questions(industry_key)}
    clean: dict[str, Any] = {}
    for key, value in raw.items():
        if key == INDUSTRY_NOTE:
            clean[key] = _clean_note(value)
            continue
        question = asked.get(key)
        if question is None:
            raise ProfileError("That question isn't part of this business's setup.")
        clean[key] = _clean_value(question, value)
    return clean


def _clean_note(value: Any) -> str:
    if not isinstance(value, str):
        raise ProfileError("Describe your business in a few words.")
    text = " ".join(value.split())
    if len(text) > INDUSTRY_NOTE_MAX or _CONTROL.search(text):
        raise ProfileError(f"Use up to {INDUSTRY_NOTE_MAX} plain characters.")
    return text


def _clean_value(q: ProfileQuestion, value: Any) -> Any:
    allowed = [v for v, _ in q.options]
    if q.type == "choice":
        if value not in allowed:
            raise ProfileError(f"Choose an answer for: {q.label}")
        return value
    if q.type == "multi":
        if (
            not isinstance(value, list | tuple)
            or len(value) > len(allowed)
            or any(not isinstance(v, str) or v not in allowed for v in value)
        ):
            raise ProfileError(f"Choose from the listed answers for: {q.label}")
        return [v for v in allowed if v in value]
    if q.type == "boolean":
        if not isinstance(value, bool):
            raise ProfileError(f"Answer yes or no for: {q.label}")
        return value
    if q.type == "number":
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ProfileError(f"Enter a number for: {q.label}")
        if not -1e12 < value < 1e12:
            raise ProfileError(f"Enter a smaller number for: {q.label}")
        return value
    if not isinstance(value, str) or len(value) > 200 or _CONTROL.search(value):
        raise ProfileError(f"Use up to 200 plain characters for: {q.label}")
    return value.strip()


def profile_answers(industry_key: str, stored: dict[str, Any] | None) -> dict[str, Any]:
    """Every question's answer for a business: what the owner chose, or the
    default. Stored answers that no longer fit (an option was removed, the
    industry changed) fall back to the default rather than failing."""
    stored = stored or {}
    answers: dict[str, Any] = {}
    for q in questions(industry_key):
        default = list(q.default) if isinstance(q.default, tuple) else q.default
        try:
            answers[q.key] = _clean_value(q, stored[q.key]) if q.key in stored else default
        except ProfileError:
            answers[q.key] = default
    note = stored.get(INDUSTRY_NOTE)
    answers[INDUSTRY_NOTE] = note if isinstance(note, str) else ""
    return answers


def terms(industry_key: str) -> dict[str, str]:
    """The words the interface uses for this business ("menu items", "shops")."""
    industry = base.get_industry(industry_key)
    return {**DEFAULT_TERMS, **dict(industry.terms if industry else ())}


def profiled(module_key: str, industry_key: str, stored: dict[str, Any] | None) -> IndustryModule:
    """An industry module as it applies to one business: its tables adjusted
    to the business's answers (no location column needed with one location).
    Uploads keep the module they were started with (DataUpload.module_key),
    so changing industry later never changes how old uploads are read."""
    answers = profile_answers(industry_key, stored)
    return base.ProfiledModule(
        base.get(module_key), tuple(sorted(answers.items())), industry=industry_key
    )


def describe(module: IndustryModule) -> dict[str, Any]:
    """The business, in words, for AI column matching: its industry and how
    it runs, so a "Branch" column is read as a shop for a retailer. Empty
    for a module that isn't seen through a profile."""
    industry_key = getattr(module, "industry", "")
    answers = dict(getattr(module, "answers", ()))
    if not answers:
        return {}
    industry = base.get_industry(industry_key)
    labels: dict[str, dict[str, str]] = {q.key: dict(q.options) for q in questions(industry_key)}

    def words(key: str) -> list[str]:
        value = answers.get(key) or []
        chosen = value if isinstance(value, list) else [value]
        return [labels.get(key, {}).get(str(v), str(v)) for v in chosen]

    return {
        "industry": industry.label if industry else "",
        "described_as": answers.get(INDUSTRY_NOTE, ""),
        "locations": words(LOCATIONS),
        "sells_through": words(CHANNELS),
        "main_costs": words(COST_TYPES),
    }
