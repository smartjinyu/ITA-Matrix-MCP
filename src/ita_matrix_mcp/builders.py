"""Helpers that build ITA Matrix search request bodies."""

from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta
from typing import Any

from .client import strip_none
from .constants import CABIN_CLASSES, DEFAULT_PAX, SUMMARIZER_SETS

JsonObject = dict[str, Any]

TIME_WINDOW_PRESETS: dict[int, JsonObject] = {
    0: {"label": "Early Morning (before 8:00)", "min": "00:00", "max": "8:00"},
    1: {"label": "Morning (8:00-11:00)", "min": "8:00", "max": "11:00"},
    2: {"label": "Midday (11:00-14:00)", "min": "11:00", "max": "14:00"},
    3: {"label": "Afternoon (14:00-17:00)", "min": "14:00", "max": "17:00"},
    4: {"label": "Evening (17:00-21:00)", "min": "17:00", "max": "21:00"},
    5: {"label": "Night (after 21:00)", "min": "21:00", "max": "23:59"},
}

SORT_KEYS: dict[str, JsonObject] = {
    "default": {"label": "Price", "column": "price"},
    "carrier": {"label": "Airline", "column": "airline"},
    "departure": {"label": "Departure", "column": "depart"},
    "arrival": {"label": "Arrival", "column": "arrive"},
    "duration": {"label": "Duration", "column": "duration"},
    "airports": {"label": "Airports", "column": "fromto"},
    "stops": {"label": "Stops", "column": "stops"},
    "warnings": {"label": "Advisory", "column": "advisory"},
}

SORT_ALIASES: dict[str, str] = {
    "price": "default",
    "airline": "carrier",
    "depart": "departure",
    "arrive": "arrival",
    "fromto": "airports",
    "advisory": "warnings",
}


def summarizers_for_set(summarizer_set: str) -> list[str]:
    try:
        return list(SUMMARIZER_SETS[summarizer_set])
    except KeyError as exc:
        known = ", ".join(sorted(SUMMARIZER_SETS))
        raise ValueError(f"Unknown summarizer_set {summarizer_set!r}. Known sets: {known}") from exc


def build_page(*, current: int | None = 1, size: int = 25) -> JsonObject:
    """Build the Matrix page object used by search and summarize requests."""

    if size < 1:
        raise ValueError("Page size must be positive")
    if current is None:
        return {"size": int(size)}
    if current < 1:
        raise ValueError("Page current must be positive")
    return {"current": int(current), "size": int(size)}


def build_pax(
    *,
    adults: int = 1,
    children: int = 0,
    infants_in_lap: int = 0,
    infants_in_seat: int = 0,
    seniors: int = 0,
    youth: int = 0,
    extra_pax: JsonObject | None = None,
) -> JsonObject:
    """Build the Matrix passenger-count object from web form fields."""

    pax: JsonObject = {
        "adults": adults,
        "children": children,
        "infantsInLap": infants_in_lap,
        "infantsInSeat": infants_in_seat,
        "seniors": seniors,
        "youth": youth,
    }
    if extra_pax:
        pax.update(deepcopy(extra_pax))
    merged = _merge_pax(pax)
    if any(value < 0 for value in merged.values()):
        raise ValueError("Passenger counts cannot be negative")
    if sum(merged.values()) < 1:
        raise ValueError("At least one passenger is required")
    return merged


def build_sort(active: str = "default", direction: str = "asc") -> str:
    """Build Matrix's sort token from a Material table active key/direction."""

    key = SORT_ALIASES.get(str(active), str(active))
    if key.startswith("-"):
        key = key[1:]
        direction = "desc"
    direction = direction.lower()
    if direction in {"asc", "ascending"}:
        return key
    if direction in {"desc", "descending"}:
        return f"-{key}"
    raise ValueError("Sort direction must be 'asc' or 'desc'")


def build_search_options(
    *,
    cabin: str = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
    extra_options: JsonObject | None = None,
) -> JsonObject:
    """Build advanced search option inputs from the Matrix web form."""

    options: JsonObject = {
        "cabin": _normalize_cabin(cabin),
        "maxStopCount": _optional_limit(max_stop_count),
        "maxLegsRelativeToMin": _optional_limit(max_legs_relative_to_min),
        "changeOfAirport": bool(change_of_airport),
        "checkAvailability": bool(check_availability),
        "currency": currency.upper() if isinstance(currency, str) else currency,
        "salesCity": sales_city.upper() if isinstance(sales_city, str) else sales_city,
    }
    if extra_options:
        options.update(deepcopy(extra_options))
    return strip_none(options)


def build_time_range(min_time: str, max_time: str) -> JsonObject:
    """Build a Matrix time range object, for example `8:00` to `11:00`."""

    return {"min": min_time, "max": max_time}


def build_time_ranges(
    *,
    preset_indices: list[int] | None = None,
    custom_ranges: list[JsonObject] | None = None,
) -> list[JsonObject]:
    """Build preferred-time ranges from Matrix preset indices and/or custom ranges."""

    ranges: list[JsonObject] = []
    for preset_index in preset_indices or []:
        try:
            preset = TIME_WINDOW_PRESETS[int(preset_index)]
        except KeyError as exc:
            raise ValueError("Time preset index must be between 0 and 5") from exc
        ranges.append({"min": preset["min"], "max": preset["max"]})
    for range_ in custom_ranges or []:
        ranges.append(build_time_range(str(range_["min"]), str(range_["max"])))
    return ranges


def build_date_modifier(minus: int = 0, plus: int = 0) -> JsonObject:
    """Build an exact-date modifier object used by the search form."""

    return {"minus": int(minus), "plus": int(plus)}


def build_exact_slice(
    *,
    origin_codes: list[str],
    destination_codes: list[str],
    date_: str,
    date_modifier_minus: int = 0,
    date_modifier_plus: int = 0,
    is_arrival_date: bool = False,
    preferred_time_preset_indices: list[int] | None = None,
    preferred_time_ranges: list[JsonObject] | None = None,
    command_line: str | None = None,
    route_language: str | None = None,
    filter_: JsonObject | None = None,
    extra_fields: JsonObject | None = None,
) -> JsonObject:
    """Build one exact-date slice with advanced Matrix form fields."""

    slice_: JsonObject = {
        "origins": _code_list(origin_codes),
        "destinations": _code_list(destination_codes),
        "date": date_,
        "dateModifier": build_date_modifier(date_modifier_minus, date_modifier_plus),
        "isArrivalDate": is_arrival_date,
        "timeRanges": build_time_ranges(
            preset_indices=preferred_time_preset_indices,
            custom_ranges=preferred_time_ranges,
        )
        or None,
        "commandLine": command_line,
        "routeLanguage": route_language,
        "filter": filter_,
    }
    if extra_fields:
        slice_.update(deepcopy(extra_fields))
    return strip_none(slice_)


def build_top_level_filter(
    *,
    carrier_codes: list[str] | None = None,
    max_stop_counts: list[int] | None = None,
    overnight: bool | None = None,
    currency: str | None = None,
    min_price: int | float | None = None,
    max_price: int | float | None = None,
) -> JsonObject:
    """Build top-level result/calendar filters from Matrix's filter UI."""

    price = None
    if min_price is not None or max_price is not None:
        if currency is None:
            raise ValueError("Price filters require a currency code")
        price = {
            "min": _money_filter_value(currency, min_price if min_price is not None else 0),
            "max": _money_filter_value(currency, max_price if max_price is not None else min_price),
        }

    return strip_none(
        {
            "carriers": {"values": _upper_list(carrier_codes)} if carrier_codes else None,
            "maxStopCount": {"values": [int(value) for value in max_stop_counts]}
            if max_stop_counts is not None
            else None,
            "overnight": {"values": ["OVERNIGHT"]} if overnight else None,
            "price": price,
        }
    )


def build_slice_filter(
    *,
    carrier_codes: list[str] | None = None,
    stop_counts: list[int] | None = None,
    departure_time_ranges: list[JsonObject] | None = None,
    arrival_time_ranges: list[JsonObject] | None = None,
    origin_codes: list[str] | None = None,
    destination_codes: list[str] | None = None,
    warnings: list[str] | None = None,
    duration_min_minutes: int | None = None,
    duration_max_minutes: int | None = None,
) -> JsonObject:
    """Build per-slice filters used by result pages and summarize follow-ups."""

    duration = None
    if duration_min_minutes is not None or duration_max_minutes is not None:
        duration = {
            "min": duration_min_minutes,
            "max": duration_max_minutes,
        }
    return strip_none(
        {
            "carriers": {"values": _upper_list(carrier_codes)} if carrier_codes else None,
            "stopCount": {"values": [int(value) for value in stop_counts]} if stop_counts is not None else None,
            "departureTime": {"ranges": deepcopy(departure_time_ranges)} if departure_time_ranges else None,
            "arrivalTime": {"ranges": deepcopy(arrival_time_ranges)} if arrival_time_ranges else None,
            "origin": {"codes": _upper_list(origin_codes)} if origin_codes else None,
            "destination": {"codes": _upper_list(destination_codes)} if destination_codes else None,
            "warnings": {"values": list(warnings)} if warnings else None,
            "duration": duration,
        }
    )


def build_exact_search_request(
    *,
    slices: list[JsonObject],
    summarizer_set: str = "wholeTrip",
    page: int = 1,
    page_size: int = 25,
    pax: JsonObject | None = None,
    cabin: str = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
    slice_index: int = 0,
    sorts: str = "default",
    filter_: JsonObject | None = None,
    fare_keys: str | None = None,
    session: str | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build a specific-date `/v1/search` body.

    Each slice should contain at least `origins`, `destinations`, and `date`.
    Optional slice fields are passed through, including `dateModifier`,
    `isArrivalDate`, `timeRanges`, `commandLine`, `routeLanguage`, and `filter`.
    """

    if fare_keys is not None and not isinstance(fare_keys, str):
        raise ValueError("fare_keys must be a string such as '0/0'")

    inputs: JsonObject = {
        "filter": filter_,
        "page": build_page(current=page, size=page_size),
        "pax": _merge_pax(pax),
        "slices": [_normalize_exact_slice(s) for s in slices],
        "firstDayOfWeek": "SUNDAY",
        "sliceIndex": slice_index,
        "sorts": sorts,
        "fareKeys": fare_keys,
    }
    inputs.update(
        build_search_options(
            cabin=cabin,
            max_stop_count=max_stop_count,
            max_legs_relative_to_min=max_legs_relative_to_min,
            change_of_airport=change_of_airport,
            check_availability=check_availability,
            currency=currency,
            sales_city=sales_city,
        )
    )
    if extra_inputs:
        inputs.update(deepcopy(extra_inputs))

    request: JsonObject = {
        "name": "specificDatesSlice",
        "session": session,
        "summarizers": summarizers_for_set(summarizer_set),
        "summarizerSet": summarizer_set,
        "inputs": inputs,
    }
    if extra_request_fields:
        request.update(deepcopy(extra_request_fields))
    return strip_none(request)


def build_round_trip_exact_request(
    *,
    origin_codes: list[str],
    destination_codes: list[str],
    departure_date: str,
    return_date: str,
    outbound: JsonObject | None = None,
    inbound: JsonObject | None = None,
    **kwargs: Any,
) -> JsonObject:
    outbound_slice = {
        "origins": origin_codes,
        "destinations": destination_codes,
        "date": departure_date,
    }
    inbound_slice = {
        "origins": destination_codes,
        "destinations": origin_codes,
        "date": return_date,
    }
    if outbound:
        outbound_slice.update(outbound)
    if inbound:
        inbound_slice.update(inbound)
    return build_exact_search_request(slices=[outbound_slice, inbound_slice], **kwargs)


def build_one_way_exact_request(
    *,
    origin_codes: list[str],
    destination_codes: list[str],
    departure_date: str,
    outbound: JsonObject | None = None,
    **kwargs: Any,
) -> JsonObject:
    """Build a one-way exact-date search request."""

    outbound_slice = {
        "origins": origin_codes,
        "destinations": destination_codes,
        "date": departure_date,
    }
    if outbound:
        outbound_slice.update(outbound)
    return build_exact_search_request(slices=[outbound_slice], **kwargs)


def build_multi_city_exact_request(*, slices: list[JsonObject], **kwargs: Any) -> JsonObject:
    """Build a multi-city exact-date search request."""

    if len(slices) < 2:
        raise ValueError("Multi-city search requires at least two slices")
    return build_exact_search_request(slices=slices, **kwargs)


def build_calendar_search_request(
    *,
    trip_type: str,
    origin_codes: list[str],
    destination_codes: list[str],
    start_date: str,
    end_date: str,
    min_stay: int | None = None,
    max_stay: int | None = None,
    page_size: int = 25,
    pax: JsonObject | None = None,
    cabin: str = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
    slice_index: int = 0,
    sorts: str = "default",
    filter_: JsonObject | None = None,
    extra_slice_fields: JsonObject | None = None,
    return_slice_fields: JsonObject | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build a fuzzy calendar `/v1/search` body.

    `trip_type` accepts `round-trip` or `one-way`. Round-trip calendar searches
    use `min_stay`/`max_stay` as the Matrix layover duration range.
    `extra_slice_fields` applies to the outbound slice; `return_slice_fields`
    applies to the return slice when `trip_type == 'round-trip'`.
    """

    trip_type = trip_type.lower()
    if trip_type not in {"round-trip", "one-way"}:
        raise ValueError("Calendar search supports trip_type 'round-trip' or 'one-way'")

    first_slice = {
        "origins": _code_list(origin_codes),
        "destinations": _code_list(destination_codes),
    }
    if extra_slice_fields:
        first_slice.update(deepcopy(extra_slice_fields))
    slices = [first_slice]
    if trip_type == "round-trip":
        return_slice = {
            "origins": _code_list(destination_codes),
            "destinations": _code_list(origin_codes),
        }
        if return_slice_fields:
            return_slice.update(deepcopy(return_slice_fields))
        slices.append(return_slice)

    summarizer_set = "calendarRoundTrip" if trip_type == "round-trip" else "calendarOneWay"
    inputs: JsonObject = {
        "filter": filter_,
        "page": build_page(current=None, size=page_size),
        "pax": _merge_pax(pax),
        "slices": slices,
        "firstDayOfWeek": "SUNDAY",
        "sliceIndex": slice_index,
        "sorts": sorts,
        "startDate": start_date,
        "endDate": end_date,
        "layover": _layover(min_stay, max_stay) if trip_type == "round-trip" else None,
    }
    inputs.update(
        build_search_options(
            cabin=cabin,
            max_stop_count=max_stop_count,
            max_legs_relative_to_min=max_legs_relative_to_min,
            change_of_airport=change_of_airport,
            check_availability=check_availability,
            currency=currency,
            sales_city=sales_city,
        )
    )
    if extra_inputs:
        inputs.update(deepcopy(extra_inputs))

    request: JsonObject = {
        "name": "calendar",
        "summarizers": summarizers_for_set(summarizer_set),
        "summarizerSet": summarizer_set,
        "inputs": inputs,
    }
    if extra_request_fields:
        request.update(deepcopy(extra_request_fields))
    return strip_none(request)


def build_calendar_followup_request(
    *,
    base_calendar_request: JsonObject,
    calendar_session: str,
    departure_date: str,
    return_date: str | None = None,
    stay_duration_nights: int | None = None,
    summarizer_set: str = "wholeTrip",
    page: int = 1,
    page_size: int = 25,
    slice_index: int = 0,
    sorts: str = "default",
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build the `/v1/search` body used after choosing a fuzzy-calendar cell."""

    request = deepcopy(base_calendar_request)
    inputs = request.setdefault("inputs", {})
    inputs.pop("internalUser", None)
    original_slices = inputs.get("slices") or []
    if not original_slices:
        raise ValueError("Calendar followup requires base calendar slices")

    outbound_source = original_slices[0] if isinstance(original_slices[0], dict) else {}
    outbound = deepcopy(outbound_source)
    outbound["origins"] = _code_list(outbound_source.get("origins") or outbound_source.get("origin"))
    outbound["destinations"] = _code_list(outbound_source.get("destinations") or outbound_source.get("destination"))
    outbound["date"] = departure_date
    slices = [_normalize_exact_slice(outbound)]

    is_round_trip = len(original_slices) > 1 or return_date is not None or stay_duration_nights is not None
    if is_round_trip:
        if return_date is None:
            if stay_duration_nights is None:
                raise ValueError("Round-trip calendar followup requires return_date or stay_duration_nights")
            return_date = _add_days(departure_date, stay_duration_nights)
        inbound_source = original_slices[1] if len(original_slices) > 1 and isinstance(original_slices[1], dict) else {}
        inbound = deepcopy(inbound_source)
        inbound["origins"] = _code_list(
            inbound_source.get("origins")
            or inbound_source.get("origin")
            or outbound_source.get("destinations")
            or outbound_source.get("destination")
        )
        inbound["destinations"] = _code_list(
            inbound_source.get("destinations")
            or inbound_source.get("destination")
            or outbound_source.get("origins")
            or outbound_source.get("origin")
        )
        inbound["date"] = return_date
        slices.append(_normalize_exact_slice(inbound))
        stay = stay_duration_nights
        if stay is None:
            stay = (date.fromisoformat(return_date) - date.fromisoformat(departure_date)).days
        inputs["layover"] = {"min": stay, "max": stay}
    else:
        inputs.pop("layover", None)

    inputs["slices"] = slices
    inputs["page"] = build_page(current=page, size=page_size)
    inputs["sliceIndex"] = slice_index
    inputs["sorts"] = sorts
    if extra_inputs:
        inputs.update(deepcopy(extra_inputs))

    request["name"] = "calendarFollowup"
    request["session"] = calendar_session
    request["summarizerSet"] = summarizer_set
    request["summarizers"] = summarizers_for_set(summarizer_set)
    if extra_request_fields:
        request.update(deepcopy(extra_request_fields))
    return strip_none(request)


def extract_calendar_options(calendar_response: JsonObject, *, include_raw: bool = False) -> list[JsonObject]:
    """Extract clickable fuzzy-calendar options from a Matrix calendar response."""

    payload = _unwrap_api_data(calendar_response)
    calendar_payload = payload.get("calendar") or payload.get("calendarOneWay") or payload
    months = calendar_payload.get("months") or []
    trip_type = "round-trip" if "calendar" in payload else "one-way"
    options: list[JsonObject] = []
    for month in months:
        year = int(month["year"])
        month_number = int(month["month"])
        for week in month.get("weeks", []):
            for day in week.get("days", []):
                if day.get("disabled") or not day.get("minPrice"):
                    continue
                departure_date = f"{year:04d}-{month_number:02d}-{int(day['date']):02d}"
                duration_options = day.get("tripDuration", {}).get("options") or []
                if duration_options:
                    for duration_option in duration_options:
                        option = _calendar_option_from_duration(
                            index=len(options),
                            departure_date=departure_date,
                            day=day,
                            duration_option=duration_option,
                            include_raw=include_raw,
                        )
                        options.append(option)
                else:
                    option = {
                        "index": len(options),
                        "tripType": trip_type,
                        "departureDate": departure_date,
                        "returnDate": None,
                        "stayDurationNights": None,
                        "minPrice": day.get("minPrice"),
                        "solutionCount": day.get("solutionCount"),
                    }
                    if include_raw:
                        option["rawDay"] = deepcopy(day)
                    options.append(strip_none(option))
    return options


def build_calendar_followup_request_from_option(
    *,
    base_calendar_request: JsonObject,
    calendar_session: str,
    calendar_option: JsonObject,
    summarizer_set: str = "wholeTrip",
    page: int = 1,
    page_size: int = 25,
    slice_index: int = 0,
    sorts: str = "default",
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build a calendar follow-up request from `extract_calendar_options` output."""

    return build_calendar_followup_request(
        base_calendar_request=base_calendar_request,
        calendar_session=calendar_session,
        departure_date=str(calendar_option["departureDate"]),
        return_date=calendar_option.get("returnDate"),
        stay_duration_nights=calendar_option.get("stayDurationNights"),
        summarizer_set=summarizer_set,
        page=page,
        page_size=page_size,
        slice_index=slice_index,
        sorts=sorts,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )


def build_summarize_request(
    *,
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    summarizer_set: str,
    solution: str | None = None,
    fare_keys: str | None = None,
    selected_slice_indices: list[int] | None = None,
    slice_index: int | None = None,
    page: JsonObject | None = None,
    sorts: str | None = None,
    filters: JsonObject | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build a `/v1/summarize` body from a previous search request."""

    request = deepcopy(base_search_request)
    request.pop("name", None)
    request.pop("bgProgramResponse", None)
    request["solutionSet"] = solution_set
    request["session"] = session
    request["summarizerSet"] = summarizer_set
    request["summarizers"] = summarizers_for_set(summarizer_set)
    inputs = request.setdefault("inputs", {})
    inputs.pop("internalUser", None)
    inputs.pop("selected", None)
    if solution is not None:
        inputs["solution"] = solution
    if fare_keys is not None:
        if not isinstance(fare_keys, str):
            raise ValueError("fare_keys must be a string such as '0/0'")
        inputs["fareKeys"] = fare_keys
    if selected_slice_indices is not None:
        _mark_selected_slices(inputs, selected_slice_indices)
    if slice_index is not None:
        inputs["sliceIndex"] = slice_index
    if page is not None:
        inputs["page"] = deepcopy(page)
    if sorts is not None:
        inputs["sorts"] = sorts
    if filters is not None:
        inputs["filter"] = deepcopy(filters)
    if extra_inputs:
        inputs.update(deepcopy(extra_inputs))
    if extra_request_fields:
        request.update(deepcopy(extra_request_fields))
    return strip_none(request)


def build_by_slice_view_request(
    *,
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    solution_id: str | None = None,
    solution: str | None = None,
    selected_slice_indices: list[int] | None = None,
    slice_index: int | None = None,
    page: JsonObject | None = None,
    sorts: str | None = None,
    filters: JsonObject | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build a `bySlice` result-view summarize request."""

    if solution is None and solution_id is not None:
        solution = f"{solution_set}/{solution_id}"
    return build_summarize_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        summarizer_set="bySlice",
        solution=solution,
        selected_slice_indices=selected_slice_indices,
        slice_index=slice_index,
        page=page,
        sorts=sorts,
        filters=filters,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )


def build_timebar_view_request(
    *,
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    one_way: bool | None = None,
    solution: str | None = None,
    selected_slice_indices: list[int] | None = None,
    slice_index: int | None = None,
    page: JsonObject | None = None,
    sorts: str | None = None,
    filters: JsonObject | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build a Matrix timebar summarize request."""

    if one_way is None:
        one_way = len(base_search_request.get("inputs", {}).get("slices", [])) == 1
    return build_summarize_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        summarizer_set="timebarsOneWay" if one_way else "timebar",
        solution=solution,
        selected_slice_indices=selected_slice_indices,
        slice_index=slice_index,
        page=page,
        sorts=sorts,
        filters=filters,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )


def build_slice_selection_complete_request(
    *,
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    solution_id: str | None = None,
    solution: str | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build a `sliceSelectionsComplete` summarize request for a complete solution."""

    if solution is None:
        if solution_id is None:
            raise ValueError("Slice selection completion requires solution_id or solution")
        solution = f"{solution_set}/{solution_id}"
    return build_summarize_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        summarizer_set="bySliceComplete",
        solution=solution,
        extra_request_fields=extra_request_fields,
    )


def build_booking_details_request(
    *,
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    solution_id: str,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build a verified `bookingDetails` summarize request for a solution."""

    return build_summarize_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        summarizer_set="viewDetails",
        solution=f"{solution_set}/{solution_id}",
        extra_request_fields=extra_request_fields,
    )


def build_fare_rules_request(
    *,
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    solution_id: str | None = None,
    solution: str | None = None,
    pricing_index: int | None = None,
    fare_index: int | None = None,
    fare_keys: str | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build a `fareRules` summarize request.

    The web UI constructs `fareKeys` as `<pricingIndex>/<fareIndex>` and also
    sends `solution` as `<solutionSet>/<solutionId>`.
    """

    if solution is None:
        if solution_id is None:
            raise ValueError("Fare rules require solution_id or solution")
        solution = f"{solution_set}/{solution_id}"

    if fare_keys is None:
        if pricing_index is None or fare_index is None:
            raise ValueError("Fare rules require fare_keys or pricing_index and fare_index")
        fare_keys = f"{pricing_index}/{fare_index}"

    return build_summarize_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        summarizer_set="viewRules",
        solution=solution,
        fare_keys=fare_keys,
        extra_request_fields=extra_request_fields,
    )


def extract_fare_rule_keys(booking_details: JsonObject) -> list[JsonObject]:
    """Return fare rule key candidates from a `bookingDetails` payload."""

    if isinstance(booking_details.get("bookingDetails"), dict):
        booking_details = booking_details["bookingDetails"]
    keys: list[JsonObject] = []
    tickets = booking_details.get("tickets") or []
    if not tickets:
        return keys
    pricings = tickets[0].get("pricings") or []
    for pricing_index, pricing in enumerate(pricings):
        fares = pricing.get("fares") or []
        for fare_index, fare in enumerate(fares):
            keys.append(
                {
                    "fareKeys": fare.get("key") or f"{pricing_index}/{fare_index}",
                    "pricingIndex": pricing_index,
                    "fareIndex": fare_index,
                    "carrier": fare.get("carrier"),
                    "code": fare.get("code"),
                    "originCity": fare.get("originCity"),
                    "destinationCity": fare.get("destinationCity"),
                    "tag": fare.get("tag"),
                    "ptcs": fare.get("ptcs"),
                    "displayAdjustedPrice": fare.get("displayAdjustedPrice"),
                }
            )
    return keys


def extract_booking_details_summary(booking_details: JsonObject, *, include_raw: bool = False) -> JsonObject:
    """Extract a compact itinerary/pricing summary from `bookingDetails`."""

    payload = _unwrap_api_data(booking_details)
    details = payload.get("bookingDetails") if isinstance(payload.get("bookingDetails"), dict) else payload
    itinerary = details.get("itinerary") or {}
    summary: JsonObject = {
        "id": details.get("id"),
        "displayTotal": details.get("displayTotal"),
        "passengerCount": details.get("passengerCount"),
        "distance": itinerary.get("distance"),
        "slices": [
            _booking_slice_summary(index, slice_)
            for index, slice_ in enumerate(itinerary.get("slices") or [])
            if isinstance(slice_, dict)
        ],
        "pricings": _booking_pricing_summaries(details),
        "fareRuleKeys": extract_fare_rule_keys(details),
    }
    if include_raw:
        summary["raw"] = deepcopy(details)
    return strip_none(summary)


def extract_fare_rules_text(fare_rules_response: JsonObject, *, include_raw: bool = False) -> JsonObject:
    """Flatten Matrix `fareRules` responses into readable rule text blocks."""

    payload = _unwrap_api_data(fare_rules_response)
    fare_rules = payload.get("fareRules") if isinstance(payload.get("fareRules"), dict) else payload
    rules: list[JsonObject] = []
    full_text_parts: list[str] = []
    for rule_set_index, rule_set in enumerate(fare_rules.get("ruleSets") or []):
        if not isinstance(rule_set, dict):
            continue
        for rule_index, rule in enumerate(rule_set.get("rules") or []):
            if not isinstance(rule, dict):
                continue
            blocks = [
                _fare_rule_block_summary(block_index, block)
                for block_index, block in enumerate(rule.get("blocks") or [])
            ]
            text = "\n\n".join(block["text"] for block in blocks if block.get("text"))
            entry = strip_none(
                {
                    "ruleSetIndex": rule_set_index,
                    "ruleIndex": rule_index,
                    "category": rule.get("category"),
                    "type": rule.get("type"),
                    "text": text,
                    "blocks": blocks,
                }
            )
            rules.append(entry)
            heading = " / ".join(
                str(value) for value in (entry.get("category"), entry.get("type")) if value is not None and value != ""
            )
            full_text_parts.append(f"## {heading or f'Rule {rule_index}'}\n{text}" if text else f"## {heading}")

    summary: JsonObject = {
        "carrier": _location_code(fare_rules.get("carrier")),
        "code": fare_rules.get("code"),
        "originCity": fare_rules.get("originCity"),
        "destinationCity": fare_rules.get("destinationCity"),
        "ruleCount": len(rules),
        "rules": rules,
        "fullText": "\n\n".join(full_text_parts),
    }
    if include_raw:
        summary["raw"] = deepcopy(fare_rules)
    return strip_none(summary)


def extract_solution_options(search_response: JsonObject, *, include_raw: bool = False) -> list[JsonObject]:
    """Extract selectable whole-trip solutions from a `solutionList` response."""

    payload = _unwrap_api_data(search_response)
    solution_list = payload.get("solutionList") or search_response.get("solutionList") or payload
    solutions = solution_list.get("solutions") or []
    solution_set = payload.get("solutionSet") or search_response.get("solutionSet")
    return [
        _solution_option(
            row,
            index=index,
            solution_set=solution_set,
            include_raw=include_raw,
        )
        for index, row in enumerate(solutions)
        if isinstance(row, dict)
    ]


def extract_slice_solution_options(result_view_response: JsonObject, *, include_raw: bool = False) -> list[JsonObject]:
    """Extract selectable per-slice flight options from a `solutionListSlice` response."""

    payload = _unwrap_api_data(result_view_response)
    solution_set = payload.get("solutionSet") or result_view_response.get("solutionSet")
    options: list[JsonObject] = []
    for slice_index, solution_list in enumerate(payload.get("solutionListSlice") or []):
        if not isinstance(solution_list, dict):
            continue
        for row_index, row in enumerate(solution_list.get("solutions") or []):
            if not isinstance(row, dict):
                continue
            option = _solution_option(
                row,
                index=len(options),
                solution_set=solution_set,
                include_raw=include_raw,
            )
            option["sliceIndex"] = solution_list.get("sliceIndex", slice_index)
            option["rowIndex"] = row_index
            options.append(strip_none(option))
    return options


def extract_result_metadata(response: JsonObject) -> JsonObject:
    """Extract pagination/count metadata from Matrix search or summarize responses."""

    payload = _unwrap_api_data(response)
    metadata: JsonObject = {
        "session": payload.get("session"),
        "solutionSet": payload.get("solutionSet"),
        "solutionCount": payload.get("solutionCount"),
    }

    solution_list = payload.get("solutionList")
    if isinstance(solution_list, dict):
        metadata["solutionList"] = _solution_list_metadata(solution_list)

    solution_list_slice = payload.get("solutionListSlice")
    if isinstance(solution_list_slice, list):
        metadata["solutionListSlice"] = [
            strip_none(
                {
                    "sliceIndex": item.get("sliceIndex", index) if isinstance(item, dict) else index,
                    **(_solution_list_metadata(item) if isinstance(item, dict) else {}),
                }
            )
            for index, item in enumerate(solution_list_slice)
        ]

    if isinstance(payload.get("calendar"), dict):
        metadata["calendar"] = _calendar_metadata(payload["calendar"])
    if isinstance(payload.get("calendarOneWay"), dict):
        metadata["calendarOneWay"] = _calendar_metadata(payload["calendarOneWay"])
    if isinstance(payload.get("timeline"), list):
        metadata["timeline"] = {"rows": len(payload["timeline"])}

    return strip_none(metadata)


def build_all_fare_rules_requests(
    *,
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    solution_id: str,
    booking_details: JsonObject,
    extra_request_fields: JsonObject | None = None,
) -> list[JsonObject]:
    """Build one fare-rules request for every fare in booking details."""

    return [
        build_fare_rules_request(
            base_search_request=base_search_request,
            solution_set=solution_set,
            session=session,
            solution_id=solution_id,
            pricing_index=entry["pricingIndex"],
            fare_index=entry["fareIndex"],
            extra_request_fields=extra_request_fields,
        )
        for entry in extract_fare_rule_keys(booking_details)
    ]


def _normalize_exact_slice(slice_: JsonObject) -> JsonObject:
    normalized = deepcopy(slice_)
    normalized["origins"] = _code_list(normalized.get("origins") or normalized.get("origin"))
    normalized["destinations"] = _code_list(
        normalized.get("destinations") or normalized.get("destination") or normalized.get("dest")
    )
    if "date" not in normalized:
        raise ValueError("Each exact slice must include a date")
    normalized.setdefault("dateModifier", {"minus": 0, "plus": 0})
    normalized.setdefault("isArrivalDate", False)
    normalized.pop("origin", None)
    normalized.pop("destination", None)
    normalized.pop("dest", None)
    return normalized


def _unwrap_api_data(response: JsonObject) -> JsonObject:
    data = response.get("data")
    if response.get("ok") is True and isinstance(data, dict):
        return data
    return response


def _solution_option(
    row: JsonObject,
    *,
    index: int,
    solution_set: str | None,
    include_raw: bool,
) -> JsonObject:
    solution = row.get("solution") if isinstance(row.get("solution"), dict) else row
    itinerary = solution.get("itinerary") if isinstance(solution.get("itinerary"), dict) else {}
    solution_id = solution.get("id") or row.get("id")
    slices = _solution_slices(solution)
    itinerary_carriers = sorted(
        {
            str(code)
            for carrier in (itinerary.get("carriers") or [])
            if (code := _location_code(carrier))
        }
    )
    single_carrier = _location_code(itinerary.get("singleCarrier"))
    if not itinerary_carriers and single_carrier:
        itinerary_carriers = [str(single_carrier)]
    fallback_slice_carriers = itinerary_carriers if len(itinerary_carriers) == 1 else None
    option: JsonObject = {
        "index": index,
        "id": solution_id,
        "solution": f"{solution_set}/{solution_id}" if solution_set and solution_id else None,
        "displayTotal": _first_present(row, solution, itinerary, keys=("displayTotal", "displayPrice", "minPrice")),
        "total": _first_present(row, solution, itinerary, keys=("total", "price")),
        "duration": _first_present(row, solution, itinerary, keys=("duration", "elapsedTime")),
        "distance": _first_present(row, solution, itinerary, keys=("distance",)),
        "carrierCodes": itinerary_carriers or None,
        "advisories": _first_present(row, solution, itinerary, keys=("advisories", "warnings")),
        "sliceCount": len(slices),
        "slices": [
            _summarize_solution_slice(slice_index, slice_, fallback_carriers=fallback_slice_carriers)
            for slice_index, slice_ in enumerate(slices)
        ],
    }
    if include_raw:
        option["raw"] = deepcopy(row)
    return strip_none(option)


def _booking_slice_summary(index: int, slice_: JsonObject) -> JsonObject:
    segments = [segment for segment in slice_.get("segments", []) if isinstance(segment, dict)]
    return strip_none(
        {
            "index": index,
            "origin": _location_code(slice_.get("origin")),
            "destination": _location_code(slice_.get("destination")),
            "departure": slice_.get("departure"),
            "arrival": slice_.get("arrival"),
            "stopCount": slice_.get("stopCount"),
            "segments": [
                _booking_segment_summary(segment_index, segment)
                for segment_index, segment in enumerate(segments)
            ],
        }
    )


def _booking_segment_summary(index: int, segment: JsonObject) -> JsonObject:
    booking_infos = [info for info in segment.get("bookingInfos", []) if isinstance(info, dict)]
    legs = [leg for leg in segment.get("legs", []) if isinstance(leg, dict)]
    return strip_none(
        {
            "index": index,
            "carrier": _location_code(segment.get("carrier")),
            "flight": _flight_number(segment.get("flight")),
            "origin": _location_code(segment.get("origin")),
            "destination": _location_code(segment.get("destination")),
            "departure": segment.get("departure"),
            "arrival": segment.get("arrival"),
            "duration": segment.get("duration"),
            "bookingCodes": [info.get("bookingCode") for info in booking_infos if info.get("bookingCode")],
            "cabins": [info.get("cabin") for info in booking_infos if info.get("cabin")],
            "legs": [_booking_leg_summary(leg_index, leg) for leg_index, leg in enumerate(legs)],
        }
    )


def _booking_leg_summary(index: int, leg: JsonObject) -> JsonObject:
    return strip_none(
        {
            "index": index,
            "origin": _location_code(leg.get("origin")),
            "destination": _location_code(leg.get("destination")),
            "departure": leg.get("departure"),
            "arrival": leg.get("arrival"),
            "duration": leg.get("duration"),
            "aircraft": _location_code(leg.get("aircraft")),
            "services": leg.get("services"),
        }
    )


def _booking_pricing_summaries(details: JsonObject) -> list[JsonObject]:
    tickets = details.get("tickets") or []
    pricings = tickets[0].get("pricings") if tickets and isinstance(tickets[0], dict) else None
    if not pricings:
        pricings = details.get("pricings") or []
    return [
        strip_none(
            {
                "index": index,
                "displayPrice": pricing.get("displayPrice"),
                "fareCount": len(pricing.get("fares") or []),
                "fares": [
                    strip_none(
                        {
                            "index": fare_index,
                            "carrier": fare.get("carrier"),
                            "code": fare.get("code"),
                            "originCity": fare.get("originCity"),
                            "destinationCity": fare.get("destinationCity"),
                            "tag": fare.get("tag"),
                            "ptcs": fare.get("ptcs"),
                            "displayAdjustedPrice": fare.get("displayAdjustedPrice"),
                        }
                    )
                    for fare_index, fare in enumerate(pricing.get("fares") or [])
                    if isinstance(fare, dict)
                ],
                "notes": pricing.get("notes"),
                "fareCalculations": pricing.get("fareCalculations"),
            }
        )
        for index, pricing in enumerate(pricings or [])
        if isinstance(pricing, dict)
    ]


def _fare_rule_block_summary(index: int, block: Any) -> JsonObject:
    if isinstance(block, str):
        return {"index": index, "text": block}
    if isinstance(block, dict):
        text = block.get("text")
        if text is None:
            text = block.get("content") or block.get("value")
        return strip_none(
            {
                "index": index,
                "title": block.get("title") or block.get("heading"),
                "text": text if text is not None else str(block),
            }
        )
    return {"index": index, "text": str(block)}


def _solution_slices(solution: JsonObject) -> list[JsonObject]:
    slices = solution.get("slices")
    if not slices and isinstance(solution.get("itinerary"), dict):
        slices = solution["itinerary"].get("slices")
    return [slice_ for slice_ in (slices or []) if isinstance(slice_, dict)]


def _summarize_solution_slices(solution: JsonObject) -> list[JsonObject]:
    return [
        _summarize_solution_slice(index, slice_)
        for index, slice_ in enumerate(_solution_slices(solution))
    ]


def _summarize_solution_slice(
    index: int,
    slice_: JsonObject,
    *,
    fallback_carriers: list[str] | None = None,
) -> JsonObject:
    segments = [segment for segment in slice_.get("segments", []) if isinstance(segment, dict)]
    legs = [
        leg
        for segment in segments
        for leg in segment.get("legs", [])
        if isinstance(leg, dict)
    ]
    first_leg = legs[0] if legs else {}
    last_leg = legs[-1] if legs else {}

    carrier_values: set[str] = set()
    for carrier in slice_.get("carriers") or []:
        code = _location_code(carrier)
        if code:
            carrier_values.add(str(code))
    for segment in segments:
        for raw_carrier in (
            segment.get("carrier"),
            segment.get("marketingCarrier"),
            segment.get("airline"),
        ):
            code = _location_code(raw_carrier)
            if code:
                carrier_values.add(str(code))
    carriers = sorted(carrier_values) or (list(fallback_carriers) if fallback_carriers else [])
    cabins = [str(cabin) for cabin in (slice_.get("cabins") or []) if cabin]

    flights = [
        str(_flight_number(flight))
        for flight in (slice_.get("flights") or [])
        if flight
    ]
    if not flights and segments:
        flights = [
            str(_flight_number(segment.get("flight")))
            for segment in segments
            if segment.get("flight")
        ]

    raw_stops = slice_.get("stops") or []
    stop_codes = [str(_location_code(stop)) for stop in raw_stops if _location_code(stop)]
    stop_count = slice_.get("stopCount")
    if stop_count is None and raw_stops:
        stop_count = len(raw_stops)

    return strip_none(
        {
            "index": index,
            "origin": _location_code(_first_present(slice_, first_leg, keys=("origin", "originCode"))),
            "destination": _location_code(_first_present(slice_, last_leg, keys=("destination", "destinationCode"))),
            "departure": _first_present(slice_, first_leg, keys=("departure", "departureTime")),
            "arrival": _first_present(slice_, last_leg, keys=("arrival", "arrivalTime")),
            "duration": _first_present(slice_, keys=("duration", "elapsedTime")),
            "stopCount": stop_count,
            "stops": stop_codes or None,
            "carrierCodes": carriers or None,
            "cabins": cabins or None,
            "flights": flights or None,
            "segmentCount": len(segments) if segments else None,
            "legCount": len(legs) if legs else None,
        }
    )


def _location_code(value: Any) -> Any:
    if isinstance(value, dict):
        return value.get("code") or value.get("iataCode") or value.get("name") or value.get("shortName") or value
    return value


def _flight_number(value: Any) -> Any:
    if isinstance(value, dict):
        carrier = value.get("carrier") or value.get("airline")
        number = value.get("number")
        if carrier and number:
            return f"{_location_code(carrier)}{number}"
        return number or value.get("id") or value
    return value


def _first_present(*objects: JsonObject, keys: tuple[str, ...]) -> Any:
    for object_ in objects:
        for key in keys:
            if isinstance(object_, dict) and object_.get(key) is not None:
                return object_[key]
    return None


def _solution_list_metadata(solution_list: JsonObject) -> JsonObject:
    metadata = {
        "returned": len(solution_list.get("solutions") or []),
    }
    for key in (
        "page",
        "pages",
        "current",
        "size",
        "total",
        "totalPages",
        "solutionCount",
        "filteredSolutionCount",
        "nextPageToken",
        "hasMore",
    ):
        if key in solution_list:
            metadata[key] = solution_list[key]
    return strip_none(metadata)


def _calendar_metadata(calendar_payload: JsonObject) -> JsonObject:
    months = calendar_payload.get("months") or []
    priced_days = 0
    duration_options = 0
    for month in months:
        if not isinstance(month, dict):
            continue
        for week in month.get("weeks", []) or []:
            if not isinstance(week, dict):
                continue
            for day in week.get("days", []) or []:
                if not isinstance(day, dict) or day.get("disabled") or not day.get("minPrice"):
                    continue
                priced_days += 1
                duration_options += len(day.get("tripDuration", {}).get("options") or [])
    return strip_none(
        {
            "months": len(months),
            "pricedDays": priced_days,
            "durationOptions": duration_options or None,
        }
    )


def _code_list(value: Any) -> list[str]:
    if value is None:
        raise ValueError("Slice origin/destination codes are required")
    if isinstance(value, str):
        return [value.upper()]
    return [str(item).upper() for item in value]


def _upper_list(value: list[str] | None) -> list[str]:
    return [str(item).upper() for item in value or []]


def _money_filter_value(currency: str, amount: int | float | None) -> str | None:
    if amount is None:
        return None
    if isinstance(amount, float) and amount.is_integer():
        amount = int(amount)
    return f"{currency.upper()}{amount}"


def _normalize_cabin(cabin: str) -> str:
    normalized = cabin.upper().replace("_", "-")
    if normalized == "PREMIUM":
        normalized = "PREMIUM-COACH"
    if normalized not in CABIN_CLASSES:
        known = ", ".join(CABIN_CLASSES)
        raise ValueError(f"Unknown cabin {cabin!r}. Known cabins: {known}")
    return normalized


def _optional_limit(value: int | None) -> int | None:
    if value is None:
        return None
    value = int(value)
    if value < 0:
        return None
    return value


def _merge_pax(pax: JsonObject | None) -> JsonObject:
    merged = dict(DEFAULT_PAX)
    if pax:
        merged.update({k: int(v) for k, v in pax.items() if v is not None})
    return merged


def _layover(min_stay: int | None, max_stay: int | None) -> JsonObject | None:
    if min_stay is None and max_stay is None:
        return None
    if min_stay is None or max_stay is None:
        value = min_stay if min_stay is not None else max_stay
        return {"min": value, "max": value}
    return {"min": min_stay, "max": max_stay}


def _add_days(date_text: str, days: int) -> str:
    return (date.fromisoformat(date_text) + timedelta(days=int(days))).isoformat()


def _calendar_option_from_duration(
    *,
    index: int,
    departure_date: str,
    day: JsonObject,
    duration_option: JsonObject,
    include_raw: bool,
) -> JsonObject:
    stay_duration = duration_option.get("tripLength")
    return_date = None
    solution = duration_option.get("solution") or {}
    slices = _solution_slices(solution)
    if len(slices) > 1 and isinstance(slices[1].get("departure"), str):
        return_date = slices[1]["departure"][:10]
    elif stay_duration is not None:
        return_date = _add_days(departure_date, int(stay_duration))

    option: JsonObject = {
        "index": index,
        "tripType": "round-trip",
        "departureDate": departure_date,
        "returnDate": return_date,
        "stayDurationNights": int(stay_duration) if stay_duration is not None else None,
        "minPrice": duration_option.get("minPrice") or day.get("minPrice"),
        "minPriceInSummary": duration_option.get("minPriceInSummary"),
        "minPriceInWeek": day.get("minPriceInWeek"),
        "solutionCount": duration_option.get("solutionCount") or day.get("solutionCount"),
        "overnight": duration_option.get("solution", {}).get("ext", {}).get("warnings", {}).get("overnight"),
    }
    if include_raw:
        option["rawDay"] = deepcopy(day)
        option["rawOption"] = deepcopy(duration_option)
    return strip_none(option)


def _mark_selected_slices(inputs: JsonObject, selected_slice_indices: list[int]) -> None:
    slices = inputs.get("slices")
    if not isinstance(slices, list):
        raise ValueError("Selected slice indices require inputs.slices")
    selected = {int(index) for index in selected_slice_indices}
    for index, slice_ in enumerate(slices):
        if not isinstance(slice_, dict):
            raise ValueError("Each slice must be an object to mark selected slices")
        slice_["selected"] = index in selected
