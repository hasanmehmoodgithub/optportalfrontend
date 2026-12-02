"""SQLite persistence for extracted documents and runtime checks."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL UNIQUE,
    filename TEXT NOT NULL,
    external_id TEXT,
    sha256 TEXT NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    doc_type TEXT,
    date_raw TEXT,
    date_iso TEXT,
    location TEXT,
    pages INTEGER,
    is_lab_report INTEGER,
    doctor TEXT,
    patient TEXT,
    institute TEXT,
    doctor_norm TEXT,
    patient_norm TEXT,
    institute_norm TEXT,
    medicines_json TEXT,
    tests_json TEXT,
    raw_json TEXT,
    extracted_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents(sha256);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_documents_date_iso ON documents(date_iso);
CREATE INDEX IF NOT EXISTS idx_documents_doctor_norm ON documents(doctor_norm);
CREATE INDEX IF NOT EXISTS idx_documents_institute_norm ON documents(institute_norm);
CREATE INDEX IF NOT EXISTS idx_documents_patient_norm ON documents(patient_norm);

CREATE TABLE IF NOT EXISTS checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    query_path TEXT NOT NULL,
    query_sha256 TEXT NOT NULL,
    verdict TEXT NOT NULL,
    best_doc_id INTEGER,
    best_confidence REAL,
    candidates_count INTEGER NOT NULL DEFAULT 0,
    stored_doc_id INTEGER,
    result_json TEXT,
    FOREIGN KEY (best_doc_id) REFERENCES documents(id),
    FOREIGN KEY (stored_doc_id) REFERENCES documents(id)
);

CREATE INDEX IF NOT EXISTS idx_checks_created_at ON checks(created_at);

CREATE TABLE IF NOT EXISTS flagged (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    query_path TEXT NOT NULL,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    check_id INTEGER,
    matched_doc_id INTEGER,
    confidence REAL,
    match_type TEXT,
    verdict TEXT NOT NULL DEFAULT 'duplicate',
    agreeing_fields TEXT,
    doc_type TEXT,
    date_raw TEXT,
    date_iso TEXT,
    location TEXT,
    doctor TEXT,
    patient TEXT,
    institute TEXT,
    doctor_norm TEXT,
    patient_norm TEXT,
    institute_norm TEXT,
    medicines_json TEXT,
    tests_json TEXT,
    extracted_json TEXT,
    match_json TEXT,
    FOREIGN KEY (check_id) REFERENCES checks(id),
    FOREIGN KEY (matched_doc_id) REFERENCES documents(id)
);

CREATE INDEX IF NOT EXISTS idx_flagged_created_at ON flagged(created_at);
CREATE INDEX IF NOT EXISTS idx_flagged_sha256 ON flagged(sha256);
CREATE INDEX IF NOT EXISTS idx_flagged_matched_doc_id ON flagged(matched_doc_id);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class DocumentRow:
    id: int
    path: str
    filename: str
    external_id: str | None
    sha256: str
    status: str
    error: str | None
    doc_type: str | None
    date_raw: str | None
    date_iso: str | None
    location: str | None
    pages: int | None
    is_lab_report: bool | None
    doctor: str | None
    patient: str | None
    institute: str | None
    doctor_norm: str | None
    patient_norm: str | None
    institute_norm: str | None
    medicines_json: str | None
    tests_json: str | None
    raw_json: str | None
    extracted_at: str | None

    @property
    def medicines(self) -> list[Any]:
        if not self.medicines_json:
            return []
        return json.loads(self.medicines_json)

    @property
    def tests(self) -> list[Any]:
        if not self.tests_json:
            return []
        return json.loads(self.tests_json)

    def to_public_dict(self, *, include_lists: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "path": self.path,
            "filename": self.filename,
            "external_id": self.external_id,
            "sha256": self.sha256,
            "status": self.status,
            "error": self.error,
            "doc_type": self.doc_type,
            "date_raw": self.date_raw,
            "date_iso": self.date_iso,
            "location": self.location,
            "pages": self.pages,
            "is_lab_report": self.is_lab_report,
            "doctor": self.doctor,
            "patient": self.patient,
            "institute": self.institute,
            "extracted_at": self.extracted_at,
        }
        if include_lists:
            data["medicines"] = self.medicines
            data["tests"] = self.tests
        return data


def _row_to_document(row: sqlite3.Row) -> DocumentRow:
    lab = row["is_lab_report"]
    return DocumentRow(
        id=row["id"],
        path=row["path"],
        filename=row["filename"],
        external_id=row["external_id"],
        sha256=row["sha256"],
        status=row["status"],
        error=row["error"],
        doc_type=row["doc_type"],
        date_raw=row["date_raw"],
        date_iso=row["date_iso"],
        location=row["location"],
        pages=row["pages"],
        is_lab_report=None if lab is None else bool(lab),
        doctor=row["doctor"],
        patient=row["patient"],
        institute=row["institute"],
        doctor_norm=row["doctor_norm"],
        patient_norm=row["patient_norm"],
        institute_norm=row["institute_norm"],
        medicines_json=row["medicines_json"],
        tests_json=row["tests_json"],
        raw_json=row["raw_json"],
        extracted_at=row["extracted_at"],
    )


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def get_by_path(self, path: str) -> DocumentRow | None:
        cur = self._conn.execute("SELECT * FROM documents WHERE path = ?", (path,))
        row = cur.fetchone()
        return _row_to_document(row) if row else None

    def get_by_id(self, doc_id: int) -> DocumentRow | None:
        cur = self._conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
        row = cur.fetchone()
        return _row_to_document(row) if row else None

    def find_by_sha256(self, sha256: str, *, exclude_id: int | None = None) -> DocumentRow | None:
        if exclude_id is None:
            cur = self._conn.execute(
                "SELECT * FROM documents WHERE sha256 = ? AND status = 'ok' LIMIT 1",
                (sha256,),
            )
        else:
            cur = self._conn.execute(
                "SELECT * FROM documents WHERE sha256 = ? AND status = 'ok' AND id != ? LIMIT 1",
                (sha256, exclude_id),
            )
        row = cur.fetchone()
        return _row_to_document(row) if row else None

    def list_ok_documents(self) -> list[DocumentRow]:
        cur = self._conn.execute("SELECT * FROM documents WHERE status = 'ok'")
        return [_row_to_document(row) for row in cur.fetchall()]

    def count_documents(self, *, q: str | None = None) -> int:
        if q:
            like = f"%{q.strip()}%"
            cur = self._conn.execute(
                """
                SELECT COUNT(*) FROM documents
                WHERE filename LIKE ? OR doctor LIKE ? OR patient LIKE ?
                   OR institute LIKE ? OR location LIKE ? OR date_raw LIKE ?
                   OR external_id LIKE ?
                """,
                (like, like, like, like, like, like, like),
            )
        else:
            cur = self._conn.execute("SELECT COUNT(*) FROM documents")
        return int(cur.fetchone()[0])

    def search_documents(
        self,
        *,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[DocumentRow]:
        limit = max(1, min(limit, 500))
        offset = max(0, offset)
        if q:
            like = f"%{q.strip()}%"
            cur = self._conn.execute(
                """
                SELECT * FROM documents
                WHERE filename LIKE ? OR doctor LIKE ? OR patient LIKE ?
                   OR institute LIKE ? OR location LIKE ? OR date_raw LIKE ?
                   OR external_id LIKE ?
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """,
                (like, like, like, like, like, like, like, limit, offset),
            )
        else:
            cur = self._conn.execute(
                "SELECT * FROM documents ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            )
        return [_row_to_document(row) for row in cur.fetchall()]

    def upsert_document(self, fields: dict[str, Any]) -> DocumentRow:
        """Insert or replace a document keyed by absolute path."""
        path = fields["path"]
        existing = self.get_by_path(path)
        columns = [
            "path",
            "filename",
            "external_id",
            "sha256",
            "status",
            "error",
            "doc_type",
            "date_raw",
            "date_iso",
            "location",
            "pages",
            "is_lab_report",
            "doctor",
            "patient",
            "institute",
            "doctor_norm",
            "patient_norm",
            "institute_norm",
            "medicines_json",
            "tests_json",
            "raw_json",
            "extracted_at",
        ]
        values = [fields.get(col) for col in columns]
        if existing:
            assignments = ", ".join(f"{col} = ?" for col in columns if col != "path")
            params = [fields.get(col) for col in columns if col != "path"] + [path]
            self._conn.execute(
                f"UPDATE documents SET {assignments} WHERE path = ?",
                params,
            )
            self._conn.commit()
            doc = self.get_by_path(path)
            assert doc is not None
            return doc

        placeholders = ", ".join("?" for _ in columns)
        col_sql = ", ".join(columns)
        cur = self._conn.execute(
            f"INSERT INTO documents ({col_sql}) VALUES ({placeholders})",
            values,
        )
        self._conn.commit()
        doc = self.get_by_id(int(cur.lastrowid))
        assert doc is not None
        return doc

    def insert_check(self, fields: dict[str, Any]) -> int:
        cur = self._conn.execute(
            """
            INSERT INTO checks (
                created_at, query_path, query_sha256, verdict,
                best_doc_id, best_confidence, candidates_count,
                stored_doc_id, result_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fields.get("created_at") or utc_now_iso(),
                fields["query_path"],
                fields["query_sha256"],
                fields["verdict"],
                fields.get("best_doc_id"),
                fields.get("best_confidence"),
                fields.get("candidates_count", 0),
                fields.get("stored_doc_id"),
                fields.get("result_json"),
            ),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def get_check(self, check_id: int) -> dict[str, Any] | None:
        cur = self._conn.execute("SELECT * FROM checks WHERE id = ?", (check_id,))
        row = cur.fetchone()
        if not row:
            return None
        return dict(row)

    def list_checks(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 500))
        offset = max(0, offset)
        cur = self._conn.execute(
            "SELECT * FROM checks ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return [dict(row) for row in cur.fetchall()]

    def insert_flagged(self, fields: dict[str, Any]) -> int:
        cur = self._conn.execute(
            """
            INSERT INTO flagged (
                created_at, query_path, filename, sha256,
                check_id, matched_doc_id, confidence, match_type, verdict,
                agreeing_fields, doc_type, date_raw, date_iso, location,
                doctor, patient, institute,
                doctor_norm, patient_norm, institute_norm,
                medicines_json, tests_json, extracted_json, match_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fields.get("created_at") or utc_now_iso(),
                fields["query_path"],
                fields["filename"],
                fields["sha256"],
                fields.get("check_id"),
                fields.get("matched_doc_id"),
                fields.get("confidence"),
                fields.get("match_type"),
                fields.get("verdict") or "duplicate",
                fields.get("agreeing_fields"),
                fields.get("doc_type"),
                fields.get("date_raw"),
                fields.get("date_iso"),
                fields.get("location"),
                fields.get("doctor"),
                fields.get("patient"),
                fields.get("institute"),
                fields.get("doctor_norm"),
                fields.get("patient_norm"),
                fields.get("institute_norm"),
                fields.get("medicines_json"),
                fields.get("tests_json"),
                fields.get("extracted_json"),
                fields.get("match_json"),
            ),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def get_flagged(self, flagged_id: int) -> dict[str, Any] | None:
        cur = self._conn.execute("SELECT * FROM flagged WHERE id = ?", (flagged_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def list_flagged(
        self,
        *,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 500))
        offset = max(0, offset)
        if q:
            like = f"%{q.strip()}%"
            cur = self._conn.execute(
                """
                SELECT * FROM flagged
                WHERE filename LIKE ? OR doctor LIKE ? OR patient LIKE ?
                   OR institute LIKE ? OR date_raw LIKE ? OR sha256 LIKE ?
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """,
                (like, like, like, like, like, like, limit, offset),
            )
        else:
            cur = self._conn.execute(
                "SELECT * FROM flagged ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            )
        return [dict(row) for row in cur.fetchall()]

    def stats(self) -> dict[str, Any]:
        def count(sql: str, params: tuple[Any, ...] = ()) -> int:
            return int(self._conn.execute(sql, params).fetchone()[0])

        return {
            "documents_total": count("SELECT COUNT(*) FROM documents"),
            "documents_ok": count("SELECT COUNT(*) FROM documents WHERE status = 'ok'"),
            "documents_error": count("SELECT COUNT(*) FROM documents WHERE status = 'error'"),
            "checks_total": count("SELECT COUNT(*) FROM checks"),
            "checks_duplicate": count(
                "SELECT COUNT(*) FROM checks WHERE verdict = 'duplicate'"
            ),
            "flagged_total": count("SELECT COUNT(*) FROM flagged"),
            "db_path": str(self.path.resolve()),
        }
