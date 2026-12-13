"""HTTP client for the private ITA Matrix web API."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from curl_cffi import requests

from .constants import API_BASE_URL, API_KEY, DEFAULT_HEADERS

logger = logging.getLogger(__name__)

JsonObject = dict[str, Any]

MATRIX_WEB_URL = "https://matrix.itasoftware.com/"
_ALKALI_BUNDLE_RE = re.compile(r'src="(//www\.gstatic\.com/alkali/[^"]+\.js)"')
_API_KEY_RE = re.compile(r"AIza[0-9A-Za-z_-]{35}")

TRANSIENT_HTTP_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_TRANSIENT_ERROR_SUBSTRINGS = (
    "service is currently unavailable",
    "temporarily unavailable",
    "deadline exceeded",
    "resource exhausted",
    "try again",
    "backend error",
)
_TRANSIENT_ERROR_STATUSES = frozenset({"UNAVAILABLE", "DEADLINE_EXCEEDED", "RESOURCE_EXHAUSTED", "INTERNAL"})
_KEY_ERROR_SUBSTRINGS = (
    "api key not valid",
    "api_key_invalid",
    "api key expired",
    "invalid api key",
)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning("Invalid float for %s=%r; using default %s", name, raw, default)
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning("Invalid int for %s=%r; using default %s", name, raw, default)
        return default


class ItaMatrixApiError(RuntimeError):
    """Raised when the ITA Matrix API returns an error response."""

    def __init__(self, message: str, *, status_code: int | None = None, payload: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload

    def to_dict(self) -> JsonObject:
        return {
            "error": str(self),
            "status_code": self.status_code,
            "payload": self.payload,
        }


@dataclass(slots=True)
class ItaMatrixClient:
    """Direct REST client for endpoints exposed by the Matrix web app.

    Uses thread-local `curl_cffi.requests.Session` instances for HTTP/2 + TLS
    connection pooling without cross-thread libcurl handle contention.
    """

    api_key: str = field(default_factory=lambda: os.environ.get("ITA_MATRIX_API_KEY") or API_KEY)
    base_url: str = field(default_factory=lambda: os.environ.get("ITA_MATRIX_BASE_URL") or API_BASE_URL)
    timeout_seconds: float = field(default_factory=lambda: _env_float("ITA_MATRIX_TIMEOUT_SECONDS", 90.0))
    impersonate: str = "chrome"
    max_retries: int = field(default_factory=lambda: _env_int("ITA_MATRIX_MAX_RETRIES", 2))
    retry_backoff_seconds: float = field(default_factory=lambda: _env_float("ITA_MATRIX_RETRY_BACKOFF_SECONDS", 0.5))
    auto_discover_key: bool = field(default_factory=lambda: _env_bool("ITA_MATRIX_AUTO_DISCOVER_KEY", True))
    key_refresh_cooldown_seconds: float = 300.0
    web_url: str = MATRIX_WEB_URL

    _thread_local: threading.local = field(default_factory=threading.local, init=False, repr=False)
    _sessions_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _sessions: list[requests.Session] = field(default_factory=list, init=False, repr=False)
    _key_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _last_key_refresh: float = field(default=0.0, init=False, repr=False)

    def _get_session(self) -> requests.Session:
        session = getattr(self._thread_local, "session", None)
        if session is None:
            session = requests.Session(impersonate=self.impersonate)
            self._thread_local.session = session
            with self._sessions_lock:
                self._sessions.append(session)
        return session

    def close(self) -> None:
        """Close all pooled thread-local HTTP sessions."""

        with self._sessions_lock:
            sessions = list(self._sessions)
            self._sessions.clear()
        for session in sessions:
            try:
                session.close()
            except Exception:
                pass
        if hasattr(self._thread_local, "session"):
            delattr(self._thread_local, "session")

    def _url(self, path: str) -> str:
        path = path if path.startswith("/") else f"/{path}"
        return f"{self.base_url.rstrip('/')}{path}"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = dict(DEFAULT_HEADERS)
        if extra:
            headers.update(extra)
        return headers

    def discover_api_key(self) -> str | None:
        """Scrape the live ITA Matrix Alkali JS bundle for the active public API key."""

        session = self._get_session()
        timeout = min(self.timeout_seconds, 20.0)
        try:
            page = session.get(self.web_url, timeout=timeout)
            if page.status_code >= 400:
                logger.warning("Failed to fetch Matrix web page for key discovery: HTTP %s", page.status_code)
                return None
            bundles = _ALKALI_BUNDLE_RE.findall(page.text)
            for bundle_path in bundles:
                bundle_url = f"https:{bundle_path}" if bundle_path.startswith("//") else bundle_path
                bundle = session.get(bundle_url, timeout=timeout)
                if bundle.status_code >= 400:
                    continue
                keys = _API_KEY_RE.findall(bundle.text)
                if keys:
                    # Prefer a key different from the currently failing one if multiple exist.
                    for candidate in keys:
                        if candidate != self.api_key:
                            return candidate
                    return keys[0]
        except Exception as exc:
            logger.warning("API key auto-discovery failed: %s", exc)
        return None

    def _try_refresh_api_key(self, failed_key: str) -> bool:
        if not self.auto_discover_key:
            return False
        with self._key_lock:
            # Another thread may have already refreshed the key while we waited on the lock.
            if self.api_key != failed_key:
                return True
            now = time.monotonic()
            if self._last_key_refresh > 0 and (now - self._last_key_refresh) < self.key_refresh_cooldown_seconds:
                return False
            self._last_key_refresh = now
            discovered = self.discover_api_key()
            if discovered and discovered != failed_key:
                logger.info("Refreshed ITA Matrix public API key via auto-discovery.")
                self.api_key = discovered
                return True
            return False

    def request(
        self,
        method: str,
        path: str,
        *,
        query_params: JsonObject | None = None,
        body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        key_refreshed = False

        while True:
            used_key = self.api_key
            params: JsonObject = {"key": used_key}
            if query_params:
                params.update({k: v for k, v in query_params.items() if v is not None})

            response, payload = self._perform_request_with_retries(
                method,
                path,
                params=params,
                body=body,
                headers=headers,
            )

            if response.status_code >= 400:
                message = self._error_message(payload) or f"ITA Matrix API returned HTTP {response.status_code}"
                if (
                    not key_refreshed
                    and response.status_code in {400, 403}
                    and self._is_api_key_error(payload, message)
                    and self._try_refresh_api_key(used_key)
                ):
                    key_refreshed = True
                    continue
                raise ItaMatrixApiError(message, status_code=response.status_code, payload=payload)

            if isinstance(payload, dict) and "error" in payload:
                message = self._error_message(payload) or "ITA Matrix API returned an error payload"
                raise ItaMatrixApiError(message, status_code=response.status_code, payload=payload)

            return payload

    def _perform_request_with_retries(
        self,
        method: str,
        path: str,
        *,
        params: JsonObject,
        body: Any,
        headers: dict[str, str] | None,
    ) -> tuple[requests.Response, Any]:
        for attempt in range(self.max_retries + 1):
            try:
                response = self._send_http_request(
                    method.upper(),
                    self._url(path),
                    params=params,
                    json=body,
                    headers=self._headers(headers),
                    timeout=self.timeout_seconds,
                )
            except requests.RequestsError as exc:
                if attempt >= self.max_retries:
                    raise ItaMatrixApiError(f"ITA Matrix API network error: {exc}", status_code=None) from exc
                self._sleep_backoff(attempt)
                continue

            payload = self._decode_response(response)

            if attempt < self.max_retries and self._is_transient_response(response.status_code, payload):
                logger.warning(
                    "Transient ITA Matrix response on %s %s (HTTP %s, attempt %d/%d); retrying.",
                    method.upper(),
                    path,
                    response.status_code,
                    attempt + 1,
                    self.max_retries + 1,
                )
                self._sleep_backoff(attempt)
                continue

            return response, payload

        raise AssertionError("unreachable")

    def _send_http_request(
        self,
        method: str,
        url: str,
        *,
        params: JsonObject,
        json: Any,
        headers: dict[str, str],
        timeout: float,
    ) -> requests.Response:
        session = self._get_session()
        return session.request(
            method,
            url,
            params=params,
            json=json,
            headers=headers,
            impersonate=self.impersonate,
            timeout=timeout,
        )

    def _sleep_backoff(self, attempt: int) -> None:
        delay = self.retry_backoff_seconds * (2**attempt)
        if delay > 0:
            time.sleep(delay)

    @staticmethod
    def _decode_response(response: requests.Response) -> Any:
        content_type = response.headers.get("content-type", "")
        if "application/json" in content_type:
            try:
                return response.json()
            except ValueError:
                return response.text
        return response.text

    @classmethod
    def _is_transient_response(cls, status_code: int, payload: Any) -> bool:
        if status_code in TRANSIENT_HTTP_STATUS_CODES:
            return True
        if isinstance(payload, dict) and "error" in payload:
            error = payload.get("error")
            if isinstance(error, dict):
                status = str(error.get("status") or "").upper()
                if status in _TRANSIENT_ERROR_STATUSES:
                    return True
            message = (cls._error_message(payload) or "").lower()
            return any(token in message for token in _TRANSIENT_ERROR_SUBSTRINGS)
        return False

    @classmethod
    def _is_api_key_error(cls, payload: Any, message: str) -> bool:
        combined = message.lower()
        if any(token in combined for token in _KEY_ERROR_SUBSTRINGS):
            return True
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                for detail in error.get("details") or []:
                    if isinstance(detail, dict) and str(detail.get("reason") or "").upper() == "API_KEY_INVALID":
                        return True
        return False

    @staticmethod
    def _error_message(payload: Any) -> str | None:
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                return error.get("message") or error.get("status")
            if isinstance(error, str):
                return error
            if isinstance(payload.get("message"), str):
                return payload["message"]
        if isinstance(payload, str):
            return payload[:500]
        return None

    def list_currencies(self, *, page_size: int | None = None, page_token: str | None = None) -> Any:
        return self.request(
            "GET",
            "/v1/currencies",
            query_params={"pageSize": page_size, "pageToken": page_token},
        )

    def get_location_code(self, location_type: str, code: str) -> Any:
        return self.request(
            "GET",
            f"/v1/locationTypes/{_path_part(location_type)}/locationCodes/{_path_part(code.upper())}",
        )

    def autocomplete_locations(
        self,
        location_type: str,
        partial_name: str,
        *,
        page_size: int = 10,
        page_token: str | None = None,
    ) -> Any:
        return self.request(
            "GET",
            f"/v1/locationTypes/{_path_part(location_type)}/partialNames/{_path_part(partial_name)}/locations",
            query_params={"pageSize": page_size, "pageToken": page_token},
        )

    def find_airports_near_coords(
        self,
        latitude: float,
        longitude: float,
        *,
        radius: float,
        units: str = "MI",
    ) -> Any:
        return self.request(
            "POST",
            "/v1/geosearch/findairportsnearcoords",
            body={
                "latitude": latitude,
                "longitude": longitude,
                "radius": radius,
                "units": units,
            },
        )

    def search(self, request_body: JsonObject) -> Any:
        return self.request("POST", "/v1/search", body=strip_none(request_body))

    def summarize(self, request_body: JsonObject) -> Any:
        return self.request("POST", "/v1/summarize", body=strip_none(request_body))


def strip_none(value: Any) -> Any:
    """Recursively remove None values while preserving falsey API values."""

    if isinstance(value, dict):
        return {k: strip_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [strip_none(v) for v in value]
    return value


def _path_part(value: str) -> str:
    return quote(str(value), safe="")
