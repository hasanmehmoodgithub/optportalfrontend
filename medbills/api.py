"""HTTP API for the frontend (FastAPI)."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import (
    Depends,
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from medbills.check import check_document
from medbills.config import Settings, load_settings, upsert_env_file
from medbills.db import Database
from medbills.ingest import SUPPORTED_SUFFIXES

_security = HTTPBearer(auto_error=False)
_WEB_DIR = Path(__file__).resolve().parent / "web"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(
        title="Medical Bills Verification",
        version="0.1.0",
        description="Extract, candidate-filter and image-match medical documents.",
    )
    app.state.settings = settings
    app.state.db = Database(settings.db_path)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def get_settings() -> Settings:
        return app.state.settings

    def get_db() -> Database:
        return app.state.db

    def require_auth(
        credentials: HTTPAuthorizationCredentials | None = Depends(_security),
        cfg: Settings = Depends(get_settings),
    ) -> None:
        if not cfg.server_token:
            return
        if (
            credentials is None
            or credentials.scheme.lower() != "bearer"
            or credentials.credentials != cfg.server_token
        ):
            raise HTTPException(status_code=401, detail="Invalid or missing token")

    @app.on_event("shutdown")
    def _shutdown() -> None:
        app.state.db.close()

    class KeySettingsPayload(BaseModel):
        api_key: str | None = Field(
            default=None,
            description="Shared key for extract + match (MEDBILLS_API_KEY)",
        )
        extract_api_key: str | None = None
        match_api_key: str | None = None

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/settings")
    def get_settings_status(cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
        return {
            "extract_key_configured": cfg.extract_key_configured,
            "match_key_configured": cfg.match_key_configured,
            "server_token_required": bool(cfg.server_token),
            "extract_url": cfg.extract_url,
            "match_url": cfg.match_url,
        }

    @app.post("/settings/keys")
    def save_api_keys(payload: KeySettingsPayload) -> dict[str, Any]:
        """Persist upstream API keys to `.env` and hot-reload settings."""
        updates: dict[str, str] = {}
        if payload.api_key is not None and payload.api_key.strip():
            updates["MEDBILLS_API_KEY"] = payload.api_key.strip()
            os.environ["MEDBILLS_API_KEY"] = payload.api_key.strip()
        if payload.extract_api_key is not None and payload.extract_api_key.strip():
            updates["MEDBILLS_EXTRACT_API_KEY"] = payload.extract_api_key.strip()
            os.environ["MEDBILLS_EXTRACT_API_KEY"] = payload.extract_api_key.strip()
        if payload.match_api_key is not None and payload.match_api_key.strip():
            updates["MEDBILLS_MATCH_API_KEY"] = payload.match_api_key.strip()
            os.environ["MEDBILLS_MATCH_API_KEY"] = payload.match_api_key.strip()
        if not updates:
            raise HTTPException(status_code=400, detail="Provide at least one API key")
        upsert_env_file(updates)
        app.state.settings = load_settings(reload_dotenv=False)
        cfg = app.state.settings
        return {
            "saved": list(updates.keys()),
            "extract_key_configured": cfg.extract_key_configured,
            "match_key_configured": cfg.match_key_configured,
        }

    @app.get("/")
    def frontend_index() -> FileResponse:
        index = _WEB_DIR / "index.html"
        if not index.is_file():
            raise HTTPException(status_code=404, detail="Frontend not found")
        return FileResponse(index)

    if (_WEB_DIR / "assets").is_dir():
        app.mount(
            "/assets",
            StaticFiles(directory=str(_WEB_DIR / "assets")),
            name="assets",
        )

    @app.get("/stats", dependencies=[Depends(require_auth)])
    def stats(db: Database = Depends(get_db)) -> dict[str, Any]:
        return db.stats()

    @app.get("/flagged", dependencies=[Depends(require_auth)])
    def list_flagged(
        q: str | None = None,
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
        db: Database = Depends(get_db),
    ) -> dict[str, Any]:
        items = db.list_flagged(q=q, limit=limit, offset=offset)
        for item in items:
            item["detail_url"] = f"/flagged/{item['id']}"
            item["image_url"] = f"/flagged/{item['id']}/file"
            if item.get("matched_doc_id") is not None:
                item["matched_image_url"] = f"/documents/{item['matched_doc_id']}/file"
        return {
            "items": items,
            "limit": limit,
            "offset": offset,
            "count": len(items),
        }

    @app.get("/flagged/{flagged_id}", dependencies=[Depends(require_auth)])
    def get_flagged(flagged_id: int, db: Database = Depends(get_db)) -> dict[str, Any]:
        row = db.get_flagged(flagged_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Flagged record not found")
        item = dict(row)

        def _loads(value: Any, fallback: Any = None) -> Any:
            if not value:
                return fallback
            try:
                return json.loads(value)
            except (TypeError, json.JSONDecodeError):
                return fallback if fallback is not None else value

        item["extracted"] = _loads(item.get("extracted_json"), {})
        item["match"] = _loads(item.get("match_json"), None)
        item["medicines"] = _loads(item.get("medicines_json"), [])
        item["tests"] = _loads(item.get("tests_json"), [])
        item["agreeing_fields_list"] = _loads(item.get("agreeing_fields"), [])
        item["image_url"] = f"/flagged/{flagged_id}/file"
        if item.get("matched_doc_id") is not None:
            matched = db.get_by_id(int(item["matched_doc_id"]))
            item["matched_doc"] = matched.to_public_dict(include_lists=True) if matched else None
            item["matched_image_url"] = f"/documents/{item['matched_doc_id']}/file"
        return item

    @app.get("/flagged/{flagged_id}/file", dependencies=[Depends(require_auth)])
    def get_flagged_file(flagged_id: int, db: Database = Depends(get_db)) -> FileResponse:
        row = db.get_flagged(flagged_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Flagged record not found")
        path = Path(row["query_path"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Flagged file missing on disk")
        return FileResponse(path, filename=row["filename"])

    @app.get("/documents", dependencies=[Depends(require_auth)])
    def list_documents(
        q: str | None = None,
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
        db: Database = Depends(get_db),
    ) -> dict[str, Any]:
        docs = db.search_documents(q=q, limit=limit, offset=offset)
        total = db.count_documents(q=q)
        return {
            "items": [doc.to_public_dict() for doc in docs],
            "limit": limit,
            "offset": offset,
            "count": len(docs),
            "total": total,
        }

    @app.get("/documents/{doc_id}", dependencies=[Depends(require_auth)])
    def get_document(doc_id: int, db: Database = Depends(get_db)) -> dict[str, Any]:
        doc = db.get_by_id(doc_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document not found")
        return doc.to_public_dict(include_lists=True)

    @app.get("/documents/{doc_id}/file", dependencies=[Depends(require_auth)])
    def get_document_file(doc_id: int, db: Database = Depends(get_db)) -> FileResponse:
        doc = db.get_by_id(doc_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document not found")
        path = Path(doc.path)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Stored file missing on disk")
        return FileResponse(path, filename=doc.filename)

    @app.get("/checks", dependencies=[Depends(require_auth)])
    def list_checks(
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
        db: Database = Depends(get_db),
    ) -> dict[str, Any]:
        rows = db.list_checks(limit=limit, offset=offset)
        items = []
        for row in rows:
            item = dict(row)
            if item.get("result_json"):
                try:
                    item["result"] = json.loads(item["result_json"])
                except json.JSONDecodeError:
                    item["result"] = item["result_json"]
            items.append(item)
        return {"items": items, "limit": limit, "offset": offset, "count": len(items)}

    @app.get("/checks/{check_id}", dependencies=[Depends(require_auth)])
    def get_check(check_id: int, db: Database = Depends(get_db)) -> dict[str, Any]:
        row = db.get_check(check_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Check not found")
        item = dict(row)
        if item.get("result_json"):
            try:
                item["result"] = json.loads(item["result_json"])
            except json.JSONDecodeError:
                item["result"] = item["result_json"]
        return item

    @app.post("/check", dependencies=[Depends(require_auth)])
    async def run_check(
        request: Request,
        file: UploadFile = File(...),
        store: bool = Query(True),
        cfg: Settings = Depends(get_settings),
        db: Database = Depends(get_db),
    ) -> JSONResponse:
        filename = file.filename or "upload.bin"
        suffix = Path(filename).suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            raise HTTPException(
                status_code=415,
                detail=f"Unsupported file type: {suffix or '(none)'}",
            )

        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > cfg.max_upload_bytes:
            raise HTTPException(status_code=413, detail="File too large")

        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="Empty file")
        if len(data) > cfg.max_upload_bytes:
            raise HTTPException(status_code=413, detail="File too large")

        cfg.upload_dir.mkdir(parents=True, exist_ok=True)
        dest = cfg.upload_dir / f"{uuid.uuid4().hex}{suffix}"
        with dest.open("wb") as handle:
            handle.write(data)

        try:
            result = check_document(
                dest,
                settings=cfg,
                db=db,
                store=store,
            )
        except Exception as exc:  # noqa: BLE001
            # Keep the uploaded bytes for debugging when store was requested.
            if not store:
                dest.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        # Keep the upload when stored in the corpus or flagged as a duplicate.
        if result.stored_doc_id is None and result.flagged_id is None:
            dest.unlink(missing_ok=True)

        return JSONResponse(result.to_dict())

    return app
