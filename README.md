# ITA Matrix MCP

FastMCP server for the ITA Matrix by Google web API.

This project was built by inspecting the live ITA Matrix web app bundle and network traffic. Research notes are maintained in [docs/ita-matrix-api.md](docs/ita-matrix-api.md).

## Run

```powershell
uv run ita-matrix-mcp
```

The server uses stdio by default.

## Tools

- `ita_matrix_list_currencies`
- `ita_matrix_get_location_code`
- `ita_matrix_autocomplete_locations`
- `ita_matrix_find_airports_near_coords`
- `ita_matrix_build_time_ranges`
- `ita_matrix_build_date_modifier`
- `ita_matrix_build_page`
- `ita_matrix_build_pax`
- `ita_matrix_build_sort`
- `ita_matrix_build_search_options`
- `ita_matrix_build_exact_slice`
- `ita_matrix_build_top_level_filter`
- `ita_matrix_build_slice_filter`
- `ita_matrix_search_exact`
- `ita_matrix_search_round_trip_exact`
- `ita_matrix_search_one_way_exact`
- `ita_matrix_search_multi_city_exact`
- `ita_matrix_search_calendar`
- `ita_matrix_extract_calendar_options`
- `ita_matrix_extract_solution_options`
- `ita_matrix_extract_slice_solution_options`
- `ita_matrix_extract_result_metadata`
- `ita_matrix_extract_booking_details_summary`
- `ita_matrix_extract_fare_rules_text`
- `ita_matrix_search_calendar_followup`
- `ita_matrix_search_calendar_followup_from_option`
- `ita_matrix_search_raw`
- `ita_matrix_get_result_view`
- `ita_matrix_get_by_slice_view`
- `ita_matrix_get_timebar_view`
- `ita_matrix_get_slice_selection_complete`
- `ita_matrix_get_booking_details`
- `ita_matrix_get_fare_rules`
- `ita_matrix_get_all_fare_rules_for_solution`
- `ita_matrix_extract_fare_rule_keys`
- `ita_matrix_summarize_raw`
- `ita_matrix_raw_api_request`
- request-builder helpers for exact, calendar, and summarize requests

The high-level search tools cover exact-date one-way, round-trip, multi-city, and fuzzy calendar searches. Booking details and raw complete fare rules can be fetched for a selected solution. The raw search/summarize/API tools are intentionally exposed so advanced Matrix UI fields and newly discovered parameters are not blocked by a narrow wrapper.

## Development Checks

```powershell
uv run python -m unittest discover -s tests
uv run python scripts/smoke_test.py
```
