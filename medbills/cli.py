"""Command-line interface: ingest, check, stats, show."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from medbills.check import check_document
from medbills.config import load_settings
from medbills.db import Database
from medbills.ingest import ingest_folder


def _print_json(payload: object) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


def cmd_ingest(args: argparse.Namespace) -> int:
    settings = load_settings()
    if args.db:
        from dataclasses import replace

        settings = replace(settings, db_path=Path(args.db))

    def progress(result: dict) -> None:
        status = result.get("status")
        path = result.get("path")
        if status == "ok":
            print(f"[ok]      {path} -> doc {result.get('doc_id')}", file=sys.stderr)
        elif status == "skipped":
            print(f"[skip]    {path}", file=sys.stderr)
        else:
            print(
                f"[error]   {path}: {result.get('error')}",
                file=sys.stderr,
            )

    summary = ingest_folder(
        args.folder,
        settings=settings,
        workers=args.workers,
        force=args.force,
        progress=progress,
    )
    _print_json(
        {
            "total": summary["total"],
            "ok": summary["ok"],
            "error": summary["error"],
            "skipped": summary["skipped"],
        }
    )
    return 0 if summary["error"] == 0 else 1


def cmd_check(args: argparse.Namespace) -> int:
    settings = load_settings()
    if args.db:
        from dataclasses import replace

        settings = replace(settings, db_path=Path(args.db))

    result = check_document(
        args.file,
        settings=settings,
        store=not args.no_store,
        threshold=args.threshold,
    )
    _print_json(result.to_dict())
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    settings = load_settings()
    db_path = Path(args.db) if args.db else settings.db_path
    db = Database(db_path)
    try:
        _print_json(db.stats())
    finally:
        db.close()
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    settings = load_settings()
    db_path = Path(args.db) if args.db else settings.db_path
    db = Database(db_path)
    try:
        doc = db.get_by_id(args.doc_id)
        if doc is None:
            print(f"Document {args.doc_id} not found", file=sys.stderr)
            return 1
        payload = doc.to_public_dict(include_lists=True)
        if doc.raw_json:
            try:
                payload["raw"] = json.loads(doc.raw_json)
            except json.JSONDecodeError:
                payload["raw"] = doc.raw_json
        _print_json(payload)
    finally:
        db.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="medbills",
        description="Medical bills verification: extract, candidate filter, image match",
    )
    parser.add_argument("--db", help="Override MEDBILLS_DB path")
    sub = parser.add_subparsers(dest="command", required=True)

    ingest_p = sub.add_parser("ingest", help="Extract every file in a folder into the DB")
    ingest_p.add_argument("folder", help="Source folder of images/PDFs")
    ingest_p.add_argument("--workers", type=int, default=4, help="Parallel extract workers")
    ingest_p.add_argument(
        "--force",
        action="store_true",
        help="Re-extract even when a successful row already exists",
    )
    ingest_p.set_defaults(func=cmd_ingest)

    check_p = sub.add_parser("check", help="Check one document for duplicates")
    check_p.add_argument("file", help="Image or PDF to check")
    check_p.add_argument(
        "--no-store",
        action="store_true",
        help="Do not add the query document to the DB after the check",
    )
    check_p.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Override MEDBILLS_MATCH_THRESHOLD for this run",
    )
    check_p.set_defaults(func=cmd_check)

    stats_p = sub.add_parser("stats", help="Print database counts")
    stats_p.set_defaults(func=cmd_stats)

    show_p = sub.add_parser("show", help="Show one stored document")
    show_p.add_argument("doc_id", type=int)
    show_p.set_defaults(func=cmd_show)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
