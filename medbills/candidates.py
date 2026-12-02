"""Partial-match candidate selection against stored documents."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from medbills.config import Settings
from medbills.db import DocumentRow
from medbills.normalize import date_to_iso, dates_agree, name_similarity, parse_date


@dataclass
class ExtractedFields:
    doc_type: str | None = None
    date_raw: str | None = None
    date_iso: str | None = None
    date_value: date | None = None
    location: str | None = None
    pages: int | None = None
    is_lab_report: bool | None = None
    doctor: str | None = None
    patient: str | None = None
    institute: str | None = None
    doctor_norm: str | None = None
    patient_norm: str | None = None
    institute_norm: str | None = None
    medicines: list[Any] = field(default_factory=list)
    tests: list[Any] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    def present_match_fields(self) -> list[str]:
        present: list[str] = []
        if self.doctor_norm:
            present.append("doctor")
        if self.date_value is not None:
            present.append("date")
        if self.institute_norm:
            present.append("institute")
        return present

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "doc_type": self.doc_type,
            "date_raw": self.date_raw,
            "date_iso": self.date_iso,
            "location": self.location,
            "pages": self.pages,
            "is_lab_report": self.is_lab_report,
            "doctor": self.doctor,
            "patient": self.patient,
            "institute": self.institute,
            "medicines": self.medicines,
            "tests": self.tests,
        }


@dataclass
class CandidateScore:
    document: DocumentRow
    agreeing_fields: list[str]
    doctor_sim: float | None
    institute_sim: float | None
    patient_sim: float | None
    field_similarity: float

    @property
    def agree_count(self) -> int:
        return len(self.agreeing_fields)


def fields_from_extract_response(
    payload: dict[str, Any],
    *,
    dayfirst: bool = True,
) -> ExtractedFields:
    from medbills.normalize import normalize_name

    fields = payload.get("fields") if isinstance(payload.get("fields"), dict) else {}
    if not fields and any(k in payload for k in ("doctor", "date", "institute", "type")):
        fields = payload

    date_raw = fields.get("date")
    date_value = parse_date(date_raw, dayfirst=dayfirst)
    doctor = fields.get("doctor")
    patient = fields.get("patient")
    institute = fields.get("institute")

    medicines = fields.get("medicines") or []
    tests = fields.get("tests") or []
    if not isinstance(medicines, list):
        medicines = []
    if not isinstance(tests, list):
        tests = []

    pages = payload.get("pages")
    try:
        pages_int = int(pages) if pages is not None else None
    except (TypeError, ValueError):
        pages_int = None

    is_lab = fields.get("is_lab_report")
    if is_lab is not None:
        is_lab = bool(is_lab)

    return ExtractedFields(
        doc_type=fields.get("type"),
        date_raw=date_raw,
        date_iso=date_to_iso(date_value),
        date_value=date_value,
        location=fields.get("location"),
        pages=pages_int,
        is_lab_report=is_lab,
        doctor=doctor,
        patient=patient,
        institute=institute,
        doctor_norm=normalize_name(doctor),
        patient_norm=normalize_name(patient),
        institute_norm=normalize_name(institute),
        medicines=medicines,
        tests=tests,
        raw=payload,
    )


def required_agreeing_fields(query: ExtractedFields, settings: Settings) -> int:
    present = query.present_match_fields()
    if not present:
        return 0
    return max(1, min(settings.min_field_matches, len(present)))


def score_candidate(
    query: ExtractedFields,
    stored: DocumentRow,
    settings: Settings,
) -> CandidateScore | None:
    """Return a score when the stored document agrees on enough fields."""
    agreeing: list[str] = []
    doctor_sim = name_similarity(query.doctor_norm, stored.doctor_norm)
    institute_sim = name_similarity(query.institute_norm, stored.institute_norm)
    patient_sim = name_similarity(query.patient_norm, stored.patient_norm)

    if doctor_sim is not None:
        if doctor_sim >= settings.name_similarity:
            agreeing.append("doctor")
        # Compared and disagreed — does not count, but does not block.
    # null on either side: field is skipped (never blocks).

    stored_date = parse_date(stored.date_iso or stored.date_raw, dayfirst=settings.date_dayfirst)
    date_ok = dates_agree(
        query.date_value,
        stored_date,
        tolerance_days=settings.date_tolerance_days,
    )
    if date_ok is True:
        agreeing.append("date")

    if institute_sim is not None:
        if institute_sim >= settings.name_similarity:
            agreeing.append("institute")

    needed = required_agreeing_fields(query, settings)
    if needed == 0 or len(agreeing) < needed:
        return None

    sims = [s for s in (doctor_sim, institute_sim) if s is not None]
    field_similarity = sum(sims) / len(sims) if sims else 0.0

    return CandidateScore(
        document=stored,
        agreeing_fields=agreeing,
        doctor_sim=doctor_sim,
        institute_sim=institute_sim,
        patient_sim=patient_sim,
        field_similarity=field_similarity,
    )


def find_candidates(
    query: ExtractedFields,
    documents: list[DocumentRow],
    settings: Settings,
    *,
    exclude_sha256: str | None = None,
    exclude_path: str | None = None,
    exclude_id: int | None = None,
) -> list[CandidateScore]:
    scored: list[CandidateScore] = []
    for doc in documents:
        if doc.status != "ok":
            continue
        if exclude_id is not None and doc.id == exclude_id:
            continue
        if exclude_sha256 and doc.sha256 == exclude_sha256:
            continue
        if exclude_path and doc.path == exclude_path:
            continue
        score = score_candidate(query, doc, settings)
        if score is not None:
            scored.append(score)

    scored.sort(
        key=lambda item: (
            item.agree_count,
            item.patient_sim if item.patient_sim is not None else -1.0,
            item.field_similarity,
        ),
        reverse=True,
    )
    return scored[: settings.max_candidates]
