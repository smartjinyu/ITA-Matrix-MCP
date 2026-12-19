import json
import time
import unittest
from unittest.mock import MagicMock, patch

import httpx
from fastmcp import Client

from ita_matrix_mcp import __version__, get_version
from ita_matrix_mcp.cache import SearchCache, TTLCache
from ita_matrix_mcp.client import ItaMatrixClient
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
        self.assertIn("extra_slice_fields", calendar_schema)
        self.assertIn("return_slice_fields", calendar_schema)

        slices_schema = tools["ita_matrix_search_flights"].input_schema["properties"]["slices"]
        self.assertEqual(slices_schema["minItems"], 1)
        self.assertEqual(slices_schema["items"]["required"], ["origin", "destination", "date"])
        cmd_desc = slices_schema["items"]["properties"]["commandLine"]["description"]
        self.assertNotIn("+alliance", cmd_desc)
        self.assertIn("alliance star-alliance", cmd_desc)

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

    async def test_round_trip_calendar_slice_fields_flow_to_followup(self) -> None:
        fake_client = MagicMock()
        fake_client.search.side_effect = [
            {
                "session": "cal-rt-sess",
                "calendar": {
                    "months": [
                        {
                            "year": 2027,
                            "month": 3,
                            "weeks": [
                                {
                                    "days": [
                                        {
                                            "date": 10,
                                            "minPrice": "USD799.00",
                                            "solutionCount": 2,
                                            "tripDuration": {
                                                "options": [
                                                    {
                                                        "tripLength": 5,
                                                        "minPrice": "USD799.00",
                                                        "solutionCount": 2,
                                                    }
                                                ]
                                            },
                                        }
                                    ]
                                }
                            ],
                        }
                    ]
                },
            },
            {
                "session": "exact-rt-sess",
                "solutionSet": "exact-rt-set",
                "solutionList": {"solutions": [{"id": "s-rt", "displayTotal": "USD799.00"}]},
            },
        ]

        server = create_server(client=fake_client, search_cache=SearchCache())
        async with Client(server) as client:
            cal_res = await client.call_tool(
                "ita_matrix_search_calendar",
                {
                    "trip_type": "round-trip",
                    "origin_codes": ["SEA"],
                    "destination_codes": ["ICN"],
                    "start_date": "2027-03-01",
                    "end_date": "2027-03-31",
                    "min_stay": 5,
                    "max_stay": 7,
                    "extra_slice_fields": {"routeLanguage": "AS119", "commandLine": "alliance oneworld"},
                    "return_slice_fields": {"routeLanguage": "AS+", "commandLine": "-overnight"},
                },
            )
            self.assertTrue(cal_res.data["ok"])
            follow_res = await client.call_tool(
                "ita_matrix_calendar_followup",
                {"search_id": cal_res.data["search_id"], "option_index": 0},
            )
            self.assertTrue(follow_res.data["ok"])

        cal_req = fake_client.search.call_args_list[0].args[0]
        follow_req = fake_client.search.call_args_list[1].args[0]
        self.assertEqual(cal_req["inputs"]["slices"][0]["routeLanguage"], "AS119")
        self.assertEqual(cal_req["inputs"]["slices"][1]["routeLanguage"], "AS+")
        self.assertEqual(follow_req["inputs"]["slices"][0]["routeLanguage"], "AS119")
        self.assertEqual(follow_req["inputs"]["slices"][0]["commandLine"], "alliance oneworld")
        self.assertEqual(follow_req["inputs"]["slices"][1]["routeLanguage"], "AS+")
        self.assertEqual(follow_req["inputs"]["slices"][1]["commandLine"], "-overnight")

    async def test_playbook_resource_exposes_skill(self) -> None:
        async with Client(mcp) as client:
            contents = await client.read_resource("ita-matrix://playbook")

        text = "\n".join(getattr(item, "text", "") for item in contents)
        self.assertIn("ITA Matrix MCP Playbook", text)
        self.assertIn("ALLIANCE oneworld star-alliance", text)

    async def test_raw_request_rejects_full_urls(self) -> None:
        server = create_server(client=MagicMock(), search_cache=SearchCache())
        async with Client(server) as client:
            res = await client.call_tool(
                "ita_matrix_raw_request",
                {"method": "GET", "path": "https://example.com/secret"},
            )
        self.assertFalse(res.data["ok"])
        self.assertIn("relative", res.data["error"])

    async def test_raw_request_search_enforces_client_throttling(self) -> None:
        api_client = ItaMatrixClient(
            max_concurrent_searches=1,
            min_search_interval_seconds=0.05,
            max_retries=0,
        )
        timestamps: list[float] = []

        class _FakeResp:
            status_code = 200
            headers = {"content-type": "application/json"}
            text = ""

            def json(self):
                return {"solutionSet": "raw-ok"}

        def fake_send(*args, **kwargs):
            timestamps.append(time.monotonic())
            return _FakeResp()

        server = create_server(client=api_client, search_cache=SearchCache())
        with patch.object(ItaMatrixClient, "_send_http_request", side_effect=fake_send):
            async with Client(server) as client:
                r1 = await client.call_tool(
                    "ita_matrix_raw_request",
                    {"method": "POST", "path": "/v1/search", "body": {"name": "specificDatesSlice"}},
                )
                r2 = await client.call_tool(
                    "ita_matrix_raw_request",
                    {"method": "POST", "path": "/v1/search", "body": {"name": "specificDatesSlice"}},
                )

        self.assertTrue(r1.data["ok"])
        self.assertTrue(r2.data["ok"])
        self.assertEqual(len(timestamps), 2)
        self.assertGreaterEqual(timestamps[1] - timestamps[0], 0.045)

    async def test_calendar_followup_rejects_non_calendar_search_id(self) -> None:
        fake_client = MagicMock()
        fake_client.search.return_value = {
            "session": "exact-sess",
            "solutionSet": "exact-set",
            "solutionList": {"solutions": [{"id": "sol-001", "displayTotal": "USD250.00"}]},
        }

        server = create_server(client=fake_client, search_cache=SearchCache())
        async with Client(server) as client:
            exact_res = await client.call_tool(
                "ita_matrix_search_flights",
                {"slices": [{"origin": "LAX", "destination": "JFK", "date": "2027-03-10"}]},
            )
            self.assertTrue(exact_res.data["ok"])
            exact_id = exact_res.data["search_id"]

            follow_res = await client.call_tool(
                "ita_matrix_calendar_followup",
                {"search_id": exact_id, "option_index": 0},
            )

        self.assertFalse(follow_res.data["ok"])
        self.assertIn("calendar", follow_res.data["error"])
        self.assertIsNone(follow_res.data["status_code"])
        self.assertIsNone(follow_res.data["payload"])
        self.assertEqual(fake_client.search.call_count, 1)

    async def test_result_view_preserves_omitted_pagination_fields(self) -> None:
        fake_client = MagicMock()
        fake_client.search.return_value = {
            "session": "sess-page",
            "solutionSet": "set-page",
            "solutionList": {"solutions": [{"id": "sol-1", "displayTotal": "USD100.00"}]},
        }
        fake_client.summarize.side_effect = [
            {
                "session": "sess-page",
                "solutionSet": "set-page",
                "solutionList": {"solutions": [{"id": "sol-6", "displayTotal": "USD150.00"}]},
            },
            {
                "session": "sess-page",
                "solutionSet": "set-page",
                "solutionList": {"solutions": [{"id": "sol-11", "displayTotal": "USD180.00"}]},
            },
        ]

        server = create_server(client=fake_client, search_cache=SearchCache())
        async with Client(server) as client:
            search_res = await client.call_tool(
                "ita_matrix_search_flights",
                {
                    "slices": [{"origin": "LAX", "destination": "JFK", "date": "2027-03-10"}],
                    "page_size": 5,
                },
            )
            search_id = search_res.data["search_id"]

            page2_res = await client.call_tool(
                "ita_matrix_get_result_view",
                {"search_id": search_id, "page": 2},
            )
            self.assertTrue(page2_res.data["ok"])

            resize_res = await client.call_tool(
                "ita_matrix_get_result_view",
                {"search_id": page2_res.data["search_id"], "page_size": 10},
            )
            self.assertTrue(resize_res.data["ok"])

        first_summarize_req = fake_client.summarize.call_args_list[0].args[0]
        second_summarize_req = fake_client.summarize.call_args_list[1].args[0]
        self.assertEqual(first_summarize_req["inputs"]["page"], {"current": 2, "size": 5})
        self.assertEqual(second_summarize_req["inputs"]["page"], {"current": 2, "size": 10})

    async def test_result_view_alternate_views_do_not_inherit_parent_options(self) -> None:
        fake_client = MagicMock()
        fake_client.search.return_value = {
            "session": "sess-alt",
            "solutionSet": "set-alt",
            "solutionList": {"solutions": [{"id": "sol-parent", "displayTotal": "USD300.00"}]},
        }
        fake_client.summarize.side_effect = [
            {
                "session": "sess-alt",
                "solutionSet": "set-alt",
                "timeline": [{"carrier": "AA", "flights": []}],
            },
            {
                "session": "sess-alt",
                "solutionSet": "set-alt",
                "sliceSelectionsComplete": {"slices": [{"origin": "LAX", "destination": "JFK"}]},
            },
        ]

        server = create_server(client=fake_client, search_cache=SearchCache())
        async with Client(server) as client:
            search_res = await client.call_tool(
                "ita_matrix_search_flights",
                {"slices": [{"origin": "LAX", "destination": "JFK", "date": "2027-03-10"}]},
            )
            parent_id = search_res.data["search_id"]

            timebar_res = await client.call_tool(
                "ita_matrix_get_result_view",
                {"search_id": parent_id, "summarizer_set": "timebar"},
            )
            self.assertTrue(timebar_res.data["ok"])
            self.assertEqual(timebar_res.data["options"], [])
            self.assertIn("raw", timebar_res.data)

            # Booking lookup by option_index on timebar view must not silently resolve parent option
            booking_res = await client.call_tool(
                "ita_matrix_get_booking_details",
                {"search_id": timebar_res.data["search_id"], "option_index": 0},
            )
            self.assertFalse(booking_res.data["ok"])

            complete_res = await client.call_tool(
                "ita_matrix_get_result_view",
                {
                    "search_id": parent_id,
                    "summarizer_set": "bySliceComplete",
                    "option_index": 0,
                },
            )
            self.assertTrue(complete_res.data["ok"])
            self.assertEqual(complete_res.data["options"], [])
            self.assertIn("raw", complete_res.data)

    def test_require_auth_fails_closed_without_tokens(self) -> None:
        with self.assertRaises(RuntimeError):
            create_server(auth_tokens="", require_auth=True)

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

    async def test_find_airports_near_coords_normalizes_units_before_client_call(self) -> None:
        fake_client = MagicMock()
        fake_client.routes = (None,)
        fake_client.find_airports_near_coords.return_value = {"locations": [{"code": "SFO"}]}

        server = create_server(
            client=fake_client,
            search_cache=SearchCache(),
            static_cache=TTLCache(ttl_seconds=86400.0),
        )
        async with Client(server) as client:
            res = await client.call_tool(
                "ita_matrix_find_airports_near_coords",
                {"latitude": 37.6213, "longitude": -122.379, "radius": 50, "units": " mi "},
            )

        self.assertTrue(res.data["ok"])
        fake_client.find_airports_near_coords.assert_called_once_with(
            37.6213,
            -122.379,
            radius=50,
            units="MI",
        )

    async def test_http_health_unauthenticated_and_mcp_bearer_auth(self) -> None:
        secret = "super-secret-homelab-token"
        fake_client = MagicMock()
        fake_client.routes = (None, "http://proxy1:8080")
        server = create_server(
            client=fake_client,
            search_cache=SearchCache(),
            static_cache=TTLCache(),
            auth_tokens=secret,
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

    async def test_build_version_env_overrides_reported_version(self) -> None:
        fake_client = MagicMock()
        fake_client.routes = (None,)
        with patch.dict("os.environ", {"ITA_MATRIX_BUILD_VERSION": "7dc7f4e"}, clear=False):
            self.assertEqual(get_version(), "7dc7f4e")
            server = create_server(
                client=fake_client,
                search_cache=SearchCache(),
                static_cache=TTLCache(),
                auth_tokens="",
                require_auth=False,
            )
            app = server.http_app(path="/mcp", stateless_http=True)

            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http_client:
                    health = await http_client.get("/health")
                    self.assertEqual(health.status_code, 200)
                    self.assertEqual(health.json()["version"], "7dc7f4e")


if __name__ == "__main__":
    unittest.main()
