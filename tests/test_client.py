import os
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from curl_cffi import requests

from ita_matrix_mcp.client import (
    ItaMatrixApiError,
    ItaMatrixClient,
    parse_proxy_list,
    redact_proxy_url,
)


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

        def fake_send(method, url, *, params, json, headers, timeout, proxy_url=None):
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

    def test_discover_api_key_prefers_production_matrix_key_over_other_bundle_keys(self) -> None:
        people_key = "AIzaSyBMkT3C6wEWAJmpaF6WXKs1W9CThdaYuq8"
        waa_key = "AIzaSyBGb5fGAyC-pRcRU6MUHb__b_vKha71HRE"
        qa_key = "AIzaSyAtYgaOtiI_lR5HgGHDpNZkKBFhp2YA4cE"
        prod_matrix_key = "AIzaSyBH1mte6BdKzvf0c2mYprkyvfHCRWmfX7g"
        uat_key = "AIzaSyBt5zVppRPyK7vl4Mi-n_ekUO-mxRSIAK4"
        bundle_js = (
            f'people("{people_key}"); waa="{waa_key}"; '
            f'j6.DEFAULT="{qa_key}",j6.matrix="{prod_matrix_key}",'
            f'j6["matrix-uat"]="{uat_key}"'
        )
        # Even when client already holds prod_matrix_key, discover_api_key must not return an unrelated key.
        client = ItaMatrixClient(api_key=prod_matrix_key)
        fake_session = MagicMock()
        fake_session.get.side_effect = [
            FakeResponse(
                200,
                text='<script src="//www.gstatic.com/alkali/prod.js"></script>',
                content_type="text/html",
            ),
            FakeResponse(200, text=bundle_js, content_type="application/javascript"),
        ]

        with patch.object(ItaMatrixClient, "_get_session", return_value=fake_session):
            discovered = client.discover_api_key()

        self.assertEqual(discovered, prod_matrix_key)

    def test_find_airports_near_coords_normalizes_and_validates_units(self) -> None:
        client = ItaMatrixClient(max_retries=0)
        captured: dict[str, object] = {}

        def fake_send(method, url, *, params, json, headers, timeout, proxy_url=None):
            captured["body"] = json
            return FakeResponse(200, {"locations": []})

        with patch.object(ItaMatrixClient, "_send_http_request", side_effect=fake_send):
            client.find_airports_near_coords(37.62, -122.38, radius=50, units=" mi ")

        self.assertEqual(captured["body"]["units"], "MI")
        with self.assertRaises(ValueError):
            client.find_airports_near_coords(37.62, -122.38, radius=50, units="NM")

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

    def test_proxy_list_parsing_and_credential_redaction(self) -> None:
        parsed = parse_proxy_list("http://user:secret@p1:8080, http://p2:8080\nhttp://p2:8080")
        self.assertEqual(parsed, ("http://user:secret@p1:8080", "http://p2:8080"))
        self.assertEqual(redact_proxy_url(None), "direct")
        self.assertEqual(redact_proxy_url("http://user:secret@p1:8080"), "http://***@p1:8080")
        self.assertEqual(redact_proxy_url("socks5://p2:1080"), "socks5://p2:1080")

    def test_proxy_round_robin_balances_direct_and_proxies(self) -> None:
        client = ItaMatrixClient(
            http_proxies=("http://proxy1:8080", "http://proxy2:8080"),
            proxy_include_direct=True,
            max_retries=0,
        )
        seen_routes: list[str | None] = []

        def fake_send(method, url, *, params, json, headers, timeout, proxy_url=None):
            seen_routes.append(proxy_url)
            return FakeResponse(200, {"ok": True})

        with patch.object(ItaMatrixClient, "_send_http_request", side_effect=fake_send):
            for _ in range(4):
                client.request("GET", "/v1/currencies")

        self.assertEqual(
            seen_routes,
            [None, "http://proxy1:8080", "http://proxy2:8080", None],
        )

    def test_proxy_only_mode_excludes_direct(self) -> None:
        client = ItaMatrixClient(
            http_proxies=("http://proxy1:8080", "http://proxy2:8080"),
            proxy_include_direct=False,
        )
        self.assertEqual(client.routes, ("http://proxy1:8080", "http://proxy2:8080"))

    def test_proxy_failover_and_cooldown_skips_failing_route(self) -> None:
        client = ItaMatrixClient(
            http_proxies=("http://proxy1:8080",),
            proxy_include_direct=True,
            max_retries=1,
            retry_backoff_seconds=0,
            proxy_cooldown_seconds=60.0,
        )
        seen_routes: list[str | None] = []

        def fake_send(method, url, *, params, json, headers, timeout, proxy_url=None):
            seen_routes.append(proxy_url)
            if proxy_url is None:
                raise requests.RequestsError("direct connection blocked")
            return FakeResponse(200, {"ok": True})

        with patch.object(ItaMatrixClient, "_send_http_request", side_effect=fake_send):
            # 1st call tries direct (fails -> cooled down) -> fails over to proxy1
            self.assertEqual(client.request("GET", "/v1/currencies"), {"ok": True})
            # 2nd call skips cooled-down direct route and goes straight to proxy1
            self.assertEqual(client.request("GET", "/v1/currencies"), {"ok": True})

        self.assertEqual(seen_routes, [None, "http://proxy1:8080", "http://proxy1:8080"])

    def test_per_route_session_pooling(self) -> None:
        client = ItaMatrixClient()
        sessions = [MagicMock(), MagicMock()]
        with patch("ita_matrix_mcp.client.requests.Session", side_effect=sessions):
            s_direct = client._get_session(None)
            s_proxy = client._get_session("http://proxy1:8080")
            self.assertIs(s_direct, client._get_session(None))
            self.assertIs(s_proxy, client._get_session("http://proxy1:8080"))
            self.assertIsNot(s_direct, s_proxy)

        client.close()
        sessions[0].close.assert_called_once()
        sessions[1].close.assert_called_once()

    def test_search_concurrency_cap_and_interval_throttle(self) -> None:
        client = ItaMatrixClient(
            max_concurrent_searches=1,
            min_search_interval_seconds=0.05,
            max_retries=0,
        )
        active = 0
        max_active = 0
        timestamps: list[float] = []
        state_lock = threading.Lock()

        def slow_send(method, url, *, params, json, headers, timeout, proxy_url=None):
            nonlocal active, max_active
            with state_lock:
                active += 1
                max_active = max(max_active, active)
                timestamps.append(time.monotonic())
            time.sleep(0.03)
            with state_lock:
                active -= 1
            return FakeResponse(200, {"solutionSet": "ok"})

        with patch.object(ItaMatrixClient, "_send_http_request", side_effect=slow_send):
            threads = [threading.Thread(target=client.search, args=({"name": "specificDatesSlice"},)) for _ in range(3)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(max_active, 1)
        self.assertEqual(len(timestamps), 3)
        self.assertGreaterEqual(timestamps[1] - timestamps[0], 0.045)
        self.assertGreaterEqual(timestamps[2] - timestamps[1], 0.045)

    def test_raw_request_post_search_enforces_concurrency_and_interval_throttle(self) -> None:
        client = ItaMatrixClient(
            max_concurrent_searches=1,
            min_search_interval_seconds=0.05,
            max_retries=0,
        )
        active = 0
        max_active = 0
        timestamps: list[float] = []
        state_lock = threading.Lock()

        def slow_send(method, url, *, params, json, headers, timeout, proxy_url=None):
            nonlocal active, max_active
            with state_lock:
                active += 1
                max_active = max(max_active, active)
                timestamps.append(time.monotonic())
            time.sleep(0.03)
            with state_lock:
                active -= 1
            return FakeResponse(200, {"solutionSet": "ok"})

        paths = ["/v1/search", "v1/search/", "/v1/search?alt=json"]
        with patch.object(ItaMatrixClient, "_send_http_request", side_effect=slow_send):
            threads = [
                threading.Thread(
                    target=client.request,
                    args=("post", p),
                    kwargs={"body": {"name": "specificDatesSlice"}},
                )
                for p in paths
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(max_active, 1)
        self.assertEqual(len(timestamps), 3)
        self.assertGreaterEqual(timestamps[1] - timestamps[0], 0.045)
        self.assertGreaterEqual(timestamps[2] - timestamps[1], 0.045)

    def test_http_cooldown_applied_when_retries_exhausted(self) -> None:
        for status_code in (429, 503):
            with self.subTest(status_code=status_code):
                client = ItaMatrixClient(
                    http_proxies=("http://proxy1:8080",),
                    proxy_include_direct=True,
                    max_retries=0,
                    retry_backoff_seconds=0,
                    proxy_cooldown_seconds=60.0,
                )
                seen_routes: list[str | None] = []

                def fake_send(
                    method,
                    url,
                    *,
                    params,
                    json,
                    headers,
                    timeout,
                    proxy_url=None,
                    code=status_code,
                    routes=seen_routes,
                ):
                    routes.append(proxy_url)
                    if proxy_url is None:
                        return FakeResponse(code, {"error": {"message": "Temporarily unavailable"}})
                    return FakeResponse(200, {"ok": True})

                with patch.object(ItaMatrixClient, "_send_http_request", side_effect=fake_send):
                    with self.assertRaises(ItaMatrixApiError) as ctx:
                        client.request("GET", "/v1/currencies")
                    self.assertEqual(ctx.exception.status_code, status_code)

                    # Subsequent calls must skip the cooled-down direct route even though max_retries=0.
                    self.assertEqual(client.request("GET", "/v1/currencies"), {"ok": True})
                    self.assertEqual(client.request("GET", "/v1/currencies"), {"ok": True})

                self.assertEqual(seen_routes, [None, "http://proxy1:8080", "http://proxy1:8080"])


if __name__ == "__main__":
    unittest.main()
