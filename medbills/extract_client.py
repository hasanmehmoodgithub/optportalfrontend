"""Client for the document extraction API."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx


class ExtractError(Exception):
    """Raised when extraction fails after retries."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ExtractClient:
    def __init__(
        self,
        url: str,
        api_key: str | None,
        *,
        timeout: float = 120.0,
        max_retries: int = 4,
    ) -> None:
        self.url = url
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def extract(self, path: Path | str) -> dict[str, Any]:
        path = Path(path)
        if not path.is_file():
            raise ExtractError(f"File not found: {path}")

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                with path.open("rb") as handle:
                    files = {"file": (path.name, handle)}
                    with httpx.Client(timeout=self.timeout) as client:
                        response = client.post(
                            self.url,
                            headers=self._headers(),
                            files=files,
                        )
                if response.status_code == 429 or response.status_code >= 500:
                    raise ExtractError(
                        f"Extract API temporary error {response.status_code}: {response.text[:300]}",
                        status_code=response.status_code,
                    )
                if response.status_code >= 400:
                    raise ExtractError(
                        f"Extract API error {response.status_code}: {response.text[:500]}",
                        status_code=response.status_code,
                    )
                data = response.json()
                if not isinstance(data, dict):
                    raise ExtractError("Extract API returned non-object JSON")
                return data
            except (httpx.TransportError, ExtractError) as exc:
                # Only retry transport / 429 / 5xx.
                retryable = isinstance(exc, httpx.TransportError) or (
                    isinstance(exc, ExtractError)
                    and exc.status_code is not None
                    and (exc.status_code == 429 or exc.status_code >= 500)
                )
                last_error = exc
                if not retryable or attempt >= self.max_retries:
                    break
                time.sleep(min(2**attempt, 16))

        assert last_error is not None
        if isinstance(last_error, ExtractError):
            raise last_error
        raise ExtractError(f"Extract API network error: {last_error}") from last_error
