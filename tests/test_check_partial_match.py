from pathlib import Path

from medbills.check import check_document
from medbills.config import Settings
from medbills.db import Database, utc_now_iso
from medbills.normalize import normalize_name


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


def _store_doc(db: Database, path: Path, *, doctor: str, institute: str, date_iso: str) -> int:
    doc = db.upsert_document(
        {
            "path": str(path),
            "filename": path.name,
            "external_id": None,
            "sha256": path.name + "-hash",
            "status": "ok",
            "error": None,
            "doc_type": "visit",
            "date_raw": "02/09/2026",
            "date_iso": date_iso,
            "location": None,
            "pages": 1,
            "is_lab_report": 0,
            "doctor": doctor,
            "patient": "RIAZ",
            "institute": institute,
            "doctor_norm": normalize_name(doctor),
            "patient_norm": "riaz",
            "institute_norm": normalize_name(institute),
            "medicines_json": "[]",
            "tests_json": "[]",
            "raw_json": "{}",
            "extracted_at": utc_now_iso(),
        }
    )
    return doc.id


def test_extract_only_query_match_only_partial_candidates(tmp_path: Path):
    db_path = tmp_path / "med.db"
    upload = tmp_path / "uploads"
    upload.mkdir()

    partial = tmp_path / "partial.jpg"
    unrelated = tmp_path / "other.jpg"
    query = tmp_path / "query.jpg"
    partial.write_bytes(b"partial-bytes")
    unrelated.write_bytes(b"other-bytes")
    query.write_bytes(b"query-bytes")

    db = Database(db_path)
    partial_id = _store_doc(
        db,
        partial,
        doctor="Ali Khan",
        institute="HOLY FAMILY HOSPITAL",
        date_iso="2026-09-02",
    )
    _store_doc(
        db,
        unrelated,
        doctor="Someone Else",
        institute="Different Clinic",
        date_iso="2020-01-01",
    )

    extract_paths: list[str] = []
    match_uploads: list[str] = []

    class TrackingExtract:
        def extract(self, path):  # noqa: ANN001
            extract_paths.append(str(path))
            # Only the query should reach here.
            assert Path(path).resolve() == query.resolve()
            return {
                "pages": 1,
                "fields": {
                    "type": "visit",
                    "date": "02/09/2026",
                    "doctor": "Ali Khan",
                    "patient": "RIAZ",
                    "institute": "HOLY FAMILY HOSPITAL",
                    "location": None,
                    "medicines": [],
                    "tests": [],
                    "is_lab_report": False,
                },
            }

    class TrackingMatch:
        def match(self, query_path, candidate_paths):  # noqa: ANN001
            assert Path(query_path).resolve() == query.resolve()
            for name, cand in candidate_paths:
                match_uploads.append(name)
                # Candidates must be existing stored files, not re-extracted.
                assert Path(cand).is_file()
            assert len(candidate_paths) == 1
            assert candidate_paths[0][0].startswith(f"{partial_id}.")
            return {
                "query": "query.jpg",
                "count": 1,
                "results": [
                    {
                        "rank": 1,
                        "name": candidate_paths[0][0],
                        "source": candidate_paths[0][0],
                        "page": None,
                        "confidence": 0.91,
                    }
                ],
                "errors": [],
            }

    result = check_document(
        query,
        settings=_settings(db_path, upload),
        db=db,
        extract_client=TrackingExtract(),  # type: ignore[arg-type]
        match_client=TrackingMatch(),  # type: ignore[arg-type]
        store=False,
    )

    assert extract_paths == [str(query.resolve())]
    assert len(match_uploads) == 1
    assert result.verdict == "duplicate"
    assert result.candidates_considered == 1
    assert result.best is not None
    assert result.best.doc_id == partial_id
    db.close()
