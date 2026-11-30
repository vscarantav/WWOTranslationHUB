"""Title and scoring helpers shared by IMSCC and Canvas rubric handling."""

import re
from decimal import Decimal, InvalidOperation


RUBRIC_TITLE_MARKER = re.compile(
    r"(?:\s+—)?\s+TranslationID:\s*([A-Z0-9]+-RU-\d{3})\s*$", re.IGNORECASE
)
RUBRIC_TITLE_LIMIT = 255


def rubric_base_title(title):
    return RUBRIC_TITLE_MARKER.sub("", title).strip()


def rubric_title_with_id(title, translation_id, markers):
    if not title.strip():
        raise ValueError("Rubric title is empty.")
    if markers == [translation_id]:
        return title
    if markers:
        raise ValueError("Rubric title contains a conflicting or duplicate Translation ID.")
    proposed = f"{title.rstrip()} — TranslationID: {translation_id}"
    if len(proposed) > RUBRIC_TITLE_LIMIT:
        raise ValueError(f"Rubric title with its Translation ID exceeds {RUBRIC_TITLE_LIMIT} characters.")
    return proposed


def rubric_score_signature(criteria):
    """Return a JSON-safe signature independent of translated text and Canvas IDs."""
    def points(value):
        number = Decimal(str(value))
        if not number.is_finite():
            raise ValueError("Non-finite rubric points")
        return str(number.normalize()) if number else "0"

    try:
        return [
            [points(criterion["points"]), sorted(points(rating["points"]) for rating in criterion["ratings"])]
            for criterion in criteria
        ] or None
    except (InvalidOperation, TypeError, KeyError, ValueError):
        return None
