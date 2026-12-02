"""Runtime duplicate check for a single medical document."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from medbills.candidates import (
    CandidateScore,
    ExtractedFields,
    fields_from_extract_response,
    find_candidates,
    required_agreeing_fields,
)
from medbills.config import Settings, load_settings
from medbills.db import Database, utc_now_iso
from medbills.extract_client import ExtractClient, ExtractError
from medbills.hashing import sha256_file
from medbills.ingest import document_fields_from_extract
from medbills.match_client import MatchClient, MatchError
@dataclass
class MatchHit:
    doc_id: int
    confidence: float
    page: int | None
    match_type: str
    source: str | None = None
    agreeing_fields: list[str] = field(default_factory=list)
    doc: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CheckResult:
    verdict: str
    query_path: str
    query_sha256: str
    extracted: dict[str, Any] | None
    best: MatchHit | None
    matches: list[MatchHit]
    candidates_considered: int
    stored_doc_id: int | None
    check_id: int | None
    error: str | None = None
    result_raw: dict[str, Any] | None = None
    flagged_id: int | None = None

    def to_dict(self) -> dict[str, Any]:
        query_url = None
        if self.flagged_id is not None:
            query_url = f"/flagged/{self.flagged_id}/file"
        elif self.stored_doc_id is not None:
            query_url = f"/documents/{self.stored_doc_id}/file"
        return {
            "check_id": self.check_id,
            "verdict": self.verdict,
            "best": None
            if self.best is None
            else {
                **self.best.to_dict(),
                "image_url": f"/documents/{self.best.doc_id}/file",
            },
            "matches": [
                {
                    **hit.to_dict(),
                    "image_url": f"/documents/{hit.doc_id}/file",
                }
                for hit in self.matches
            ],
            "candidates_considered": self.candidates_considered,
            "extracted": self.extracted,
            "stored_doc_id": self.stored_doc_id,
            "flagged_id": self.flagged_id,
            "query_url": query_url,
            "error": self.error,
        }


_SOURCE_ID_RE = re.compile(r"^(\d+)\.")


def _doc_id_from_source(source: str | None, name: str | None = None) -> int | None:
    for value in (source, name):
        if not value:
            continue
        base = value.rsplit("/", 1)[-1]
        # PDF page results look like "17.pdf#page=1"
        base = base.split("#", 1)[0]
        match = _SOURCE_ID_RE.match(base)
        if match:
            return int(match.group(1))
    return None


def _public_doc_snippet(doc) -> dict[str, Any]:
    return {
        "id": doc.id,
        "filename": doc.filename,
        "doctor": doc.doctor,
        "patient": doc.patient,
        "date_raw": doc.date_raw,
        "date_iso": doc.date_iso,
        "institute": doc.institute,
        "location": doc.location,
        "doc_type": doc.doc_type,
    }


def _collapse_pdf_pages(results: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Keep the best page per document id."""
    best_by_id: dict[int, dict[str, Any]] = {}
    for item in results:
        doc_id = _doc_id_from_source(item.get("source"), item.get("name"))
        if doc_id is None:
            continue
        confidence = float(item.get("confidence") or 0.0)
        current = best_by_id.get(doc_id)
        if current is None or confidence > float(current.get("confidence") or 0.0):
            best_by_id[doc_id] = item
    return best_by_id


def check_document(
    path: Path | str,
    *,
    settings: Settings | None = None,
    db: Database | None = None,
    extract_client: ExtractClient | None = None,
    match_client: MatchClient | None = None,
    store: bool = True,
    threshold: float | None = None,
) -> CheckResult:
    settings = settings or load_settings()
    threshold = settings.match_threshold if threshold is None else threshold
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")

    owns_db = db is None
    db = db or Database(settings.db_path)
    extract_client = extract_client or ExtractClient(
        settings.extract_url, settings.extract_api_key
    )
    match_client = match_client or MatchClient(
        settings.match_url, settings.match_api_key, top_k=settings.top_k
    )

    query_sha = sha256_file(path)
    extracted: ExtractedFields | None = None
    stored_doc_id: int | None = None
    flagged_id: int | None = None
    verdict = "no_candidates"
    best: MatchHit | None = None
    matches: list[MatchHit] = []
    candidates_considered = 0
    error: str | None = None
    result_raw: dict[str, Any] | None = None

    try:
        # Exact duplicate short-circuit (never match a file against itself).
        # Duplicates go to the flag DB only — never into the searchable corpus.
        twin = db.find_by_sha256(query_sha)
        if twin is not None and twin.path != str(path):
            best = MatchHit(
                doc_id=twin.id,
                confidence=1.0,
                page=None,
                match_type="sha256",
                source=twin.filename,
                agreeing_fields=["sha256"],
                doc=_public_doc_snippet(twin),
            )
            matches = [best]
            verdict = "duplicate"
            extracted_public = _public_doc_snippet(twin)
            try:
                payload = extract_client.extract(path)
                extracted = fields_from_extract_response(
                    payload, dayfirst=settings.date_dayfirst
                )
                extracted_public = extracted.to_public_dict()
            except Exception:  # noqa: BLE001 — twin fields are enough for flag metadata
                extracted = None
            check_id = _persist_check(
                db,
                path=path,
                query_sha=query_sha,
                verdict=verdict,
                best=best,
                candidates_considered=0,
                stored_doc_id=None,
                result_raw={"match_type": "sha256", "twin_id": twin.id},
            )
            flagged_id = _save_flagged(
                db,
                path=path,
                query_sha=query_sha,
                check_id=check_id,
                best=best,
                extracted=extracted_public,
            )
            return CheckResult(
                verdict=verdict,
                query_path=str(path),
                query_sha256=query_sha,
                extracted=extracted_public,
                best=best,
                matches=matches,
                candidates_considered=0,
                stored_doc_id=None,
                check_id=check_id,
                result_raw={"match_type": "sha256", "twin_id": twin.id},
                flagged_id=flagged_id,
            )

        # ------------------------------------------------------------------
        # 1) Extract the QUERY document only. Candidate images are never
        #    sent to the extraction API — their fields already live in SQLite.
        # ------------------------------------------------------------------
        try:
            payload = extract_client.extract(path)
        except ExtractError as exc:
            verdict = "extract_failed"
            error = str(exc)
            check_id = _persist_check(
                db,
                path=path,
                query_sha=query_sha,
                verdict=verdict,
                best=None,
                candidates_considered=0,
                stored_doc_id=None,
                result_raw={"error": error},
            )
            return CheckResult(
                verdict=verdict,
                query_path=str(path),
                query_sha256=query_sha,
                extracted=None,
                best=None,
                matches=[],
                candidates_considered=0,
                stored_doc_id=None,
                check_id=check_id,
                error=error,
            )

        extracted = fields_from_extract_response(payload, dayfirst=settings.date_dayfirst)
        if required_agreeing_fields(extracted, settings) == 0:
            verdict = "insufficient_fields"
            if store:
                stored = db.upsert_document(
                    document_fields_from_extract(path, query_sha, payload, settings)
                )
                stored_doc_id = stored.id
            check_id = _persist_check(
                db,
                path=path,
                query_sha=query_sha,
                verdict=verdict,
                best=None,
                candidates_considered=0,
                stored_doc_id=stored_doc_id,
                result_raw={"extracted": extracted.to_public_dict()},
            )
            return CheckResult(
                verdict=verdict,
                query_path=str(path),
                query_sha256=query_sha,
                extracted=extracted.to_public_dict(),
                best=None,
                matches=[],
                candidates_considered=0,
                stored_doc_id=stored_doc_id,
                check_id=check_id,
            )

        # ------------------------------------------------------------------
        # 2) Partial match against the main documents corpus only.
        #    Flag DB is never searched at runtime.
        # ------------------------------------------------------------------
        candidates = find_candidates(
            extracted,
            db.list_ok_documents(),
            settings,
            exclude_path=str(path),
            exclude_sha256=query_sha,
        )
        candidates_considered = len(candidates)

        if not candidates:
            verdict = "no_candidates"
            if store:
                stored = db.upsert_document(
                    document_fields_from_extract(path, query_sha, payload, settings)
                )
                stored_doc_id = stored.id
            check_id = _persist_check(
                db,
                path=path,
                query_sha=query_sha,
                verdict=verdict,
                best=None,
                candidates_considered=0,
                stored_doc_id=stored_doc_id,
                result_raw={"extracted": extracted.to_public_dict()},
            )
            return CheckResult(
                verdict=verdict,
                query_path=str(path),
                query_sha256=query_sha,
                extracted=extracted.to_public_dict(),
                best=None,
                matches=[],
                candidates_considered=0,
                stored_doc_id=stored_doc_id,
                check_id=check_id,
            )

        # ------------------------------------------------------------------
        # 3) Image-match ONLY against partial-match candidate files.
        #    Upload stored file bytes; never call /extract on them.
        # ------------------------------------------------------------------
        upload_list, by_id, missing = _candidate_image_uploads(candidates)
        if missing:
            # Keep going with whatever files are still on disk.
            pass

        if not upload_list:
            verdict = "no_candidates"
            if store:
                stored = db.upsert_document(
                    document_fields_from_extract(path, query_sha, payload, settings)
                )
                stored_doc_id = stored.id
            check_id = _persist_check(
                db,
                path=path,
                query_sha=query_sha,
                verdict=verdict,
                best=None,
                candidates_considered=candidates_considered,
                stored_doc_id=stored_doc_id,
                result_raw={
                    "warning": "candidate files missing on disk",
                    "missing_doc_ids": missing,
                },
            )
            return CheckResult(
                verdict=verdict,
                query_path=str(path),
                query_sha256=query_sha,
                extracted=extracted.to_public_dict(),
                best=None,
                matches=[],
                candidates_considered=candidates_considered,
                stored_doc_id=stored_doc_id,
                check_id=check_id,
                error="candidate files missing on disk",
            )

        try:
            # Query image + partial-match candidate images only.
            result_raw = match_client.match(path, upload_list)
            best_by_id = _collapse_pdf_pages(list(result_raw.get("results") or []))
            for doc_id, item in best_by_id.items():
                score = by_id.get(doc_id)
                hit = MatchHit(
                    doc_id=doc_id,
                    confidence=float(item.get("confidence") or 0.0),
                    page=item.get("page"),
                    match_type="image",
                    source=item.get("source") or item.get("name"),
                    agreeing_fields=list(score.agreeing_fields) if score else [],
                    doc=_public_doc_snippet(score.document)
                    if score
                    else {"id": doc_id},
                )
                matches.append(hit)
            matches.sort(key=lambda hit: hit.confidence, reverse=True)
            if matches:
                best = matches[0]
                verdict = (
                    "duplicate" if best.confidence >= threshold else "no_match"
                )
            else:
                verdict = "no_match"
        except MatchError as exc:
            verdict = "match_failed"
            error = str(exc)
            # Still return the field-level candidates for debugging.
            matches = [
                MatchHit(
                    doc_id=score.document.id,
                    confidence=0.0,
                    page=None,
                    match_type="candidate",
                    source=score.document.filename,
                    agreeing_fields=list(score.agreeing_fields),
                    doc=_public_doc_snippet(score.document),
                )
                for score in candidates
            ]

        # Duplicates → flag DB only. Clean / unique docs may join the corpus.
        if verdict == "duplicate":
            stored_doc_id = None
        elif store:
            stored = db.upsert_document(
                document_fields_from_extract(path, query_sha, payload, settings)
            )
            stored_doc_id = stored.id

        check_id = _persist_check(
            db,
            path=path,
            query_sha=query_sha,
            verdict=verdict,
            best=best,
            candidates_considered=candidates_considered,
            stored_doc_id=stored_doc_id,
            result_raw=result_raw or {"error": error},
        )
        if verdict == "duplicate":
            flagged_id = _save_flagged(
                db,
                path=path,
                query_sha=query_sha,
                check_id=check_id,
                best=best,
                extracted=extracted.to_public_dict(),
            )
        return CheckResult(
            verdict=verdict,
            query_path=str(path),
            query_sha256=query_sha,
            extracted=extracted.to_public_dict(),
            best=best,
            matches=matches,
            candidates_considered=candidates_considered,
            stored_doc_id=stored_doc_id,
            check_id=check_id,
            error=error,
            result_raw=result_raw,
            flagged_id=flagged_id,
        )
    finally:
        if owns_db:
            db.close()


def _candidate_image_uploads(
    candidates: list[CandidateScore],
) -> tuple[list[tuple[str, Path]], dict[int, CandidateScore], list[int]]:
    """Build match-API uploads from DB partial-match hits (files only, no extract)."""
    upload_list: list[tuple[str, Path]] = []
    by_id: dict[int, CandidateScore] = {}
    missing: list[int] = []
    for score in candidates:
        doc = score.document
        cand_path = Path(doc.path)
        if not cand_path.is_file():
            missing.append(doc.id)
            continue
        upload_name = f"{doc.id}{cand_path.suffix.lower() or '.bin'}"
        upload_list.append((upload_name, cand_path))
        by_id[doc.id] = score
    return upload_list, by_id, missing


def _save_flagged(
    db: Database,
    *,
    path: Path,
    query_sha: str,
    check_id: int | None,
    best: MatchHit | None,
    extracted: dict[str, Any] | None,
) -> int:
    """Persist a runtime duplicate into the flag DB (never used for search)."""
    from medbills.normalize import normalize_name

    extracted = extracted or {}
    return db.insert_flagged(
        {
            "created_at": utc_now_iso(),
            "query_path": str(path.resolve()),
            "filename": path.name,
            "sha256": query_sha,
            "check_id": check_id,
            "matched_doc_id": None if best is None else best.doc_id,
            "confidence": None if best is None else best.confidence,
            "match_type": None if best is None else best.match_type,
            "verdict": "duplicate",
            "agreeing_fields": json.dumps(
                [] if best is None else best.agreeing_fields, ensure_ascii=False
            ),
            "doc_type": extracted.get("doc_type"),
            "date_raw": extracted.get("date_raw"),
            "date_iso": extracted.get("date_iso"),
            "location": extracted.get("location"),
            "doctor": extracted.get("doctor"),
            "patient": extracted.get("patient"),
            "institute": extracted.get("institute"),
            "doctor_norm": normalize_name(extracted.get("doctor")),
            "patient_norm": normalize_name(extracted.get("patient")),
            "institute_norm": normalize_name(extracted.get("institute")),
            "medicines_json": json.dumps(extracted.get("medicines") or [], ensure_ascii=False),
            "tests_json": json.dumps(extracted.get("tests") or [], ensure_ascii=False),
            "extracted_json": json.dumps(extracted, ensure_ascii=False),
            "match_json": json.dumps(
                None if best is None else best.to_dict(), ensure_ascii=False
            ),
        }
    )


def _persist_check(
    db: Database,
    *,
    path: Path,
    query_sha: str,
    verdict: str,
    best: MatchHit | None,
    candidates_considered: int,
    stored_doc_id: int | None,
    result_raw: dict[str, Any] | None,
) -> int:
    return db.insert_check(
        {
            "created_at": utc_now_iso(),
            "query_path": str(path),
            "query_sha256": query_sha,
            "verdict": verdict,
            "best_doc_id": None if best is None else best.doc_id,
            "best_confidence": None if best is None else best.confidence,
            "candidates_count": candidates_considered,
            "stored_doc_id": stored_doc_id,
            "result_json": json.dumps(result_raw, ensure_ascii=False)
            if result_raw is not None
            else None,
        }
    )
