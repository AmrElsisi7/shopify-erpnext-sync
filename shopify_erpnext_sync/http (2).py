"""A small JSON-over-HTTP helper built on urllib.

Only what the two APIs need: bearer/header auth, JSON bodies, a couple of
retries on the status codes that mean "try again later".
"""

from __future__ import annotations

import json
import logging
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional, Tuple

log = logging.getLogger(__name__)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class HttpError(Exception):
    """A request failed with a status code or a transport error."""

    def __init__(self, message: str, status: Optional[int] = None, body: str = "", url: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body
        self.url = url


def should_retry(status: int) -> bool:
    return status in RETRY_STATUSES


def retry_delay(attempt: int, backoff: float, retry_after: Optional[str] = None) -> float:
    """Seconds to wait before retry number ``attempt`` (1-based)."""
    if retry_after:
        try:
            return max(0.0, float(str(retry_after).strip()))
        except ValueError:
            pass
    return backoff * (2 ** max(0, attempt - 1))


def build_url(base: str, path: str = "", params: Optional[Dict[str, Any]] = None) -> str:
    url = base.rstrip("/") + (path or "")
    if params:
        clean = {k: v for k, v in params.items() if v is not None}
        if clean:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(clean)
    return url


class JsonHttp:
    """Minimal HTTP client returning decoded JSON plus response headers."""

    def __init__(
        self,
        timeout: int = 30,
        retries: int = 3,
        backoff: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        user_agent: str = "shopify-erpnext-sync/0.2 (+https://github.com/AmrElsisi7/shopify-erpnext-sync)",
    ) -> None:
        self.timeout = timeout
        self.retries = max(0, retries)
        self.backoff = backoff
        self._sleep = sleep
        self.user_agent = user_agent

    # -- transport ------------------------------------------------------
    def request(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        payload: Optional[Any] = None,
    ) -> Tuple[int, Dict[str, str], str]:
        body: Optional[bytes] = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
        send_headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        if body is not None:
            send_headers["Content-Type"] = "application/json"
        if headers:
            send_headers.update(headers)

        attempt = 0
        while True:
            attempt += 1
            request = urllib.request.Request(url, data=body, headers=send_headers, method=method.upper())
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    text = response.read().decode("utf-8", "replace")
                    return response.status, _lower_keys(dict(response.headers)), text
            except urllib.error.HTTPError as exc:
                text = ""
                try:
                    text = exc.read().decode("utf-8", "replace")
                except Exception:  # pragma: no cover - body already consumed
                    pass
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                if should_retry(exc.code) and attempt <= self.retries:
                    delay = retry_delay(attempt, self.backoff, retry_after)
                    log.warning("%s %s -> HTTP %s, retrying in %.1fs", method, url, exc.code, delay)
                    self._sleep(delay)
                    continue
                raise HttpError(
                    "%s %s failed with HTTP %s" % (method, url, exc.code),
                    status=exc.code,
                    body=text,
                    url=url,
                )
            except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
                if attempt <= self.retries:
                    delay = retry_delay(attempt, self.backoff)
                    log.warning("%s %s -> %s, retrying in %.1fs", method, url, exc, delay)
                    self._sleep(delay)
                    continue
                raise HttpError("%s %s failed: %s" % (method, url, exc), url=url)

    # -- JSON helpers ---------------------------------------------------
    def get_json(self, url: str, headers: Optional[Dict[str, str]] = None) -> Tuple[Any, Dict[str, str]]:
        status, response_headers, text = self.request("GET", url, headers=headers)
        return _decode(text, url, status), response_headers

    def post_json(self, url: str, payload: Any, headers: Optional[Dict[str, str]] = None) -> Tuple[Any, Dict[str, str]]:
        status, response_headers, text = self.request("POST", url, headers=headers, payload=payload)
        return _decode(text, url, status), response_headers

    def put_json(self, url: str, payload: Any, headers: Optional[Dict[str, str]] = None) -> Tuple[Any, Dict[str, str]]:
        status, response_headers, text = self.request("PUT", url, headers=headers, payload=payload)
        return _decode(text, url, status), response_headers


def _lower_keys(headers: Dict[str, str]) -> Dict[str, str]:
    return {str(key).lower(): value for key, value in headers.items()}


def _decode(text: str, url: str, status: int) -> Any:
    if not text.strip():
        return {}
    try:
        return json.loads(text)
    except ValueError:
        raise HttpError("expected JSON from %s, got %d bytes of something else" % (url, len(text)),
                        status=status, body=text[:500], url=url)
