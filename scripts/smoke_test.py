"""Live smoke test for the ITA Matrix API client.

This intentionally touches the public Matrix backend. It can take several
minutes because Matrix flight searches are slow.
"""

from __future__ import annotations

from ita_matrix_mcp.builders import (
    build_all_fare_rules_requests,
    build_booking_details_request,
    build_by_slice_view_request,
    build_calendar_followup_request_from_option,
    build_calendar_search_request,
    build_exact_slice,
    build_multi_city_exact_request,
    build_one_way_exact_request,
    build_round_trip_exact_request,
    build_slice_filter,
    build_slice_selection_complete_request,
    build_time_ranges,
    build_timebar_view_request,
    build_top_level_filter,
    extract_booking_details_summary,
    extract_calendar_options,
    extract_fare_rule_keys,
    extract_fare_rules_text,
    extract_slice_solution_options,
    extract_solution_options,
)
from ita_matrix_mcp.client import ItaMatrixClient


def main() -> None:
    client = ItaMatrixClient()

    currencies = client.list_currencies(page_size=5)
    print("currencies:", len(currencies.get("currencies", [])), currencies.get("currencies", [])[:2])

    location = client.get_location_code("airportOrMultiAirportCity", "LAX")
    print("location:", location.get("code"), location.get("name") or location.get("displayName"))

    exact_request = build_round_trip_exact_request(
        origin_codes=["LAX"],
        destination_codes=["JFK"],
        departure_date="2026-09-10",
        return_date="2026-09-17",
        page_size=5,
    )
    exact = client.search(exact_request)
    print("exact keys:", sorted(exact.keys())[:12])
    print("exact session:", exact.get("session"))
    exact_options = extract_solution_options(exact)
    print("exact extracted options:", len(exact_options), exact_options[0]["solution"])

    advanced_slice = build_exact_slice(
        origin_codes=["LAX"],
        destination_codes=["JFK"],
        date_="2026-09-24",
        date_modifier_minus=1,
        date_modifier_plus=1,
        preferred_time_preset_indices=[1],
        filter_=build_slice_filter(departure_time_ranges=build_time_ranges(preset_indices=[1])),
    )
    advanced_request = build_round_trip_exact_request(
        origin_codes=["LAX"],
        destination_codes=["JFK"],
        departure_date="2026-09-24",
        return_date="2026-10-05",
        outbound=advanced_slice,
        page_size=3,
        filter_=build_top_level_filter(carrier_codes=["B6"], currency="USD", min_price=1, max_price=2000),
    )
    advanced = client.search(advanced_request)
    print("advanced exact solutions:", len(advanced.get("solutionList", {}).get("solutions", [])))

    by_slice_request = build_by_slice_view_request(
        base_search_request=exact_request,
        solution_set=exact["solutionSet"],
        session=exact["session"],
    )
    by_slice = client.summarize(by_slice_request)
    print("by-slice keys:", sorted(by_slice.keys())[:8])
    print("by-slice rows:", [len(item.get("solutions", [])) for item in by_slice.get("solutionListSlice", [])])
    by_slice_options = extract_slice_solution_options(by_slice)
    print("by-slice extracted options:", len(by_slice_options), by_slice_options[0]["solution"])

    timebar_request = build_timebar_view_request(
        base_search_request=exact_request,
        solution_set=exact["solutionSet"],
        session=exact["session"],
    )
    timebar = client.summarize(timebar_request)
    print("timebar timeline rows:", len(timebar.get("timeline", [])))

    first_slice_solution_id = by_slice_options[0]["id"]
    selected_slice_request = build_by_slice_view_request(
        base_search_request=exact_request,
        solution_set=exact["solutionSet"],
        session=exact["session"],
        solution=f"{exact['solutionSet']}/{first_slice_solution_id}",
        selected_slice_indices=[0],
        slice_index=1,
        page={"current": 1, "size": 3},
    )
    selected_slice = client.summarize(selected_slice_request)
    print(
        "selected-slice rows:",
        [len(item.get("solutions", [])) for item in selected_slice.get("solutionListSlice", [])],
    )

    complete_request = build_slice_selection_complete_request(
        base_search_request=exact_request,
        solution_set=exact["solutionSet"],
        session=exact["session"],
        solution_id=exact_options[0]["id"],
    )
    complete = client.summarize(complete_request)
    print("slice selection complete slices:", len(complete.get("sliceSelectionsComplete", {}).get("slices", [])))

    one_way_request = build_one_way_exact_request(
        origin_codes=["LAX"],
        destination_codes=["JFK"],
        departure_date="2026-09-10",
        page_size=3,
    )
    one_way = client.search(one_way_request)
    print("one-way solutions:", len(one_way.get("solutionList", {}).get("solutions", [])))
    one_way_timebar_request = build_timebar_view_request(
        base_search_request=one_way_request,
        solution_set=one_way["solutionSet"],
        session=one_way["session"],
    )
    one_way_timebar = client.summarize(one_way_timebar_request)
    print("one-way timebar timeline rows:", len(one_way_timebar.get("timeline", [])))

    multi_city_request = build_multi_city_exact_request(
        slices=[
            {"origin": "LAX", "destination": "JFK", "date": "2026-09-10"},
            {"origin": "JFK", "destination": "SFO", "date": "2026-09-17"},
        ],
        page_size=3,
    )
    multi_city = client.search(multi_city_request)
    print("multi-city solutions:", len(multi_city.get("solutionList", {}).get("solutions", [])))

    first_solution = exact_options[0]
    details_request = build_booking_details_request(
        base_search_request=exact_request,
        solution_set=exact["solutionSet"],
        session=exact["session"],
        solution_id=first_solution["id"],
    )
    details = client.summarize(details_request)
    print("booking details keys:", sorted(details.get("bookingDetails", {}).keys())[:8])
    details_summary = extract_booking_details_summary(details)
    print("booking summary slices:", len(details_summary.get("slices", [])))
    fare_rule_keys = extract_fare_rule_keys(details["bookingDetails"])
    print("fare rule keys:", fare_rule_keys[:2])
    rules_requests = build_all_fare_rules_requests(
        base_search_request=exact_request,
        solution_set=exact["solutionSet"],
        session=exact["session"],
        solution_id=first_solution["id"],
        booking_details=details["bookingDetails"],
    )
    rules = [client.summarize(request) for request in rules_requests]
    print("fare rules responses:", len(rules))
    print("fare rules keys:", sorted(rules[0].get("fareRules", {}).keys())[:8])
    first_rules_text = extract_fare_rules_text(rules[0])
    print("fare rules text entries:", first_rules_text.get("ruleCount"), bool(first_rules_text.get("fullText")))

    calendar_request = build_calendar_search_request(
        trip_type="round-trip",
        origin_codes=["LAX"],
        destination_codes=["JFK"],
        start_date="2026-09-01",
        end_date="2026-09-30",
        min_stay=5,
        max_stay=10,
        page_size=5,
    )
    calendar = client.search(calendar_request)
    months = calendar.get("calendar", {}).get("months", [])
    print("calendar months:", len(months))
    calendar_options = extract_calendar_options(calendar)
    calendar_pick = calendar_options[0]
    print("calendar pick:", calendar_pick)

    calendar_followup_request = build_calendar_followup_request_from_option(
        base_calendar_request=calendar_request,
        calendar_session=calendar["session"],
        calendar_option=calendar_pick,
        page_size=3,
    )
    calendar_followup = client.search(calendar_followup_request)
    print("calendar followup solutions:", len(calendar_followup.get("solutionList", {}).get("solutions", [])))


if __name__ == "__main__":
    main()
