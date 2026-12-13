import json
import unittest
from unittest.mock import MagicMock

import httpx
from fastmcp import Client

from ita_matrix_mcp import __version__
from ita_matrix_mcp.cache import SearchCache, TTLCache
from ita_matrix_mcp.server import create_server, mcp


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_server_exposes_lean_core_tools_and_compact_schema(self) -> None:
        async with Client(mcp) as client:
            tools = await client.list_tools()

        names = {tool.name for tool in tools}
        expected = {
            "ita_matrix_api_metadata",
            "ita_matrix_search_flights",
            "ita_matrix_search_calendar",
            "ita_matrix_calendar_followup",
            "ita_matrix_get_result_view",
            "ita_matrix_get_booking_details",
            "ita_matrix_get_fare_rules",
            "ita_matrix_lookup_location",
            "ita_matrix_find_airports_near_coords",
            "ita_matrix_list_currencies",
            "ita_matrix_raw_request",
        }
        self.assertEqual(names, expected)

        total_schema_bytes = sum(len(json.dumps(tool.model_dump())) for tool in tools)
        # Previously 43 tools emitted ~59,717 bytes; the lean surface should stay well under 25 KB.
        self.assertLess(total_schema_bytes, 25_000)

    async def test_metadata_tool(self) -> None:
        async with Client(mcp) as client:
            result = await client.call_tool("ita_matrix_api_metadata", {})

        self.assertTrue(result.data["summarizer_sets"]["calendarRoundTrip"])
        self.assertIn("POST /v1/search", result.data["endpoints"])
        self.assertEqual(result.data["time_window_presets"]["1"]["min"], "8:00")
        self.assertEqual(result.data["sort_keys"]["default"]["column"], "price")
        self.assertEqual(result.data["passenger_fields"]["adults"], 1)
        self.assertIn("PREMIUM-COACH", result.data["cabin_classes"])

    async def test_tool_schemas_describe_calendar_and_flight_inputs(self) -> None:
        async with Client(mcp) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}

        calendar_schema = tools["ita_matrix_search_calendar"].input_schema["properties"]
        self.assertEqual(calendar_schema["trip_type"]["enum"], ["round-trip", "one-way"])

        slices_schema = tools["ita_matrix_search_flights"].input_schema["properties"]["slices"]
        self.assertEqual(slices_schema["minItems"], 1)
        self.assertEqual(slices_schema["items"]["required"], ["origin", "destination", "date"])

    async def test_cached_search_booking_details_and_fare_rules_flow(self) -> None:
        fake_client = MagicMock()
        fake_client.search.return_value = {
            "session": "sess-123",
            "solutionSet": "solset-abc",
            "solutionCount": 1,
            "solutionList": {
                "solutions": [
                    {
                        "id": "sol-001",
                        "displayTotal": "USD376.80",
                        "itinerary": {
                            "slices": [
                                {
                                    "origin": {"code": "LAX"},
                                    "destination": {"code": "JFK"},
                                    "departure": "2027-03-10T08:00-08:00",
                                    "arrival": "2027-03-10T16:30-04:00",
                                    "carriers": [{"code": "AA"}],
                                    "flights": ["AA118"],
                                }
                            ]
                        },
                    }
                ]
            },
        }
        booking_details_payload = {
            "bookingDetails": {
                "id": "sol-001",
                "displayTotal": "USD376.80",
                "passengerCount": 1,
                "itinerary": {
                    "slices": [
                        {
                            "origin": {"code": "LAX"},
                            "destination": {"code": "JFK"},
                            "segments": [
                                {
                                    "carrier": {"code": "AA"},
                                    "flight": {"number": "118"},
                                    "bookingInfos": [{"bookingCode": "B", "cabin": "COACH"}],
                                    "legs": [{"aircraft": {"code": "321"}}],
                                }
                            ],
                        }
                    ]
                },
                "tickets": [
                    {
                        "pricings": [
                            {
                                "displayPrice": "USD376.80",
                                "fares": [
                                    {
                                        "carrier": "AA",
                                        "code": "OUAZUNBX",
                                        "originCity": "LAX",
                                        "destinationCity": "NYC",
                                    }
                                ],
                            }
                        ]
                    }
                ],
            }
        }
        fare_rules_payload = {
            "fareRules": {
                "carrier": "AA",
                "code": "OUAZUNBX",
                "ruleSets": [{"rules": [{"category": 16, "blocks": ["NON-REFUNDABLE"]}]}],
            }
        }
        fake_client.summarize.side_effect = [booking_details_payload, fare_rules_payload]

        server = create_server(client=fake_client, search_cache=SearchCache())
        async with Client(server) as client:
            search_res = await client.call_tool(
                "ita_matrix_search_flights",
                {
                    "slices": [
                        {
                            "origin": "lax",
                            "destination": "jfk",
                            "date": "2027-03-10",
                            "routeLanguage": "AA+",
                            "commandLine": "-overnight",
                        }
                    ]
                },
            )
            self.assertTrue(search_res.data["ok"])
            search_id = search_res.data["search_id"]
            self.assertEqual(search_res.data["options"][0]["id"], "sol-001")
            self.assertEqual(search_res.data["options"][0]["slices"][0]["carrierCodes"], ["AA"])

            details_res = await client.call_tool(
                "ita_matrix_get_booking_details",
                {"search_id": search_id, "option_index": 0},
            )
            self.assertTrue(details_res.data["ok"])
            self.assertEqual(details_res.data["summary"]["fareRuleKeys"][0]["fareKeys"], "0/0")

            # Fare rules should reuse the cached bookingDetails without re-fetching bookingDetails.
            rules_res = await client.call_tool(
                "ita_matrix_get_fare_rules",
                {"search_id": search_id, "option_index": 0},
            )
            self.assertTrue(rules_res.data["ok"])
            self.assertIn("NON-REFUNDABLE", rules_res.data["fareRules"][0]["fareRules"]["fullText"])

        self.assertEqual(fake_client.summarize.call_count, 2)

    async def test_calendar_and_followup_cached_flow(self) -> None:
        fake_client = MagicMock()
        fake_client.search.side_effect = [
            {
                "session": "cal-sess",
                "calendarOneWay": {
                    "months": [
                        {
                            "year": 2027,
                            "month": 3,
                            "weeks": [{"days": [{"date": 10, "minPrice": "USD189.00", "solutionCount": 3}]}],
                        }
                    ]
                },
            },
            {
                "session": "exact-sess",
                "solutionSet": "exact-set",
                "solutionList": {"solutions": [{"id": "s1", "displayTotal": "USD189.00"}]},
            },
        ]

        server = create_server(client=fake_client, search_cache=SearchCache())
        async with Client(server) as client:
            cal_res = await client.call_tool(
                "ita_matrix_search_calendar",
                {
                    "trip_type": "one-way",
                    "origin_codes": ["LAX"],
                    "destination_codes": ["JFK"],
                    "start_date": "2027-03-01",
                    "end_date": "2027-03-31",
                },
            )
            self.assertTrue(cal_res.data["ok"])
            cal_id = cal_res.data["search_id"]
            self.assertEqual(cal_res.data["options"][0]["departureDate"], "2027-03-10")

            follow_res = await client.call_tool(
                "ita_matrix_calendar_followup",
                {"search_id": cal_id, "option_index": 0},
            )
            self.assertTrue(follow_res.data["ok"])
            self.assertEqual(follow_res.data["parent_search_id"], cal_id)
            self.assertEqual(follow_res.data["options"][0]["id"], "s1")

    async def test_raw_request_rejects_full_urls(self) -> None:
        server = create_server(client=MagicMock(), search_cache=SearchCache())
        async with Client(server) as client:
            res = await client.call_tool(
                "ita_matrix_raw_request",
                {"method": "GET", "path": "https://example.com/secret"},
            )
        self.assertFalse(res.data["ok"])
        self.assertIn("relative", res.data["error"])

    def test_require_auth_fails_closed_without_tokens(self) -> None:
        with self.assertRaises(RuntimeError):
            create_server(auth_token="", auth_tokens="", require_auth=True)

    async def test_search_dedupe_and_force_refresh(self) -> None:
        fake_client = MagicMock()
        fake_client.routes = (None,)
        fake_client.search.side_effect = [
            {
                "session": "sess-1",
                "solutionSet": "set-1",
                "solutionList": {"solutions": [{"id": "sol-old", "displayTotal": "USD300.00"}]},
            },
            {
                "session": "sess-2",
                "solutionSet": "set-2",
                "solutionList": {"solutions": [{"id": "sol-fresh", "displayTotal": "USD285.00"}]},
            },
        ]

        server = create_server(client=fake_client, search_cache=SearchCache(dedupe_ttl_seconds=180.0))
        query = {"slices": [{"origin": "LAX", "destination": "JFK", "date": "2027-03-10"}]}
        async with Client(server) as client:
            first = await client.call_tool("ita_matrix_search_flights", query)
            second = await client.call_tool("ita_matrix_search_flights", query)
            refreshed = await client.call_tool("ita_matrix_search_flights", {**query, "force_refresh": True})

        self.assertFalse(first.data["cached"])
        self.assertTrue(second.data["cached"])
        self.assertEqual(second.data["search_id"], first.data["search_id"])
        self.assertFalse(refreshed.data["cached"])
        self.assertNotEqual(refreshed.data["search_id"], first.data["search_id"])
        self.assertEqual(refreshed.data["options"][0]["id"], "sol-fresh")
        self.assertEqual(fake_client.search.call_count, 2)

    async def test_static_lookup_caching_and_force_refresh(self) -> None:
        fake_client = MagicMock()
        fake_client.routes = (None,)
        fake_client.get_location_code.side_effect = [
            {"code": "LAX", "name": "Los Angeles"},
            {"code": "LAX", "name": "Los Angeles Updated"},
        ]
        fake_client.list_currencies.return_value = {"currencies": [{"code": "USD"}]}

        server = create_server(
            client=fake_client,
            search_cache=SearchCache(),
            static_cache=TTLCache(ttl_seconds=86400.0),
        )
        async with Client(server) as client:
            loc1 = await client.call_tool("ita_matrix_lookup_location", {"query": "lax", "exact": True})
            loc2 = await client.call_tool("ita_matrix_lookup_location", {"query": "LAX", "exact": True})
            loc3 = await client.call_tool(
                "ita_matrix_lookup_location",
                {"query": "LAX", "exact": True, "force_refresh": True},
            )
            cur1 = await client.call_tool("ita_matrix_list_currencies", {"page_size": 5})
            cur2 = await client.call_tool("ita_matrix_list_currencies", {"page_size": 5})

        self.assertFalse(loc1.data["cached"])
        self.assertTrue(loc2.data["cached"])
        self.assertFalse(loc3.data["cached"])
        self.assertEqual(loc3.data["data"]["name"], "Los Angeles Updated")
        self.assertEqual(fake_client.get_location_code.call_count, 2)
        self.assertFalse(cur1.data["cached"])
        self.assertTrue(cur2.data["cached"])
        self.assertEqual(fake_client.list_currencies.call_count, 1)

    async def test_http_health_unauthenticated_and_mcp_bearer_auth(self) -> None:
        secret = "super-secret-homelab-token"
        fake_client = MagicMock()
        fake_client.routes = (None, "http://proxy1:8080")
        server = create_server(
            client=fake_client,
            search_cache=SearchCache(),
            static_cache=TTLCache(),
            auth_token=secret,
            auth_tokens="",
            require_auth=True,
        )
        app = server.http_app(path="/mcp", stateless_http=True)

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http_client:
                # /health is unauthenticated for Docker/Portainer monitoring
                health = await http_client.get("/health")
                self.assertEqual(health.status_code, 200)
                body = health.json()
                self.assertEqual(body["status"], "ok")
                self.assertEqual(body["version"], __version__)
                self.assertTrue(body["auth_enabled"])
                self.assertEqual(body["static_cache_entries"], 0)
                self.assertEqual(body["outbound_routes"], 2)

                # /mcp without Authorization header must be rejected
                init_payload = {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "test-client", "version": "1.0.0"},
                    },
                }
                mcp_headers = {
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                }
                no_auth = await http_client.post("/mcp", json=init_payload, headers=mcp_headers)
                self.assertEqual(no_auth.status_code, 401)

                # /mcp with wrong Bearer token must be rejected
                wrong_auth = await http_client.post(
                    "/mcp",
                    json=init_payload,
                    headers={**mcp_headers, "Authorization": "Bearer wrong-token"},
                )
                self.assertEqual(wrong_auth.status_code, 401)

                # /mcp with valid Bearer token succeeds and reports package version
                valid_auth = await http_client.post(
                    "/mcp",
                    json=init_payload,
                    headers={**mcp_headers, "Authorization": f"Bearer {secret}"},
                )
                self.assertEqual(valid_auth.status_code, 200)
                self.assertIn("ITA Matrix MCP", valid_auth.text)
                self.assertIn(f'"version":"{__version__}"', valid_auth.text)

        fake_client.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
