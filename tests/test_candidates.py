from datetime import date

from medbills.candidates import (
    ExtractedFields,
    find_candidates,
    required_agreeing_fields,
    score_candidate,
)
from medbills.config import Settings
from medbills.db import DocumentRow
from medbills.normalize import normalize_name


def _settings(**overrides) -> Settings:
    base = Settings(
        extract_url="http://example/extract",
        match_url="http://example/match",
        extract_api_key=None,
        match_api_key=None,
        db_path=":memory:",
        min_field_matches=2,
        name_similarity=0.85,
        date_tolerance_days=1,
        date_dayfirst=True,
        max_candidates=20,
        top_k=5,
        match_threshold=0.5,
        server_token=None,
        cors_origins=[],
        upload_dir="./uploads",
        max_upload_mb=20,
    )
    if not overrides:
        return base
    from dataclasses import replace

    return replace(base, **overrides)


def _doc(**kwargs) -> DocumentRow:
    defaults = dict(
        id=1,
        path="/tmp/a.jpg",
        filename="a.jpg",
        external_id="1",
        sha256="abc",
        status="ok",
        error=None,
        doc_type="visit",
        date_raw="02/09/2026",
        date_iso="2026-09-02",
        location="RAWALPINDI",
        pages=1,
        is_lab_report=False,
        doctor="Dr Ali Khan",
        patient="RIAZ AHMED",
        institute="HOLY FAMILY HOSPITAL",
        doctor_norm=normalize_name("Dr Ali Khan"),
        patient_norm=normalize_name("RIAZ AHMED"),
        institute_norm=normalize_name("HOLY FAMILY HOSPITAL"),
        medicines_json="[]",
        tests_json="[]",
        raw_json="{}",
        extracted_at="2026-01-01T00:00:00+00:00",
    )
    defaults.update(kwargs)
    return DocumentRow(**defaults)


def _query(**kwargs) -> ExtractedFields:
    doctor = kwargs.pop("doctor", "Ali Khan")
    institute = kwargs.pop("institute", "Holy Family Hospital")
    patient = kwargs.pop("patient", "Riaz Ahmed")
    date_value = kwargs.pop("date_value", date(2026, 9, 2))
    return ExtractedFields(
        doc_type="visit",
        date_raw="02/09/2026",
        date_iso="2026-09-02",
        date_value=date_value,
        doctor=doctor,
        patient=patient,
        institute=institute,
        doctor_norm=normalize_name(doctor),
        patient_norm=normalize_name(patient),
        institute_norm=normalize_name(institute),
        **kwargs,
    )


def test_required_fields_scales_with_available():
    settings = _settings()
    full = _query()
    assert required_agreeing_fields(full, settings) == 2
    only_date = ExtractedFields(date_value=date(2026, 9, 2), date_iso="2026-09-02")
    assert required_agreeing_fields(only_date, settings) == 1
    empty = ExtractedFields()
    assert required_agreeing_fields(empty, settings) == 0


def test_null_doctor_does_not_block():
    settings = _settings()
    query = _query(doctor=None)
    query.doctor_norm = None
    stored = _doc(doctor=None, doctor_norm=None)
    score = score_candidate(query, stored, settings)
    assert score is not None
    assert "date" in score.agreeing_fields
    assert "institute" in score.agreeing_fields


def test_disagreement_on_institute_reduces_agree_count():
    settings = _settings()
    query = _query(institute="Some Other Clinic")
    stored = _doc()
    score = score_candidate(query, stored, settings)
    # doctor + date agree (2), institute disagrees — still a candidate
    assert score is not None
    assert "institute" not in score.agreeing_fields


def test_ranking_prefers_more_agreeing_fields_then_patient():
    settings = _settings(max_candidates=5)
    query = _query()
    weak = _doc(
        id=1,
        path="/tmp/weak.jpg",
        institute="Unrelated Lab",
        institute_norm=normalize_name("Unrelated Lab"),
        patient="Someone Else",
        patient_norm=normalize_name("Someone Else"),
    )
    strong = _doc(id=2, path="/tmp/strong.jpg")
    ranked = find_candidates(query, [weak, strong], settings)
    assert ranked[0].document.id == 2


def test_excludes_self_by_id_and_path():
    settings = _settings()
    query = _query()
    doc = _doc()
    ranked = find_candidates(
        query,
        [doc],
        settings,
        exclude_id=doc.id,
    )
    assert ranked == []
