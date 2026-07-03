import unittest
from unittest.mock import patch

from curl_cffi import requests

from ita_matrix_mcp.client import ItaMatrixClient


class FakeResponse:
    status_code = 200
    headers = {"content-type": "application/json"}

    def json(self):
        return {"ok": True}


class ClientTests(unittest.TestCase):
    def test_request_retries_transient_curl_errors(self) -> None:
        client = ItaMatrixClient(max_retries=1, retry_backoff_seconds=0)
        calls = {"count": 0}

        def flaky_request(*args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise requests.RequestsError("temporary TLS failure")
            return FakeResponse()

        with patch("ita_matrix_mcp.client.requests.request", side_effect=flaky_request):
            self.assertEqual(client.request("GET", "/v1/currencies"), {"ok": True})

        self.assertEqual(calls["count"], 2)


if __name__ == "__main__":
    unittest.main()
