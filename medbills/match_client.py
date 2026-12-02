"""Client for the image matching API."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx


class MatchError(Exception):
    """Raised when the image matching API fails after retries."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class MatchClient:
    def __init__(
        self,
        url: str,
        api_key: str | None,
        *,
        top_k: int = 5,
        timeout: float = 180.0,
        max_retries: int = 3,
    ) -> None:
        self.url = url
        self.api_key = api_key
        self.top_k = top_k
        self.timeout = timeout
        self.max_retries = max_retries

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def match(
        self,
        query_path: Path | str,
        candidate_paths: list[tuple[str, Path]],
    ) -> dict[str, Any]:
        """
        Compare ``query_path`` against candidates.

        ``candidate_paths`` is a list of ``(upload_name, filesystem_path)``.
        Upload names should be ``<db_id>.<ext>`` so response ``source`` maps
        back to a documents row.
        """
        query_path = Path(query_path)
        if not query_path.is_file():
            raise MatchError(f"Query file not found: {query_path}")
        if not candidate_paths:
            return {"query": query_path.name, "count": 0, "results": [], "errors": []}

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                files: list[tuple[str, tuple[str, Any]]] = []
                opened = []
                try:
                    q_handle = query_path.open("rb")
                    opened.append(q_handle)
                    files.append(("query", (query_path.name, q_handle)))
                    for upload_name, cand_path in candidate_paths:
                        handle = Path(cand_path).open("rb")
                        opened.append(handle)
                        files.append(("images", (upload_name, handle)))

                    params = {"top_k": self.top_k}
                    with httpx.Client(timeout=self.timeout) as client:
                        response = client.post(
                            self.url,
                            headers=self._headers(),
                            params=params,
                            files=files,
                        )
                finally:
                    for handle in opened:
                        handle.close()

                if response.status_code == 429 or response.status_code >= 500:
                    raise MatchError(
                        f"Match API temporary error {response.status_code}: {response.text[:300]}",
                        status_code=response.status_code,
                    )
                if response.status_code >= 400:
                    raise MatchError(
                        f"Match API error {response.status_code}: {response.text[:500]}",
                        status_code=response.status_code,
                    )
                data = response.json()
                if not isinstance(data, dict):
                    raise MatchError("Match API returned non-object JSON")
                return data
            except (httpx.TransportError, MatchError) as exc:
                retryable = isinstance(exc, httpx.TransportError) or (
                    isinstance(exc, MatchError)
                    and exc.status_code is not None
                    and (exc.status_code == 429 or exc.status_code >= 500)
                )
                last_error = exc
                if not retryable or attempt >= self.max_retries:
                    break
                time.sleep(min(2**attempt, 16))

        assert last_error is not None
        if isinstance(last_error, MatchError):
            raise last_error
        raise MatchError(f"Match API network error: {last_error}") from last_error
