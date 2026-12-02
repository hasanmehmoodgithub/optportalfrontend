"""Bulk ingest of a folder into the local document database."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

from medbills.candidates import fields_from_extract_response
from medbills.config import Settings, load_settings
from medbills.db import Database, utc_now_iso
from medbills.extract_client import ExtractClient, ExtractError
from medbills.hashing import sha256_file
from medbills.normalize import external_id_from_filename

SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".pdf", ".gif"}


def iter_source_files(folder: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES:
            files.append(path.resolve())
    return files


def document_fields_from_extract(
    path: Path,
    sha256: str,
    payload: dict[str, Any],
    settings: Settings,
) -> dict[str, Any]:
    extracted = fields_from_extract_response(payload, dayfirst=settings.date_dayfirst)
    return {
        "path": str(path.resolve()),
        "filename": path.name,
        "external_id": external_id_from_filename(path.name),
        "sha256": sha256,
        "status": "ok",
        "error": None,
        "doc_type": extracted.doc_type,
        "date_raw": extracted.date_raw,
        "date_iso": extracted.date_iso,
        "location": extracted.location,
        "pages": extracted.pages,
        "is_lab_report": None
        if extracted.is_lab_report is None
        else int(extracted.is_lab_report),
        "doctor": extracted.doctor,
        "patient": extracted.patient,
        "institute": extracted.institute,
        "doctor_norm": extracted.doctor_norm,
        "patient_norm": extracted.patient_norm,
        "institute_norm": extracted.institute_norm,
        "medicines_json": json.dumps(extracted.medicines, ensure_ascii=False),
        "tests_json": json.dumps(extracted.tests, ensure_ascii=False),
        "raw_json": json.dumps(payload, ensure_ascii=False),
        "extracted_at": utc_now_iso(),
    }


def _error_fields(path: Path, sha256: str, message: str) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "filename": path.name,
        "external_id": external_id_from_filename(path.name),
        "sha256": sha256,
        "status": "error",
        "error": message,
        "doc_type": None,
        "date_raw": None,
        "date_iso": None,
        "location": None,
        "pages": None,
        "is_lab_report": None,
        "doctor": None,
        "patient": None,
        "institute": None,
        "doctor_norm": None,
        "patient_norm": None,
        "institute_norm": None,
        "medicines_json": None,
        "tests_json": None,
        "raw_json": None,
        "extracted_at": utc_now_iso(),
    }


def ingest_one(
    path: Path,
    db: Database,
    client: ExtractClient,
    settings: Settings,
    *,
    force: bool = False,
) -> dict[str, Any]:
    path = path.resolve()
    existing = db.get_by_path(str(path))
    if existing and existing.status == "ok" and not force:
        return {"path": str(path), "status": "skipped", "doc_id": existing.id}

    sha256 = sha256_file(path)
    try:
        payload = client.extract(path)
        fields = document_fields_from_extract(path, sha256, payload, settings)
        doc = db.upsert_document(fields)
        return {"path": str(path), "status": "ok", "doc_id": doc.id}
    except ExtractError as exc:
        doc = db.upsert_document(_error_fields(path, sha256, str(exc)))
        return {"path": str(path), "status": "error", "doc_id": doc.id, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 — record unexpected failures for resume
        doc = db.upsert_document(_error_fields(path, sha256, str(exc)))
        return {"path": str(path), "status": "error", "doc_id": doc.id, "error": str(exc)}


def ingest_folder(
    folder: Path | str,
    *,
    settings: Settings | None = None,
    db: Database | None = None,
    client: ExtractClient | None = None,
    workers: int = 4,
    force: bool = False,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    settings = settings or load_settings()
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"Folder not found: {folder}")

    owns_db = db is None
    db = db or Database(settings.db_path)
    client = client or ExtractClient(settings.extract_url, settings.extract_api_key)

    files = iter_source_files(folder)
    summary = {"total": len(files), "ok": 0, "error": 0, "skipped": 0, "results": []}

    def _run(path: Path) -> dict[str, Any]:
        return ingest_one(path, db, client, settings, force=force)

    try:
        workers = max(1, workers)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_run, path): path for path in files}
            for future in as_completed(futures):
                result = future.result()
                summary["results"].append(result)
                status = result["status"]
                if status in summary:
                    summary[status] += 1
                if progress:
                    progress(result)
    finally:
        if owns_db:
            db.close()

    return summary
