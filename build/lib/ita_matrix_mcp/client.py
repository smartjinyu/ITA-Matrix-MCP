"""HTTP client for the private ITA Matrix web API."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from curl_cffi import requests

from .constants import API_BASE_URL, API_KEY, DEFAULT_HEADERS


JsonObject = dict[str, Any]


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
    """Direct REST client for endpoints exposed by the Matrix web app."""

    api_key: str = API_KEY
    base_url: str = API_BASE_URL
    timeout_seconds: float = 90.0
    impersonate: str = "chrome"
    max_retries: int = 2
    retry_backoff_seconds: float = 0.5

    def _url(self, path: str) -> str:
        path = path if path.startswith("/") else f"/{path}"
        return f"{self.base_url.rstrip('/')}{path}"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = dict(DEFAULT_HEADERS)
        if extra:
            headers.update(extra)
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        query_params: JsonObject | None = None,
        body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        params = {"key": self.api_key}
        if query_params:
            params.update({k: v for k, v in query_params.items() if v is not None})

        response = self._perform_request(method, path, params=params, body=body, headers=headers)
        content_type = response.headers.get("content-type", "")
        payload: Any
        if "application/json" in content_type:
            payload = response.json()
        else:
            payload = response.text

        if response.status_code >= 400:
            message = self._error_message(payload) or f"ITA Matrix API returned HTTP {response.status_code}"
            raise ItaMatrixApiError(message, status_code=response.status_code, payload=payload)

        if isinstance(payload, dict) and "error" in payload:
            message = self._error_message(payload) or "ITA Matrix API returned an error payload"
            raise ItaMatrixApiError(message, status_code=response.status_code, payload=payload)

        return payload

    def _perform_request(
        self,
        method: str,
        path: str,
        *,
        params: JsonObject,
        body: Any,
        headers: dict[str, str] | None,
    ) -> requests.Response:
        for attempt in range(self.max_retries + 1):
            try:
                return requests.request(
                    method.upper(),
                    self._url(path),
                    params=params,
                    json=body,
                    headers=self._headers(headers),
                    impersonate=self.impersonate,
                    timeout=self.timeout_seconds,
                )
            except requests.RequestsError as exc:
                if attempt >= self.max_retries:
                    raise ItaMatrixApiError(f"ITA Matrix API network error: {exc}", status_code=None) from exc
                time.sleep(self.retry_backoff_seconds * (2**attempt))
        raise AssertionError("unreachable")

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
