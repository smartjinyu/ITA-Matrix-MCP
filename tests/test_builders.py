import unittest

from ita_matrix_mcp.builders import (
    build_all_fare_rules_requests,
    build_booking_details_request,
    build_by_slice_view_request,
    build_calendar_followup_request,
    build_calendar_followup_request_from_option,
    build_calendar_search_request,
    build_date_modifier,
    build_exact_search_request,
    build_exact_slice,
    build_fare_rules_request,
    build_multi_city_exact_request,
    build_one_way_exact_request,
    build_page,
    build_pax,
    build_round_trip_exact_request,
    build_search_options,
    build_slice_filter,
    build_slice_selection_complete_request,
    build_sort,
    build_summarize_request,
    build_time_ranges,
    build_timebar_view_request,
    build_top_level_filter,
    extract_booking_details_summary,
    extract_calendar_options,
    extract_fare_rule_keys,
    extract_fare_rules_text,
    extract_result_metadata,
    extract_slice_solution_options,
    extract_solution_options,
)


class BuilderTests(unittest.TestCase):
    def test_round_trip_exact_request_shape(self) -> None:
        request = build_round_trip_exact_request(
            origin_codes=["lax"],
            destination_codes=["jfk"],
            departure_date="2026-09-10",
            return_date="2026-09-17",
        )

        self.assertEqual(request["name"], "specificDatesSlice")
        self.assertEqual(request["summarizerSet"], "wholeTrip")
        self.assertEqual(request["inputs"]["slices"][0]["origins"], ["LAX"])
        self.assertEqual(request["inputs"]["slices"][1]["destinations"], ["LAX"])
        self.assertEqual(request["inputs"]["pax"]["adults"], 1)
        self.assertNotIn("maxStopCount", request["inputs"])
        self.assertNotIn("internalUser", request["inputs"])

    def test_exact_request_supports_multicity_and_extra_fields(self) -> None:
        request = build_exact_search_request(
            slices=[
                {
                    "origin": "SFO",
                    "destination": "NRT",
                    "date": "2026-10-01",
                    "commandLine": "AA+",
                },
                {
                    "origin": "HND",
                    "destination": "SIN",
                    "date": "2026-10-07",
                    "routeLanguage": "NRT",
                },
            ],
            summarizer_set="bySlice",
            extra_inputs={"customFutureField": {"enabled": True}},
        )

        self.assertEqual(request["summarizerSet"], "bySlice")
        self.assertEqual(request["inputs"]["slices"][0]["commandLine"], "AA+")
        self.assertEqual(request["inputs"]["slices"][1]["routeLanguage"], "NRT")
        self.assertTrue(request["inputs"]["customFutureField"]["enabled"])

    def test_one_way_exact_request_shape(self) -> None:
        request = build_one_way_exact_request(
            origin_codes=["lax"],
            destination_codes=["jfk"],
            departure_date="2026-09-10",
        )

        self.assertEqual(request["name"], "specificDatesSlice")
        self.assertEqual(len(request["inputs"]["slices"]), 1)
        self.assertEqual(request["inputs"]["slices"][0]["origins"], ["LAX"])
        self.assertEqual(request["inputs"]["slices"][0]["destinations"], ["JFK"])

    def test_advanced_slice_helpers_match_web_shape(self) -> None:
        slice_filter = build_slice_filter(
            carrier_codes=["b6"],
            stop_counts=[0],
            departure_time_ranges=build_time_ranges(preset_indices=[1]),
            arrival_time_ranges=[{"min": "17:00", "max": "21:00"}],
            origin_codes=["lax"],
            destination_codes=["jfk"],
            warnings=["OVERNIGHT"],
            duration_min_minutes=300,
            duration_max_minutes=600,
        )
        slice_ = build_exact_slice(
            origin_codes=["lax"],
            destination_codes=["jfk"],
            date_="2026-09-10",
            date_modifier_minus=1,
            date_modifier_plus=2,
            is_arrival_date=True,
            preferred_time_preset_indices=[0, 5],
            command_line="AA+",
            route_language="DL",
            filter_=slice_filter,
        )

        self.assertEqual(slice_["dateModifier"], {"minus": 1, "plus": 2})
        self.assertTrue(slice_["isArrivalDate"])
        self.assertEqual(slice_["timeRanges"], [{"min": "00:00", "max": "8:00"}, {"min": "21:00", "max": "23:59"}])
        self.assertEqual(slice_["commandLine"], "AA+")
        self.assertEqual(slice_["routeLanguage"], "DL")
        self.assertEqual(slice_["filter"]["carriers"], {"values": ["B6"]})
        self.assertEqual(slice_["filter"]["departureTime"], {"ranges": [{"min": "8:00", "max": "11:00"}]})

    def test_filter_helpers_match_web_shape(self) -> None:
        top_level = build_top_level_filter(
            carrier_codes=["b6"],
            max_stop_counts=[0, 1],
            overnight=True,
            currency="usd",
            min_price=100,
            max_price=500,
        )

        self.assertEqual(top_level["carriers"], {"values": ["B6"]})
        self.assertEqual(top_level["maxStopCount"], {"values": [0, 1]})
        self.assertEqual(top_level["overnight"], {"values": ["OVERNIGHT"]})
        self.assertEqual(top_level["price"], {"min": "USD100", "max": "USD500"})
        self.assertEqual(build_date_modifier(2, 3), {"minus": 2, "plus": 3})

    def test_page_and_sort_helpers_match_web_shape(self) -> None:
        self.assertEqual(build_page(current=2, size=50), {"current": 2, "size": 50})
        self.assertEqual(build_page(current=None, size=25), {"size": 25})
        self.assertEqual(
            build_pax(adults=2, children=1),
            {
                "adults": 2,
                "children": 1,
                "infantsInLap": 0,
                "infantsInSeat": 0,
                "seniors": 0,
                "youth": 0,
            },
        )
        self.assertEqual(build_sort("price", "asc"), "default")
        self.assertEqual(build_sort("departure", "desc"), "-departure")

    def test_search_options_helper_matches_web_fields(self) -> None:
        self.assertEqual(
            build_search_options(
                cabin="premium_coach",
                max_stop_count=-1,
                max_legs_relative_to_min=2,
                change_of_airport=False,
                check_availability=True,
                currency="usd",
                sales_city="nyc",
            ),
            {
                "cabin": "PREMIUM-COACH",
                "maxLegsRelativeToMin": 2,
                "changeOfAirport": False,
                "checkAvailability": True,
                "currency": "USD",
                "salesCity": "NYC",
            },
        )

    def test_multi_city_exact_request_shape(self) -> None:
        request = build_multi_city_exact_request(
            slices=[
                {"origin": "LAX", "destination": "JFK", "date": "2026-09-10"},
                {"origin": "JFK", "destination": "SFO", "date": "2026-09-17"},
            ],
        )

        self.assertEqual(request["name"], "specificDatesSlice")
        self.assertEqual(len(request["inputs"]["slices"]), 2)
        self.assertEqual(request["inputs"]["slices"][1]["origins"], ["JFK"])
        self.assertEqual(request["inputs"]["slices"][1]["destinations"], ["SFO"])

    def test_multi_city_requires_at_least_two_slices(self) -> None:
        with self.assertRaises(ValueError):
            build_multi_city_exact_request(
                slices=[{"origin": "LAX", "destination": "JFK", "date": "2026-09-10"}],
            )

    def test_calendar_round_trip_request_shape(self) -> None:
        request = build_calendar_search_request(
            trip_type="round-trip",
            origin_codes=["lax"],
            destination_codes=["jfk"],
            start_date="2026-09-01",
            end_date="2026-09-30",
            min_stay=5,
            max_stay=10,
            cabin="PREMIUM-COACH",
            max_stop_count=-1,
        )

        self.assertEqual(request["name"], "calendar")
        self.assertEqual(request["summarizerSet"], "calendarRoundTrip")
        self.assertEqual(request["inputs"]["layover"], {"min": 5, "max": 10})
        self.assertEqual(request["inputs"]["cabin"], "PREMIUM-COACH")
        self.assertNotIn("maxStopCount", request["inputs"])
        self.assertNotIn("internalUser", request["inputs"])
        self.assertEqual(request["inputs"]["slices"][0]["origins"], ["LAX"])
        self.assertEqual(request["inputs"]["slices"][1]["origins"], ["JFK"])
        self.assertEqual(len(request["inputs"]["slices"]), 2)

    def test_calendar_one_way_request_shape(self) -> None:
        request = build_calendar_search_request(
            trip_type="one-way",
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            start_date="2026-09-01",
            end_date="2026-09-30",
        )

        self.assertEqual(request["summarizerSet"], "calendarOneWay")
        self.assertNotIn("layover", request["inputs"])
        self.assertEqual(len(request["inputs"]["slices"]), 1)

    def test_calendar_followup_request_shape(self) -> None:
        base = build_calendar_search_request(
            trip_type="round-trip",
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            start_date="2026-09-01",
            end_date="2026-09-30",
            min_stay=5,
            max_stay=10,
        )
        request = build_calendar_followup_request(
            base_calendar_request=base,
            calendar_session="calendar-session",
            departure_date="2026-09-10",
            stay_duration_nights=7,
            page_size=5,
        )

        self.assertEqual(request["name"], "calendarFollowup")
        self.assertEqual(request["session"], "calendar-session")
        self.assertEqual(request["summarizerSet"], "wholeTrip")
        self.assertEqual(request["inputs"]["slices"][0]["date"], "2026-09-10")
        self.assertEqual(request["inputs"]["slices"][1]["date"], "2026-09-17")
        self.assertEqual(request["inputs"]["layover"], {"min": 7, "max": 7})
        self.assertNotIn("internalUser", request["inputs"])

    def test_followup_and_summarize_strip_legacy_internal_user(self) -> None:
        base_calendar = build_calendar_search_request(
            trip_type="one-way",
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            start_date="2026-09-01",
            end_date="2026-09-30",
            extra_inputs={"internalUser": False},
        )
        followup = build_calendar_followup_request(
            base_calendar_request=base_calendar,
            calendar_session="calendar-session",
            departure_date="2026-09-10",
        )
        self.assertNotIn("internalUser", followup["inputs"])

        base_exact = build_one_way_exact_request(
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            departure_date="2026-09-10",
            extra_inputs={"internalUser": False, "selected": {"0": True}},
        )
        summary = build_summarize_request(
            base_search_request=base_exact,
            solution_set="solution-set",
            session="session-id",
            summarizer_set="viewDetails",
            solution="solution-set/solution-id",
        )
        self.assertNotIn("internalUser", summary["inputs"])
        self.assertNotIn("selected", summary["inputs"])

    def test_fare_keys_rejects_non_string(self) -> None:
        with self.assertRaises(ValueError):
            build_one_way_exact_request(
                origin_codes=["LAX"],
                destination_codes=["JFK"],
                departure_date="2026-09-10",
                fare_keys=["0/0"],  # type: ignore[arg-type]
            )
        base = build_one_way_exact_request(
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            departure_date="2026-09-10",
        )
        with self.assertRaises(ValueError):
            build_summarize_request(
                base_search_request=base,
                solution_set="solution-set",
                session="session-id",
                summarizer_set="viewRules",
                solution="solution-set/solution-id",
                fare_keys=["0/0"],  # type: ignore[arg-type]
            )

    def test_calendar_round_trip_slice_fields_and_followup_preservation(self) -> None:
        base = build_calendar_search_request(
            trip_type="round-trip",
            origin_codes=["SEA"],
            destination_codes=["ICN"],
            start_date="2026-09-01",
            end_date="2026-09-30",
            min_stay=5,
            max_stay=7,
            extra_slice_fields={"routeLanguage": "AS119", "commandLine": "f bc=g"},
            return_slice_fields={"routeLanguage": "AS+", "commandLine": "alliance oneworld"},
        )

        self.assertEqual(base["inputs"]["slices"][0]["routeLanguage"], "AS119")
        self.assertEqual(base["inputs"]["slices"][0]["commandLine"], "f bc=g")
        self.assertEqual(base["inputs"]["slices"][1]["routeLanguage"], "AS+")
        self.assertEqual(base["inputs"]["slices"][1]["commandLine"], "alliance oneworld")

        followup = build_calendar_followup_request(
            base_calendar_request=base,
            calendar_session="cal-sess-rt",
            departure_date="2026-09-10",
            stay_duration_nights=6,
        )

        self.assertEqual(followup["inputs"]["slices"][0]["date"], "2026-09-10")
        self.assertEqual(followup["inputs"]["slices"][0]["routeLanguage"], "AS119")
        self.assertEqual(followup["inputs"]["slices"][0]["commandLine"], "f bc=g")
        self.assertEqual(followup["inputs"]["slices"][1]["date"], "2026-09-16")
        self.assertEqual(followup["inputs"]["slices"][1]["routeLanguage"], "AS+")
        self.assertEqual(followup["inputs"]["slices"][1]["commandLine"], "alliance oneworld")

    def test_calendar_round_trip_outbound_extra_fields_do_not_leak_to_return(self) -> None:
        base = build_calendar_search_request(
            trip_type="round-trip",
            origin_codes=["SEA"],
            destination_codes=["ICN"],
            start_date="2026-09-01",
            end_date="2026-09-30",
            min_stay=5,
            max_stay=7,
            extra_slice_fields={"routeLanguage": "AS119"},
        )

        self.assertEqual(base["inputs"]["slices"][0]["routeLanguage"], "AS119")
        self.assertNotIn("routeLanguage", base["inputs"]["slices"][1])

    def test_extract_round_trip_calendar_options(self) -> None:
        options = extract_calendar_options(
            {
                "calendar": {
                    "months": [
                        {
                            "year": 2026,
                            "month": 9,
                            "weeks": [
                                {
                                    "days": [
                                        {
                                            "date": 24,
                                            "minPrice": "USD532.00",
                                            "solutionCount": 1,
                                            "tripDuration": {
                                                "options": [
                                                    {
                                                        "minPrice": "USD532.00",
                                                        "tripLength": 10,
                                                        "solutionCount": 1,
                                                        "solution": {
                                                            "ext": {"warnings": {"overnight": True}},
                                                            "slices": [
                                                                {"departure": "2026-09-24T22:45-07:00"},
                                                                {"departure": "2026-10-05T11:00-04:00"},
                                                            ],
                                                        },
                                                    }
                                                ]
                                            },
                                        }
                                    ]
                                }
                            ],
                        }
                    ]
                }
            }
        )

        self.assertEqual(options[0]["tripType"], "round-trip")
        self.assertEqual(options[0]["departureDate"], "2026-09-24")
        self.assertEqual(options[0]["returnDate"], "2026-10-05")
        self.assertEqual(options[0]["stayDurationNights"], 10)
        self.assertTrue(options[0]["overnight"])

    def test_extract_one_way_calendar_options_and_followup_from_option(self) -> None:
        base = build_calendar_search_request(
            trip_type="one-way",
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            start_date="2026-09-01",
            end_date="2026-09-30",
        )
        options = extract_calendar_options(
            {
                "calendarOneWay": {
                    "months": [
                        {
                            "year": 2026,
                            "month": 9,
                            "weeks": [
                                {
                                    "days": [
                                        {"date": 1, "minPrice": "USD89.00", "solutionCount": 2},
                                        {"date": 2, "solutionCount": 0},
                                    ]
                                }
                            ],
                        }
                    ]
                }
            }
        )
        request = build_calendar_followup_request_from_option(
            base_calendar_request=base,
            calendar_session="calendar-session",
            calendar_option=options[0],
            page_size=5,
        )

        self.assertEqual(options[0]["tripType"], "one-way")
        self.assertEqual(options[0]["departureDate"], "2026-09-01")
        self.assertEqual(request["name"], "calendarFollowup")
        self.assertEqual(len(request["inputs"]["slices"]), 1)
        self.assertEqual(request["inputs"]["slices"][0]["date"], "2026-09-01")
        self.assertNotIn("layover", request["inputs"])

    def test_booking_details_request_shape(self) -> None:
        base = build_round_trip_exact_request(
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            departure_date="2026-09-10",
            return_date="2026-09-17",
        )
        request = build_booking_details_request(
            base_search_request=base,
            solution_set="solution-set",
            session="session-id",
            solution_id="solution-id",
        )

        self.assertNotIn("name", request)
        self.assertEqual(request["summarizerSet"], "viewDetails")
        self.assertEqual(request["inputs"]["solution"], "solution-set/solution-id")

    def test_summarize_request_can_mark_selected_slices(self) -> None:
        base = build_round_trip_exact_request(
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            departure_date="2026-09-10",
            return_date="2026-09-17",
        )
        request = build_summarize_request(
            base_search_request=base,
            solution_set="solution-set",
            session="session-id",
            summarizer_set="bySlice",
            solution="solution-set/slice-solution-id",
            selected_slice_indices=[0],
            slice_index=1,
            page={"current": 1, "size": 25},
            sorts="-departure",
        )

        self.assertEqual(request["summarizerSet"], "bySlice")
        self.assertEqual(request["inputs"]["solution"], "solution-set/slice-solution-id")
        self.assertTrue(request["inputs"]["slices"][0]["selected"])
        self.assertFalse(request["inputs"]["slices"][1]["selected"])
        self.assertEqual(request["inputs"]["sliceIndex"], 1)
        self.assertEqual(request["inputs"]["sorts"], "-departure")

    def test_named_result_view_builders(self) -> None:
        round_trip_base = build_round_trip_exact_request(
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            departure_date="2026-09-10",
            return_date="2026-09-17",
        )
        one_way_base = build_one_way_exact_request(
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            departure_date="2026-09-10",
        )

        by_slice = build_by_slice_view_request(
            base_search_request=round_trip_base,
            solution_set="solution-set",
            session="session-id",
            solution_id="slice-solution-id",
            selected_slice_indices=[0],
            slice_index=1,
        )
        timebar = build_timebar_view_request(
            base_search_request=round_trip_base,
            solution_set="solution-set",
            session="session-id",
            solution="solution-set/slice-solution-id",
            selected_slice_indices=[0],
            slice_index=1,
        )
        one_way_timebar = build_timebar_view_request(
            base_search_request=one_way_base,
            solution_set="solution-set",
            session="session-id",
        )
        complete = build_slice_selection_complete_request(
            base_search_request=round_trip_base,
            solution_set="solution-set",
            session="session-id",
            solution_id="solution-id",
        )

        self.assertEqual(by_slice["summarizerSet"], "bySlice")
        self.assertEqual(by_slice["inputs"]["solution"], "solution-set/slice-solution-id")
        self.assertTrue(by_slice["inputs"]["slices"][0]["selected"])
        self.assertEqual(timebar["summarizerSet"], "timebar")
        self.assertEqual(timebar["inputs"]["solution"], "solution-set/slice-solution-id")
        self.assertTrue(timebar["inputs"]["slices"][0]["selected"])
        self.assertEqual(timebar["inputs"]["sliceIndex"], 1)
        self.assertEqual(one_way_timebar["summarizerSet"], "timebarsOneWay")
        self.assertEqual(complete["summarizerSet"], "bySliceComplete")
        self.assertEqual(complete["inputs"]["solution"], "solution-set/solution-id")

    def test_fare_rules_request_shape(self) -> None:
        base = build_round_trip_exact_request(
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            departure_date="2026-09-10",
            return_date="2026-09-17",
        )
        request = build_fare_rules_request(
            base_search_request=base,
            solution_set="solution-set",
            session="session-id",
            solution_id="solution-id",
            pricing_index=0,
            fare_index=1,
        )

        self.assertEqual(request["summarizerSet"], "viewRules")
        self.assertEqual(request["inputs"]["solution"], "solution-set/solution-id")
        self.assertEqual(request["inputs"]["fareKeys"], "0/1")

    def test_extract_fare_rule_keys(self) -> None:
        keys = extract_fare_rule_keys(
            {
                "tickets": [
                    {
                        "pricings": [
                            {
                                "fares": [
                                    {
                                        "carrier": "B6",
                                        "code": "L",
                                        "originCity": "LAX",
                                        "destinationCity": "JFK",
                                    }
                                ]
                            }
                        ]
                    }
                ]
            }
        )

        self.assertEqual(keys[0]["fareKeys"], "0/0")
        self.assertEqual(keys[0]["carrier"], "B6")

    def test_extract_booking_details_summary(self) -> None:
        summary = extract_booking_details_summary(
            {
                "id": "details-id",
                "displayTotal": "USD123.00",
                "passengerCount": 1,
                "itinerary": {
                    "distance": 2475,
                    "slices": [
                        {
                            "origin": {"code": "LAX"},
                            "destination": {"code": "JFK"},
                            "departure": "2026-09-10T08:00-07:00",
                            "arrival": "2026-09-10T16:00-04:00",
                            "segments": [
                                {
                                    "carrier": "B6",
                                    "flight": {"number": 424},
                                    "origin": {"code": "LAX"},
                                    "destination": {"code": "JFK"},
                                    "bookingInfos": [{"bookingCode": "Y", "cabin": "COACH"}],
                                    "legs": [
                                        {
                                            "origin": {"code": "LAX"},
                                            "destination": {"code": "JFK"},
                                            "aircraft": {"code": "32S"},
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                },
                "tickets": [
                    {
                        "pricings": [
                            {
                                "displayPrice": "USD123.00",
                                "fares": [{"carrier": "B6", "code": "Y", "originCity": "LAX"}],
                            }
                        ]
                    }
                ],
            }
        )

        self.assertEqual(summary["displayTotal"], "USD123.00")
        self.assertEqual(summary["slices"][0]["origin"], "LAX")
        self.assertEqual(summary["slices"][0]["segments"][0]["bookingCodes"], ["Y"])
        self.assertEqual(summary["pricings"][0]["fares"][0]["code"], "Y")
        self.assertEqual(summary["fareRuleKeys"][0]["fareKeys"], "0/0")

    def test_extract_booking_details_summary_live_shape_prefers_ticket_pricings_and_aircraft_shortname(self) -> None:
        summary = extract_booking_details_summary(
            {
                "bookingDetails": {
                    "id": "live-id",
                    "displayTotal": "USD153.40",
                    "passengerCount": 1,
                    "itinerary": {
                        "slices": [
                            {
                                "origin": {"code": "LAX"},
                                "destination": {"code": "JFK"},
                                "segments": [
                                    {
                                        "carrier": {"code": "B6", "shortName": "JetBlue"},
                                        "flight": {"number": 224},
                                        "legs": [{"aircraft": {"shortName": "Airbus A320"}}],
                                    }
                                ],
                            }
                        ]
                    },
                    "pricings": [{"displayPrice": "USD153.40"}],
                    "tickets": [
                        {
                            "pricings": [
                                {
                                    "displayPrice": "USD153.40",
                                    "fareCalculations": [{"lines": ["LAX B6 NYC 128.37PI2QUEY1"]}],
                                    "notes": ["Non-refundable."],
                                    "fares": [
                                        {
                                            "key": "0/0",
                                            "carrier": "B6",
                                            "code": "PI2QUEY1",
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
        )

        self.assertEqual(summary["slices"][0]["segments"][0]["legs"][0]["aircraft"], "Airbus A320")
        self.assertEqual(summary["pricings"][0]["fareCount"], 1)
        self.assertEqual(summary["pricings"][0]["fares"][0]["code"], "PI2QUEY1")
        self.assertEqual(summary["pricings"][0]["notes"], ["Non-refundable."])
        self.assertEqual(summary["fareRuleKeys"][0]["fareKeys"], "0/0")

    def test_extract_fare_rules_text_handles_string_and_object_blocks(self) -> None:
        summary = extract_fare_rules_text(
            {
                "fareRules": {
                    "carrier": "DL",
                    "code": "TAVTA0Q1",
                    "originCity": "LAX",
                    "destinationCity": "NYC",
                    "ruleSets": [
                        {
                            "rules": [
                                {"category": 0, "blocks": ["APPLICATION TEXT"]},
                                {
                                    "category": 5,
                                    "type": "GENERAL-RULE",
                                    "blocks": [{"title": "Reservations", "text": "BOOK 21 DAYS BEFORE DEPARTURE"}],
                                },
                            ]
                        }
                    ],
                }
            }
        )

        self.assertEqual(summary["carrier"], "DL")
        self.assertEqual(summary["ruleCount"], 2)
        self.assertEqual(summary["rules"][0]["blocks"][0]["text"], "APPLICATION TEXT")
        self.assertEqual(summary["rules"][1]["blocks"][0]["title"], "Reservations")
        self.assertIn("## 0\nAPPLICATION TEXT", summary["fullText"])
        self.assertIn("BOOK 21 DAYS", summary["fullText"])

    def test_extract_fare_rules_text_normalizes_carrier_object(self) -> None:
        summary = extract_fare_rules_text(
            {
                "fareRules": {
                    "carrier": {"code": "B6", "shortName": "JetBlue"},
                    "code": "PI2QUEY1",
                    "ruleSets": [{"rules": [{"category": 0, "blocks": ["APP"]}]}],
                }
            }
        )

        self.assertEqual(summary["carrier"], "B6")
        self.assertIn("## 0\nAPP", summary["fullText"])

    def test_extract_solution_options(self) -> None:
        options = extract_solution_options(
            {
                "session": "session-id",
                "solutionSet": "solution-set",
                "solutionList": {
                    "solutions": [
                        {
                            "id": "whole-trip-id",
                            "displayTotal": "USD123.00",
                            "slices": [
                                {
                                    "departure": "2026-09-10T08:00-07:00",
                                    "arrival": "2026-09-10T16:00-04:00",
                                    "segments": [
                                        {
                                            "carrier": "B6",
                                            "legs": [
                                                {
                                                    "origin": "LAX",
                                                    "destination": "JFK",
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    ]
                },
            }
        )

        self.assertEqual(options[0]["id"], "whole-trip-id")
        self.assertEqual(options[0]["solution"], "solution-set/whole-trip-id")
        self.assertEqual(options[0]["displayTotal"], "USD123.00")
        self.assertEqual(options[0]["slices"][0]["origin"], "LAX")
        self.assertEqual(options[0]["slices"][0]["carrierCodes"], ["B6"])

    def test_extract_solution_options_handles_nested_itinerary_slices(self) -> None:
        options = extract_solution_options(
            {
                "session": "session-id",
                "solutionSet": "solution-set",
                "solutionList": {
                    "solutions": [
                        {
                            "id": "live-shape-id",
                            "displayTotal": "USD376.80",
                            "itinerary": {
                                "distance": {"value": 2475, "unit": "MI"},
                                "slices": [
                                    {
                                        "origin": {"code": "LAX"},
                                        "destination": {"code": "JFK"},
                                        "departure": "2027-03-10T07:00-08:00",
                                        "arrival": "2027-03-10T15:30-04:00",
                                        "duration": 330,
                                        "carriers": [{"code": "AA", "shortName": "American"}],
                                        "flights": ["AA118"],
                                        "stops": [{"code": "ORD"}],
                                    }
                                ],
                            },
                        }
                    ]
                },
            }
        )

        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["sliceCount"], 1)
        self.assertEqual(options[0]["slices"][0]["origin"], "LAX")
        self.assertEqual(options[0]["slices"][0]["destination"], "JFK")
        self.assertEqual(options[0]["slices"][0]["carrierCodes"], ["AA"])
        self.assertEqual(options[0]["slices"][0]["flights"], ["AA118"])
        self.assertEqual(options[0]["slices"][0]["stops"], ["ORD"])
        self.assertEqual(options[0]["slices"][0]["stopCount"], 1)

    def test_extract_solution_options_reads_itinerary_carriers_and_slice_cabins(self) -> None:
        options = extract_solution_options(
            {
                "session": "session-id",
                "solutionSet": "solution-set",
                "solutionList": {
                    "solutions": [
                        {
                            "id": "live-sol",
                            "displayTotal": "USD153.40",
                            "itinerary": {
                                "carriers": [{"code": "B6", "shortName": "JetBlue"}],
                                "singleCarrier": {"code": "B6", "shortName": "JetBlue"},
                                "slices": [
                                    {
                                        "origin": {"code": "LAX"},
                                        "destination": {"code": "JFK"},
                                        "flights": ["B6224"],
                                        "cabins": ["COACH"],
                                    }
                                ],
                            },
                        }
                    ]
                },
            }
        )

        self.assertEqual(options[0]["carrierCodes"], ["B6"])
        self.assertEqual(options[0]["slices"][0]["carrierCodes"], ["B6"])
        self.assertEqual(options[0]["slices"][0]["cabins"], ["COACH"])

    def test_extract_calendar_options_unwraps_api_envelope(self) -> None:
        options = extract_calendar_options(
            {
                "ok": True,
                "data": {
                    "calendarOneWay": {
                        "months": [
                            {
                                "year": 2027,
                                "month": 3,
                                "weeks": [{"days": [{"date": 5, "minPrice": "USD149.00", "solutionCount": 4}]}],
                            }
                        ]
                    }
                },
            }
        )

        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["departureDate"], "2027-03-05")
        self.assertEqual(options[0]["minPrice"], "USD149.00")

    def test_extract_slice_solution_options(self) -> None:
        options = extract_slice_solution_options(
            {
                "solutionSet": "solution-set",
                "solutionListSlice": [
                    {
                        "solutions": [
                            {
                                "solution": {
                                    "id": "slice-solution-id",
                                    "displayTotal": "USD78.00",
                                    "slices": [{"origin": "LAX", "destination": "JFK"}],
                                }
                            }
                        ]
                    }
                ],
            }
        )

        self.assertEqual(options[0]["sliceIndex"], 0)
        self.assertEqual(options[0]["rowIndex"], 0)
        self.assertEqual(options[0]["id"], "slice-solution-id")
        self.assertEqual(options[0]["solution"], "solution-set/slice-solution-id")

    def test_extract_result_metadata(self) -> None:
        metadata = extract_result_metadata(
            {
                "session": "session-id",
                "solutionSet": "solution-set",
                "solutionCount": 12,
                "solutionList": {"solutions": [{"id": "a"}], "pages": {"current": 1, "size": 25}},
                "solutionListSlice": [{"solutions": [{"solution": {"id": "b"}}], "pages": {"current": 1}}],
                "calendar": {"months": [{"weeks": [{"days": [{"date": 1, "minPrice": "USD99.00"}]}]}]},
                "timeline": [{"id": "row"}],
            }
        )

        self.assertEqual(metadata["solutionList"]["returned"], 1)
        self.assertEqual(metadata["solutionListSlice"][0]["returned"], 1)
        self.assertEqual(metadata["calendar"]["pricedDays"], 1)
        self.assertEqual(metadata["timeline"]["rows"], 1)

    def test_build_all_fare_rules_requests(self) -> None:
        base = build_round_trip_exact_request(
            origin_codes=["LAX"],
            destination_codes=["JFK"],
            departure_date="2026-09-10",
            return_date="2026-09-17",
        )
        requests = build_all_fare_rules_requests(
            base_search_request=base,
            solution_set="solution-set",
            session="session-id",
            solution_id="solution-id",
            booking_details={
                "tickets": [
                    {
                        "pricings": [
                            {
                                "fares": [
                                    {"carrier": "B6", "code": "L"},
                                    {"carrier": "B6", "code": "K"},
                                ]
                            }
                        ]
                    }
                ]
            },
        )

        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0]["inputs"]["solution"], "solution-set/solution-id")
        self.assertEqual(requests[0]["inputs"]["fareKeys"], "0/0")
        self.assertEqual(requests[1]["inputs"]["fareKeys"], "0/1")


if __name__ == "__main__":
    unittest.main()
