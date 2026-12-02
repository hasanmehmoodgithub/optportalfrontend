from datetime import date

from medbills.normalize import (
    date_to_iso,
    dates_agree,
    external_id_from_filename,
    name_similarity,
    names_match,
    normalize_name,
    parse_date,
)


def test_normalize_strips_titles_and_punctuation():
    assert normalize_name("Dr. Ali Khan, MBBS") == "ali khan"
    assert normalize_name("  HOLY FAMILY HOSPITAL ") == "holy family hospital"
    assert normalize_name(None) is None
    assert normalize_name("   ") is None


def test_name_similarity_order_insensitive():
    score = name_similarity("Khan Ali", "Ali Khan")
    assert score is not None and score >= 0.85
    assert names_match("Holy Family Hospital", "HOLY FAMILY HOSPITAL", 0.85) is True
    assert names_match("Ali", None, 0.85) is None


def test_parse_date_dayfirst():
    assert parse_date("02/09/2026", dayfirst=True) == date(2026, 9, 2)
    assert date_to_iso(parse_date("02/09/2026", dayfirst=True)) == "2026-09-02"
    assert parse_date("2026-09-02", dayfirst=True) == date(2026, 9, 2)
    assert parse_date(None) is None


def test_dates_agree_tolerance():
    a = date(2026, 9, 2)
    b = date(2026, 9, 3)
    assert dates_agree(a, b, tolerance_days=1) is True
    assert dates_agree(a, date(2026, 9, 4), tolerance_days=1) is False
    assert dates_agree(a, None, tolerance_days=1) is None


def test_external_id():
    assert external_id_from_filename("1378_639249383914059602.jpg") == "1378"
    assert external_id_from_filename("scan.pdf") is None
