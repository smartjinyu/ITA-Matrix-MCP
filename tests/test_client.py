import os
import unittest
from unittest.mock import MagicMock, patch

from curl_cffi import requests

from ita_matrix_mcp.client import ItaMatrixApiError, ItaMatrixClient


class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, text: str = "", content_type: str = "application/json"):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.headers = {"content-type": content_type}

    def json(self):
        return self._payload


class ClientTests(unittest.TestCase):
    def test_request_retries_transient_curl_errors(self) -> None:
        client = ItaMatrixClient(max_retries=1, retry_backoff_seconds=0)
        calls = {"count": 0}

        def flaky_send(*args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise requests.RequestsError("temporary TLS failure")
            return FakeResponse(200, {"ok": True})

        with patch.object(ItaMatrixClient, "_send_http_request", side_effect=flaky_send):
            self.assertEqual(client.request("GET", "/v1/currencies"), {"ok": True})

        self.assertEqual(calls["count"], 2)

    def test_request_retries_http_503_and_429(self) -> None:
        client = ItaMatrixClient(max_retries=2, retry_backoff_seconds=0)
        responses = [
            FakeResponse(503, {"error": {"message": "Backend unavailable"}}),
            FakeResponse(429, {"error": {"message": "Rate limited"}}),
            FakeResponse(200, {"currencies": []}),
        ]

        with patch.object(ItaMatrixClient, "_send_http_request", side_effect=responses) as mock_send:
            result = client.request("GET", "/v1/currencies")

        self.assertEqual(result, {"currencies": []})
        self.assertEqual(mock_send.call_count, 3)

    def test_request_retries_transient_matrix_json_error_on_200(self) -> None:
        client = ItaMatrixClient(max_retries=1, retry_backoff_seconds=0)
        responses = [
            FakeResponse(200, {"error": {"message": "The service is currently unavailable."}}),
            FakeResponse(200, {"solutionSet": "ok-set"}),
        ]

        with patch.object(ItaMatrixClient, "_send_http_request", side_effect=responses) as mock_send:
            result = client.request("POST", "/v1/search", body={})

        self.assertEqual(result, {"solutionSet": "ok-set"})
        self.assertEqual(mock_send.call_count, 2)

    def test_request_does_not_retry_non_transient_400(self) -> None:
        client = ItaMatrixClient(max_retries=2, retry_backoff_seconds=0, auto_discover_key=False)
        responses = [
            FakeResponse(400, {"error": {"message": "Invalid airport code"}}),
        ]

        with patch.object(ItaMatrixClient, "_send_http_request", side_effect=responses) as mock_send:
            with self.assertRaises(ItaMatrixApiError) as ctx:
                client.request("POST", "/v1/search", body={})

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(mock_send.call_count, 1)

    def test_auto_discovers_api_key_on_invalid_key_error(self) -> None:
        old_key = "AIzaSyOldExpiredKey00000000000000000000"
        new_key = "AIzaSyFreshDiscoveredKey111111111111111"
        client = ItaMatrixClient(
            api_key=old_key,
            max_retries=0,
            retry_backoff_seconds=0,
            auto_discover_key=True,
        )

        seen_keys: list[str] = []

        def fake_send(method, url, *, params, json, headers, timeout):
            seen_keys.append(params["key"])
            if params["key"] == old_key:
                return FakeResponse(
                    400,
                    {
                        "error": {
                            "message": "API key not valid. Please pass a valid API key.",
                            "details": [{"reason": "API_KEY_INVALID"}],
                        }
                    },
                )
            return FakeResponse(200, {"currencies": ["USD"]})

        with (
            patch.object(ItaMatrixClient, "_send_http_request", side_effect=fake_send),
            patch.object(ItaMatrixClient, "discover_api_key", return_value=new_key) as mock_discover,
        ):
            result = client.request("GET", "/v1/currencies")

        self.assertEqual(result, {"currencies": ["USD"]})
        self.assertEqual(seen_keys, [old_key, new_key])
        self.assertEqual(client.api_key, new_key)
        mock_discover.assert_called_once()

    def test_discover_api_key_parses_alkali_bundle(self) -> None:
        fresh_key = "AIzaSyFreshDiscoveredKey123456789012345"
        client = ItaMatrixClient(api_key="AIzaSyOldKey000000000000000000000000000")
        fake_session = MagicMock()
        fake_session.get.side_effect = [
            FakeResponse(
                200,
                text='<script src="//www.gstatic.com/alkali/abc123.js"></script>',
                content_type="text/html",
            ),
            FakeResponse(
                200,
                text=f'var cfg = {{apiKey: "{fresh_key}"}};',
                content_type="application/javascript",
            ),
        ]

        with patch.object(ItaMatrixClient, "_get_session", return_value=fake_session):
            discovered = client.discover_api_key()

        self.assertEqual(discovered, fresh_key)

    def test_thread_local_session_pooling_and_close(self) -> None:
        client = ItaMatrixClient()
        fake_session = MagicMock()
        with patch("ita_matrix_mcp.client.requests.Session", return_value=fake_session) as session_cls:
            s1 = client._get_session()
            s2 = client._get_session()

        self.assertIs(s1, s2)
        session_cls.assert_called_once_with(impersonate="chrome")
        client.close()
        fake_session.close.assert_called_once()

    def test_api_key_env_override(self) -> None:
        with patch.dict(os.environ, {"ITA_MATRIX_API_KEY": "AIzaSyCustomEnvOverrideKey1234567890123"}):
            client = ItaMatrixClient()
        self.assertEqual(client.api_key, "AIzaSyCustomEnvOverrideKey1234567890123")


if __name__ == "__main__":
    unittest.main()
