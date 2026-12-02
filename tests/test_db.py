from pathlib import Path

from medbills.db import Database, utc_now_iso


def test_upsert_and_search(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    try:
        doc = db.upsert_document(
            {
                "path": str(tmp_path / "a.jpg"),
                "filename": "a.jpg",
                "external_id": "1",
                "sha256": "deadbeef",
                "status": "ok",
                "error": None,
                "doc_type": "visit",
                "date_raw": "02/09/2026",
                "date_iso": "2026-09-02",
                "location": "RAWALPINDI",
                "pages": 1,
                "is_lab_report": 0,
                "doctor": None,
                "patient": "RIAZ AHMED",
                "institute": "HOLY FAMILY HOSPITAL",
                "doctor_norm": None,
                "patient_norm": "riaz ahmed",
                "institute_norm": "holy family hospital",
                "medicines_json": "[]",
                "tests_json": "[]",
                "raw_json": "{}",
                "extracted_at": utc_now_iso(),
            }
        )
        assert doc.id >= 1
        found = db.search_documents(q="HOLY")
        assert len(found) == 1
        twin = db.find_by_sha256("deadbeef")
        assert twin is not None and twin.id == doc.id
        stats = db.stats()
        assert stats["documents_ok"] == 1
    finally:
        db.close()
