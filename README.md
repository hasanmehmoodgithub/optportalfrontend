# Medical Bills Verification

Detects repeated or reused medical documents (prescriptions, visit slips, pharmacy and lab invoices) for reimbursement verification.

Pipeline:

1. **Extract** key fields from an image/PDF via the extraction API.
2. **Partial-match** those fields in a local SQLite database to build a short candidate list.
3. **Image-match** the new file against candidates via the matching API and return a verdict.

## Setup

```bash
cd "/Users/hasan/mobile team "
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Set API keys (shared or per-service):

```bash
export MEDBILLS_API_KEY='...'          # used for both APIs if the specific ones are unset
# or:
export MEDBILLS_EXTRACT_API_KEY='...'
export MEDBILLS_MATCH_API_KEY='...'
export MEDBILLS_SERVER_TOKEN='...'     # recommended for the HTTP API
```

Optional overrides are listed in section 7 of the specification (`MEDBILLS_DB`, `MEDBILLS_MATCH_THRESHOLD`, …).

## CLI

```bash
# Populate the DB from a folder (safe to re-run; retries previous errors)
python -m medbills ingest "/path/to/bills" --workers 4

# Check one new document
python -m medbills check new.jpg
python -m medbills check new.jpg --no-store --threshold 0.6

# Inspect
python -m medbills stats
python -m medbills show 17
```

## Web UI + HTTP API

```bash
uvicorn medbills.api:create_app --factory --port 8000
```

- Web app: [http://127.0.0.1:8000/](http://127.0.0.1:8000/) — upload/check, browse documents, check history
- Interactive API docs: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

Use the ⚙ control in the web UI to set a bearer token when `MEDBILLS_SERVER_TOKEN` is configured.

| Method | Path | Purpose |
|---|---|---|
| POST | `/check` | Multipart `file`; optional `?store=false` |
| GET | `/documents?q=&limit=&offset=` | Search stored documents |
| GET | `/documents/{id}` | One document |
| GET | `/documents/{id}/file` | Stored image/PDF |
| GET | `/checks`, `/checks/{id}` | Check history |
| GET | `/stats`, `/health` | Counts / liveness |

When `MEDBILLS_SERVER_TOKEN` is set, send `Authorization: Bearer <token>`.

## Verdicts

| Verdict | Meaning |
|---|---|
| `duplicate` | Best image confidence ≥ threshold, or byte-identical SHA-256 |
| `no_match` | Candidates scored, none reached the threshold |
| `no_candidates` | No stored document agreed on enough fields |
| `insufficient_fields` | Extract returned no doctor, date or institute |
| `extract_failed` | Extraction API failed |
| `match_failed` | Image matching API failed (field candidates still returned) |

## Tests

```bash
pytest
```

## Security

These are medical records. Set `MEDBILLS_SERVER_TOKEN`, serve the API over HTTPS, and restrict access to the SQLite file and the upload folder (`MEDBILLS_UPLOAD_DIR`). Stored source files must remain at their recorded paths so the matcher can read candidates at check time.
