from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

log = logging.getLogger(__name__)

RETRY_STATUSES = {408, 425, 429, 500, 502, 503, 504}


class HttpError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class HttpClient:
    """Thin httpx wrapper with retries and exponential backoff on transient failures."""

    def __init__(
        self,
        timeout_seconds: float = 60.0,
        max_retries: int = 3,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client or httpx.Client(timeout=timeout_seconds, follow_redirects=True)
        self.max_retries = max_retries
        self._sleep = sleep

    def request_json(self, method: str, url: str, **kwargs: Any) -> Any:
        attempt = 0
        while True:
            try:
                response = self._client.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                if attempt >= self.max_retries:
                    raise HttpError(
                        f"{method} {_safe(url)} failed: {exc.__class__.__name__}"
                    ) from exc
                self._backoff(attempt, None)
                attempt += 1
                continue

            if response.status_code in RETRY_STATUSES and attempt < self.max_retries:
                self._backoff(attempt, response.headers.get("retry-after"))
                attempt += 1
                continue
            if response.status_code >= 400:
                raise HttpError(
                    f"{method} {_safe(url)} returned HTTP {response.status_code}",
                    status_code=response.status_code,
                    body=response.text[:500],
                )
            try:
                return response.json()
            except ValueError as exc:
                raise HttpError(f"{method} {_safe(url)} returned non-JSON content") from exc

    def get_json(self, url: str, **kwargs: Any) -> Any:
        return self.request_json("GET", url, **kwargs)

    def post_json(self, url: str, **kwargs: Any) -> Any:
        return self.request_json("POST", url, **kwargs)

    def close(self) -> None:
        self._client.close()

    def _backoff(self, attempt: int, retry_after: str | None) -> None:
        delay = 2.0**attempt
        if retry_after and retry_after.isdigit():
            delay = max(delay, float(retry_after))
        log.debug("retrying in %.1fs", delay)
        self._sleep(min(delay, 60.0))


def _safe(url: str) -> str:
    """Drop the query string, which may carry an API key."""
    return url.split("?", 1)[0]
