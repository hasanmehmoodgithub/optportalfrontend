"""Name and date normalisation helpers used for candidate matching."""

from __future__ import annotations

import re
from datetime import date

from dateutil import parser as date_parser
from rapidfuzz import fuzz

# Honorifics / qualifications stripped before fuzzy name comparison.
_TITLE_RE = re.compile(
    r"\b("
    r"dr|doctor|prof|professor|mr|mrs|ms|miss|"
    r"mbbs|fcps|frcs|md|bds|phd|msc|bsc|"
    r"consultant|surgeon|specialist"
    r")\b",
    re.IGNORECASE,
)
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_SPACE_RE = re.compile(r"\s+")


def normalize_name(value: str | None) -> str | None:
    """Lower-case, drop punctuation and titles; return None if empty."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    text = _TITLE_RE.sub(" ", text)
    text = _PUNCT_RE.sub(" ", text)
    text = _SPACE_RE.sub(" ", text).strip().lower()
    return text or None


def name_similarity(a: str | None, b: str | None) -> float | None:
    """Token-set ratio in [0, 1]. None when either side is missing."""
    left = normalize_name(a)
    right = normalize_name(b)
    if not left or not right:
        return None
    return fuzz.token_set_ratio(left, right) / 100.0


def names_match(a: str | None, b: str | None, threshold: float) -> bool | None:
    """True/False when both present; None when either side is missing."""
    score = name_similarity(a, b)
    if score is None:
        return None
    return score >= threshold


_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def parse_date(raw: str | None, *, dayfirst: bool = True) -> date | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    # Prefer strict ISO so dayfirst never swaps YYYY-MM-DD into YYYY-DD-MM.
    iso = _ISO_DATE_RE.match(text)
    if iso:
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            return None
    try:
        dt = date_parser.parse(text, dayfirst=dayfirst, fuzzy=True)
    except (ValueError, OverflowError, TypeError):
        return None
    return dt.date()


def date_to_iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def dates_agree(
    a: date | None,
    b: date | None,
    *,
    tolerance_days: int,
) -> bool | None:
    """True/False when both present; None when either side is missing."""
    if a is None or b is None:
        return None
    return abs((a - b).days) <= tolerance_days


def external_id_from_filename(filename: str) -> str | None:
    """Numeric prefix before the first underscore, e.g. ``1378_...`` → ``1378``."""
    stem = filename.rsplit("/", 1)[-1]
    match = re.match(r"^(\d+)", stem)
    return match.group(1) if match else None
