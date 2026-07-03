import unittest

from fastmcp import Client

from ita_matrix_mcp.server import mcp


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_server_lists_core_tools(self) -> None:
        async with Client(mcp) as client:
            tools = await client.list_tools()

        names = {tool.name for tool in tools}
        self.assertIn("ita_matrix_build_time_ranges", names)
        self.assertIn("ita_matrix_build_date_modifier", names)
        self.assertIn("ita_matrix_build_page", names)
        self.assertIn("ita_matrix_build_pax", names)
        self.assertIn("ita_matrix_build_sort", names)
        self.assertIn("ita_matrix_build_search_options", names)
        self.assertIn("ita_matrix_build_exact_slice", names)
        self.assertIn("ita_matrix_build_top_level_filter", names)
        self.assertIn("ita_matrix_build_slice_filter", names)
        self.assertIn("ita_matrix_search_exact", names)
        self.assertIn("ita_matrix_search_one_way_exact", names)
        self.assertIn("ita_matrix_search_multi_city_exact", names)
        self.assertIn("ita_matrix_search_calendar", names)
        self.assertIn("ita_matrix_extract_calendar_options", names)
        self.assertIn("ita_matrix_extract_solution_options", names)
        self.assertIn("ita_matrix_extract_slice_solution_options", names)
        self.assertIn("ita_matrix_extract_result_metadata", names)
        self.assertIn("ita_matrix_extract_booking_details_summary", names)
        self.assertIn("ita_matrix_extract_fare_rules_text", names)
        self.assertIn("ita_matrix_search_calendar_followup", names)
        self.assertIn("ita_matrix_search_calendar_followup_from_option", names)
        self.assertIn("ita_matrix_search_raw", names)
        self.assertIn("ita_matrix_get_booking_details", names)
        self.assertIn("ita_matrix_get_result_view", names)
        self.assertIn("ita_matrix_get_by_slice_view", names)
        self.assertIn("ita_matrix_get_timebar_view", names)
        self.assertIn("ita_matrix_get_slice_selection_complete", names)
        self.assertIn("ita_matrix_get_fare_rules", names)
        self.assertIn("ita_matrix_get_all_fare_rules_for_solution", names)
        self.assertIn("ita_matrix_extract_fare_rule_keys", names)
        self.assertIn("ita_matrix_summarize_raw", names)

    async def test_metadata_tool(self) -> None:
        async with Client(mcp) as client:
            result = await client.call_tool("ita_matrix_api_metadata", {})

        self.assertTrue(result.data["summarizer_sets"]["calendarRoundTrip"])
        self.assertIn("POST /v1/search", result.data["endpoints"])
        self.assertEqual(result.data["time_window_presets"]["1"]["min"], "8:00")
        self.assertEqual(result.data["sort_keys"]["default"]["column"], "price")
        self.assertEqual(result.data["passenger_fields"]["adults"], 1)
        self.assertIn("COACH", result.data["cabin_classes"])
        self.assertIn("PREMIUM-COACH", result.data["cabin_classes"])
        self.assertEqual(result.data["cabin_display_names"]["PREMIUM-COACH"], "Premium Economy")
        self.assertEqual(result.data["extra_stop_options"]["1"], "Up to 1 extra stop")
        self.assertIn("calendar followup search", result.data["verified_flows"])
        self.assertIn("calendar option extraction", result.data["verified_flows"])
        self.assertIn("timebar result view", result.data["verified_flows"])
        self.assertIn("one-way timebar result view", result.data["verified_flows"])
        self.assertIn("slice selection complete", result.data["verified_flows"])
        self.assertIn("raw complete fare rules", result.data["verified_flows"])

    async def test_tool_schemas_describe_calendar_and_multicity_inputs(self) -> None:
        async with Client(mcp) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}

        calendar_schema = tools["ita_matrix_search_calendar"].inputSchema["properties"]
        self.assertEqual(calendar_schema["trip_type"]["enum"], ["round-trip", "one-way"])
        self.assertIn("lowercase", calendar_schema["trip_type"]["description"])

        slices_schema = tools["ita_matrix_search_multi_city_exact"].inputSchema["properties"]["slices"]
        self.assertEqual(slices_schema["minItems"], 2)
        self.assertIn("not origin_codes", slices_schema["description"])
        slice_properties = slices_schema["items"]["properties"]
        self.assertIn("not origin_codes", slice_properties["origin"]["description"])
        self.assertIn("not destination_codes", slice_properties["destination"]["description"])
        self.assertEqual(slices_schema["items"]["required"], ["origin", "destination", "date"])

    async def test_exact_search_request_tool_accepts_described_slice_shape(self) -> None:
        async with Client(mcp) as client:
            result = await client.call_tool(
                "ita_matrix_build_exact_search_request",
                {
                    "slices": [
                        {"origin": "tyo", "destination": "osa", "date": "2026-08-06"},
                        {"origin": ["kix"], "destination": ["hnd"], "date": "2026-08-21"},
                    ],
                    "pax": {"adults": 2},
                },
            )

        slices = result.data["request"]["inputs"]["slices"]
        self.assertEqual(slices[0]["origins"], ["TYO"])
        self.assertEqual(slices[0]["destinations"], ["OSA"])
        self.assertEqual(slices[1]["origins"], ["KIX"])
        self.assertEqual(result.data["request"]["inputs"]["pax"]["adults"], 2)

    async def test_advanced_slice_helper_tool(self) -> None:
        async with Client(mcp) as client:
            result = await client.call_tool(
                "ita_matrix_build_exact_slice",
                {
                    "origin_codes": ["lax"],
                    "destination_codes": ["jfk"],
                    "date": "2026-09-24",
                    "date_modifier_minus": 1,
                    "date_modifier_plus": 1,
                    "preferred_time_preset_indices": [1],
                },
            )

        self.assertTrue(result.data["ok"])
        self.assertEqual(result.data["slice"]["origins"], ["LAX"])
        self.assertEqual(result.data["slice"]["timeRanges"], [{"min": "8:00", "max": "11:00"}])

    async def test_page_sort_and_solution_option_tools(self) -> None:
        async with Client(mcp) as client:
            page = await client.call_tool("ita_matrix_build_page", {"current": 2, "size": 10})
            pax = await client.call_tool("ita_matrix_build_pax", {"adults": 2, "children": 1})
            sort = await client.call_tool("ita_matrix_build_sort", {"active": "departure", "direction": "desc"})
            search_options = await client.call_tool(
                "ita_matrix_build_search_options",
                {
                    "cabin": "premium_coach",
                    "max_stop_count": -1,
                    "max_legs_relative_to_min": 2,
                    "currency": "usd",
                    "sales_city": "nyc",
                },
            )
            options = await client.call_tool(
                "ita_matrix_extract_solution_options",
                {
                    "search_response": {
                        "solutionSet": "solution-set",
                        "solutionList": {"solutions": [{"id": "solution-id", "displayTotal": "USD1"}]},
                    }
                },
            )
            rules = await client.call_tool(
                "ita_matrix_extract_fare_rules_text",
                {
                    "fare_rules_response": {
                        "fareRules": {
                            "carrier": "DL",
                            "ruleSets": [{"rules": [{"category": 0, "blocks": ["TEXT"]}]}],
                        }
                    }
                },
            )

        self.assertEqual(page.data["page"], {"current": 2, "size": 10})
        self.assertEqual(pax.data["pax"]["adults"], 2)
        self.assertEqual(pax.data["pax"]["children"], 1)
        self.assertEqual(sort.data["sorts"], "-departure")
        self.assertEqual(search_options.data["options"]["cabin"], "PREMIUM-COACH")
        self.assertNotIn("maxStopCount", search_options.data["options"])
        self.assertEqual(search_options.data["options"]["currency"], "USD")
        self.assertEqual(options.data["options"][0]["solution"], "solution-set/solution-id")
        self.assertEqual(rules.data["fareRulesText"]["rules"][0]["text"], "TEXT")

    async def test_calendar_options_helper_tool(self) -> None:
        async with Client(mcp) as client:
            result = await client.call_tool(
                "ita_matrix_extract_calendar_options",
                {
                    "calendar_response": {
                        "calendarOneWay": {
                            "months": [
                                {
                                    "year": 2026,
                                    "month": 9,
                                    "weeks": [{"days": [{"date": 1, "minPrice": "USD89.00", "solutionCount": 2}]}],
                                }
                            ]
                        }
                    }
                },
            )

        self.assertTrue(result.data["ok"])
        self.assertEqual(result.data["options"][0]["departureDate"], "2026-09-01")


if __name__ == "__main__":
    unittest.main()
