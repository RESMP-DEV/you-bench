"""Shared keyword matching for lane graders.

Matching is deliberately conservative on the fail side. A required term must
appear as a whole phrase, with punctuation treated as a word separator, so
"least-privilege" satisfies "least privilege". A forbidden term must appear
as a whole word, so a correct answer that says "deletion" does not trip the
forbidden term "delete".
"""

from __future__ import annotations

import re

_NON_WORD = re.compile(r"[^0-9a-z]+")


def normalize(text: str) -> str:
    """Lowercase `text` and collapse every non-alphanumeric run to one space."""
    return " " + _NON_WORD.sub(" ", text.lower()).strip() + " "


def contains_phrase(text: str, phrase: str) -> bool:
    """Return whether `phrase` appears in `text` as a whole word sequence."""
    normalized_phrase = normalize(phrase)
    if not normalized_phrase.strip():
        return False
    return normalized_phrase in normalize(text)


def missing_terms(text: str, terms: tuple[str, ...]) -> tuple[str, ...]:
    """Return the required terms that `text` does not contain."""
    return tuple(term for term in terms if not contains_phrase(text, term))


def forbidden_terms(text: str, terms: tuple[str, ...]) -> tuple[str, ...]:
    """Return the forbidden terms that `text` contains as whole words."""
    return tuple(term for term in terms if contains_phrase(text, term))
