from pathlib import Path

from medbills.check import check_document
from medbills.config import Settings
from medbills.db import Database, utc_now_iso


def _settings(db_path: Path, upload_dir: Path) -> Settings:
    return Settings(
        extract_url="http://example/extract",
        match_url="http://example/match",
        extract_api_key=None,
        match_api_key=None,
        db_path=db_path,
        min_field_matches=2,
        name_similarity=0.85,
        date_tolerance_days=1,
        date_dayfirst=True,
        max_candidates=20,
        top_k=5,
        match_threshold=0.5,
        server_token=None,
        cors_origins=[],
        upload_dir=upload_dir,
        max_upload_mb=20,
    )


def test_byte_identical_is_duplicate_without_match_api(tmp_path: Path):
    db_path = tmp_path / "med.db"
    upload = tmp_path / "uploads"
    upload.mkdir()
    original = tmp_path / "orig.jpg"
    duplicate = tmp_path / "copy.jpg"
    payload = b"fake-image-bytes-123"
    original.write_bytes(payload)
    duplicate.write_bytes(payload)

    db = Database(db_path)
    doc = db.upsert_document(
        {
            "path": str(original),
            "filename": "orig.jpg",
            "external_id": None,
            "sha256": __import__("hashlib").sha256(payload).hexdigest(),
            "status": "ok",
            "error": None,
            "doc_type": "visit",
            "date_raw": "02/09/2026",
            "date_iso": "2026-09-02",
            "location": None,
            "pages": 1,
            "is_lab_report": 0,
            "doctor": None,
            "patient": "RIAZ",
            "institute": "HOLY FAMILY HOSPITAL",
            "doctor_norm": None,
            "patient_norm": "riaz",
            "institute_norm": "holy family hospital",
            "medicines_json": "[]",
            "tests_json": "[]",
            "raw_json": "{}",
            "extracted_at": utc_now_iso(),
        }
    )

    class BoomExtract:
        def extract(self, path):  # noqa: ANN001
            raise AssertionError("extract should not be required for sha short-circuit when store=false")

    class BoomMatch:
        def match(self, *args, **kwargs):  # noqa: ANN001
            raise AssertionError("match API must not be called for byte-identical files")

    settings = _settings(db_path, upload)
    result = check_document(
        duplicate,
        settings=settings,
        db=db,
        extract_client=BoomExtract(),  # type: ignore[arg-type]
        match_client=BoomMatch(),  # type: ignore[arg-type]
        store=False,
    )
    assert result.verdict == "duplicate"
    assert result.best is not None
    assert result.best.doc_id == doc.id
    assert result.best.match_type == "sha256"
    db.close()
