"""FastMCP server exposing ITA Matrix web API functionality."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from .builders import (
    SORT_KEYS,
    TIME_WINDOW_PRESETS,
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
    build_slice_filter,
    build_slice_selection_complete_request,
    build_search_options,
    build_sort,
    build_summarize_request,
    build_timebar_view_request,
    build_time_ranges,
    build_top_level_filter,
    extract_calendar_options,
    extract_booking_details_summary,
    extract_fare_rule_keys,
    extract_fare_rules_text,
    extract_result_metadata,
    extract_slice_solution_options,
    extract_solution_options,
)
from .client import ItaMatrixApiError, ItaMatrixClient
from .constants import (
    API_BASE_URL,
    CABIN_CLASSES,
    CABIN_DISPLAY_NAMES,
    CONTENT_API_BASE_URL,
    DEFAULT_PAX,
    EXTRA_STOP_OPTIONS,
    STOP_LIMIT_OPTIONS,
    SUMMARIZER_SETS,
)


JsonObject = dict[str, Any]
CodeInput = str | list[str]
AirportCodes = Annotated[
    list[str],
    Field(
        description=(
            "Airport, city, or multi-airport city codes, for example ['PVG'], ['TYO'], "
            "or ['NRT', 'HND']."
        )
    ),
]
DateText = Annotated[str, Field(description="Date in YYYY-MM-DD format.")]
TripType = Annotated[
    Literal["round-trip", "one-way"],
    Field(description="Calendar trip type. Must be lowercase: 'round-trip' or 'one-way'."),
]


class PaxInput(BaseModel):
    """Passenger counts for ITA Matrix searches."""

    model_config = ConfigDict(extra="allow")

    adults: int = Field(default=1, ge=0, description="Adult passenger count.")
    children: int = Field(default=0, ge=0, description="Child passenger count.")
    infantsInLap: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices("infantsInLap", "infants_in_lap"),
        description="Infants travelling in lap.",
    )
    infantsInSeat: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices("infantsInSeat", "infants_in_seat"),
        description="Infants travelling in their own seat.",
    )
    seniors: int = Field(default=0, ge=0, description="Senior passenger count.")
    youth: int = Field(default=0, ge=0, description="Youth passenger count.")


class ExactSliceInput(BaseModel):
    """One specific-date ITA Matrix slice."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    origin: CodeInput = Field(
        validation_alias=AliasChoices("origin", "origins"),
        description=(
            "Slice origin code or codes, for example 'TYO' or ['NRT', 'HND']. "
            "Use this key inside multi-city slices, not origin_codes."
        ),
    )
    destination: CodeInput = Field(
        validation_alias=AliasChoices("destination", "destinations", "dest"),
        description=(
            "Slice destination code or codes, for example 'OSA' or ['KIX', 'ITM']. "
            "Use this key inside multi-city slices, not destination_codes."
        ),
    )
    date: DateText
    dateModifier: JsonObject | None = Field(
        default=None,
        description="Optional exact-date flexibility object such as {'minus': 1, 'plus': 1}.",
    )
    isArrivalDate: bool | None = Field(default=None, description="Whether date is an arrival date.")
    timeRanges: list[JsonObject] | None = Field(
        default=None,
        description="Optional preferred time ranges, for example [{'min': '8:00', 'max': '11:00'}].",
    )
    commandLine: str | None = Field(default=None, description="Optional Matrix routing code/extension syntax.")
    routeLanguage: str | None = Field(default=None, description="Optional Matrix route language string.")
    filter: JsonObject | None = Field(default=None, description="Optional per-slice result filter object.")


mcp = FastMCP(name="ITA Matrix MCP")


def _client() -> ItaMatrixClient:
    return ItaMatrixClient()


def _api_result(callable_: Any, *args: Any, **kwargs: Any) -> JsonObject:
    try:
        return {"ok": True, "data": callable_(*args, **kwargs)}
    except ItaMatrixApiError as exc:
        return {"ok": False, **exc.to_dict()}


def _dump_input(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="python", exclude_none=True)
    if isinstance(value, list | tuple):
        return [_dump_input(item) for item in value]
    if isinstance(value, dict):
        return {key: _dump_input(item) for key, item in value.items()}
    return value


@mcp.resource(
    "ita-matrix://api-research",
    annotations={"readOnlyHint": True, "idempotentHint": True},
)
def api_research_notes() -> str:
    """Return the local ITA Matrix API research notes."""

    docs_path = Path(__file__).resolve().parents[2] / "docs" / "ita-matrix-api.md"
    if not docs_path.exists():
        return "No API research notes found."
    return docs_path.read_text(encoding="utf-8")


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_api_metadata() -> JsonObject:
    """Return discovered hosts, summarizer sets, and high-level API metadata."""

    return {
        "api_base_url": API_BASE_URL,
        "content_api_base_url": CONTENT_API_BASE_URL,
        "summarizer_sets": SUMMARIZER_SETS,
        "location_types": [
            "CITIES_AND_AIRPORTS",
            "SALES_CITIES",
            "airportOrMultiAirportCity",
        ],
        "endpoints": [
            "GET /v1/currencies",
            "GET /v1/locationTypes/{location_type}/locationCodes/{code}",
            "GET /v1/locationTypes/{location_type}/partialNames/{partial_name}/locations",
            "POST /v1/geosearch/findairportsnearcoords",
            "POST /v1/search",
            "POST /v1/summarize",
        ],
        "verified_flows": [
            "exact round-trip search",
            "exact one-way search",
            "exact multi-city search",
            "fuzzy calendar search",
            "calendar followup search",
            "calendar option extraction",
            "by-slice result view",
            "timebar result view",
            "one-way timebar result view",
            "selected-slice followup",
            "slice selection complete",
            "booking details",
            "raw complete fare rules",
        ],
        "time_window_presets": TIME_WINDOW_PRESETS,
        "sort_keys": SORT_KEYS,
        "passenger_fields": DEFAULT_PAX,
        "cabin_classes": CABIN_CLASSES,
        "cabin_display_names": CABIN_DISPLAY_NAMES,
        "stop_limit_options": STOP_LIMIT_OPTIONS,
        "extra_stop_options": EXTRA_STOP_OPTIONS,
    }


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_list_currencies(page_size: int | None = None, page_token: str | None = None) -> JsonObject:
    """List currencies supported by ITA Matrix."""

    return _api_result(_client().list_currencies, page_size=page_size, page_token=page_token)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_get_location_code(
    code: str,
    location_type: str = "airportOrMultiAirportCity",
) -> JsonObject:
    """Resolve an exact airport, city, or multi-airport city code."""

    return _api_result(_client().get_location_code, location_type, code)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_autocomplete_locations(
    partial_name: str,
    location_type: str = "CITIES_AND_AIRPORTS",
    page_size: int = 10,
    page_token: str | None = None,
) -> JsonObject:
    """Autocomplete airports/cities or sales cities by partial name."""

    return _api_result(
        _client().autocomplete_locations,
        location_type,
        partial_name,
        page_size=page_size,
        page_token=page_token,
    )


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_find_airports_near_coords(
    latitude: float,
    longitude: float,
    radius: float = 50,
    units: str = "MI",
) -> JsonObject:
    """Find airports near latitude/longitude, matching the web app geo search."""

    return _api_result(
        _client().find_airports_near_coords,
        latitude,
        longitude,
        radius=radius,
        units=units,
    )


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_build_time_ranges(
    preset_indices: list[int] | None = None,
    custom_ranges: list[JsonObject] | None = None,
) -> JsonObject:
    """Build preferred-time ranges from Matrix preset indices or custom min/max objects."""

    return {"ok": True, "timeRanges": build_time_ranges(preset_indices=preset_indices, custom_ranges=custom_ranges)}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_build_date_modifier(minus: int = 0, plus: int = 0) -> JsonObject:
    """Build a Matrix exact-date modifier object."""

    return {"ok": True, "dateModifier": build_date_modifier(minus=minus, plus=plus)}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_build_page(current: int | None = 1, size: int = 25) -> JsonObject:
    """Build a Matrix page object for search or summarize follow-ups."""

    return {"ok": True, "page": build_page(current=current, size=size)}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_build_pax(
    adults: int = 1,
    children: int = 0,
    infants_in_lap: int = 0,
    infants_in_seat: int = 0,
    seniors: int = 0,
    youth: int = 0,
    extra_pax: JsonObject | None = None,
) -> JsonObject:
    """Build a Matrix passenger-count object using web form passenger fields."""

    return {
        "ok": True,
        "pax": build_pax(
            adults=adults,
            children=children,
            infants_in_lap=infants_in_lap,
            infants_in_seat=infants_in_seat,
            seniors=seniors,
            youth=youth,
            extra_pax=extra_pax,
        ),
    }


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_build_sort(active: str = "default", direction: str = "asc") -> JsonObject:
    """Build a Matrix sort token; descending tokens are prefixed with `-`."""

    return {"ok": True, "sorts": build_sort(active=active, direction=direction), "knownSortKeys": SORT_KEYS}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_build_search_options(
    cabin: Annotated[
        str,
        Field(description="Cabin class such as COACH, PREMIUM-COACH, BUSINESS, or FIRST."),
    ] = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
    extra_options: JsonObject | None = None,
) -> JsonObject:
    """Build advanced search option inputs such as cabin, stops, currency, and availability."""

    return {
        "ok": True,
        "options": build_search_options(
            cabin=cabin,
            max_stop_count=max_stop_count,
            max_legs_relative_to_min=max_legs_relative_to_min,
            change_of_airport=change_of_airport,
            check_availability=check_availability,
            currency=currency,
            sales_city=sales_city,
            extra_options=extra_options,
        ),
    }


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_build_exact_slice(
    origin_codes: AirportCodes,
    destination_codes: AirportCodes,
    date: DateText,
    date_modifier_minus: int = 0,
    date_modifier_plus: int = 0,
    is_arrival_date: bool = False,
    preferred_time_preset_indices: list[int] | None = None,
    preferred_time_ranges: list[JsonObject] | None = None,
    command_line: str | None = None,
    route_language: str | None = None,
    filters: JsonObject | None = None,
    extra_fields: JsonObject | None = None,
) -> JsonObject:
    """Build one exact-date slice with advanced Matrix form fields."""

    return {
        "ok": True,
        "slice": build_exact_slice(
            origin_codes=origin_codes,
            destination_codes=destination_codes,
            date_=date,
            date_modifier_minus=date_modifier_minus,
            date_modifier_plus=date_modifier_plus,
            is_arrival_date=is_arrival_date,
            preferred_time_preset_indices=preferred_time_preset_indices,
            preferred_time_ranges=preferred_time_ranges,
            command_line=command_line,
            route_language=route_language,
            filter_=filters,
            extra_fields=extra_fields,
        ),
    }


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_build_top_level_filter(
    carrier_codes: list[str] | None = None,
    max_stop_counts: list[int] | None = None,
    overnight: bool | None = None,
    currency: str | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
) -> JsonObject:
    """Build top-level carrier/stops/overnight/price filters."""

    return {
        "ok": True,
        "filter": build_top_level_filter(
            carrier_codes=carrier_codes,
            max_stop_counts=max_stop_counts,
            overnight=overnight,
            currency=currency,
            min_price=min_price,
            max_price=max_price,
        ),
    }


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_build_slice_filter(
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
    """Build per-slice result filters used by Matrix result views."""

    return {
        "ok": True,
        "filter": build_slice_filter(
            carrier_codes=carrier_codes,
            stop_counts=stop_counts,
            departure_time_ranges=departure_time_ranges,
            arrival_time_ranges=arrival_time_ranges,
            origin_codes=origin_codes,
            destination_codes=destination_codes,
            warnings=warnings,
            duration_min_minutes=duration_min_minutes,
            duration_max_minutes=duration_max_minutes,
        ),
    }


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_build_exact_search_request(
    slices: Annotated[
        list[ExactSliceInput],
        Field(
            description=(
                "Specific-date slices. Each item should use origin, destination, and date; "
                "do not use origin_codes/destination_codes inside slices."
            )
        ),
    ],
    summarizer_set: str = "wholeTrip",
    page: int = 1,
    page_size: int = 25,
    pax: PaxInput | None = None,
    cabin: Annotated[
        str,
        Field(description="Cabin class such as COACH, PREMIUM-COACH, BUSINESS, or FIRST."),
    ] = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
    slice_index: int = 0,
    sorts: str = "default",
    filters: JsonObject | None = None,
    fare_keys: list[str] | None = None,
    session: str | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build but do not send a specific-date Matrix search request."""

    request = build_exact_search_request(
        slices=_dump_input(slices),
        summarizer_set=summarizer_set,
        page=page,
        page_size=page_size,
        pax=_dump_input(pax),
        cabin=cabin,
        max_stop_count=max_stop_count,
        max_legs_relative_to_min=max_legs_relative_to_min,
        change_of_airport=change_of_airport,
        check_availability=check_availability,
        currency=currency,
        sales_city=sales_city,
        slice_index=slice_index,
        sorts=sorts,
        filter_=filters,
        fare_keys=fare_keys,
        session=session,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return {"ok": True, "request": request}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_search_exact(
    slices: Annotated[
        list[ExactSliceInput],
        Field(
            description=(
                "Specific-date slices. Each item should use origin, destination, and date; "
                "do not use origin_codes/destination_codes inside slices."
            )
        ),
    ],
    summarizer_set: str = "wholeTrip",
    page: int = 1,
    page_size: int = 25,
    pax: PaxInput | None = None,
    cabin: Annotated[
        str,
        Field(description="Cabin class such as COACH, PREMIUM-COACH, BUSINESS, or FIRST."),
    ] = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
    slice_index: int = 0,
    sorts: str = "default",
    filters: JsonObject | None = None,
    fare_keys: list[str] | None = None,
    session: str | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Run an exact-date search for one-way, round-trip, or multi-city slices."""

    request = build_exact_search_request(
        slices=_dump_input(slices),
        summarizer_set=summarizer_set,
        page=page,
        page_size=page_size,
        pax=_dump_input(pax),
        cabin=cabin,
        max_stop_count=max_stop_count,
        max_legs_relative_to_min=max_legs_relative_to_min,
        change_of_airport=change_of_airport,
        check_availability=check_availability,
        currency=currency,
        sales_city=sales_city,
        slice_index=slice_index,
        sorts=sorts,
        filter_=filters,
        fare_keys=fare_keys,
        session=session,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return _api_result(_client().search, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_search_round_trip_exact(
    origin_codes: AirportCodes,
    destination_codes: AirportCodes,
    departure_date: DateText,
    return_date: DateText,
    summarizer_set: str = "wholeTrip",
    page: int = 1,
    page_size: int = 25,
    pax: PaxInput | None = None,
    cabin: Annotated[
        str,
        Field(description="Cabin class such as COACH, PREMIUM-COACH, BUSINESS, or FIRST."),
    ] = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
    outbound: JsonObject | None = None,
    inbound: JsonObject | None = None,
) -> JsonObject:
    """Run a convenience round-trip exact-date search."""

    request = build_round_trip_exact_request(
        origin_codes=origin_codes,
        destination_codes=destination_codes,
        departure_date=departure_date,
        return_date=return_date,
        outbound=outbound,
        inbound=inbound,
        summarizer_set=summarizer_set,
        page=page,
        page_size=page_size,
        pax=_dump_input(pax),
        cabin=cabin,
        max_stop_count=max_stop_count,
        max_legs_relative_to_min=max_legs_relative_to_min,
        change_of_airport=change_of_airport,
        check_availability=check_availability,
        currency=currency,
        sales_city=sales_city,
    )
    return _api_result(_client().search, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_search_one_way_exact(
    origin_codes: AirportCodes,
    destination_codes: AirportCodes,
    departure_date: DateText,
    summarizer_set: str = "wholeTrip",
    page: int = 1,
    page_size: int = 25,
    pax: PaxInput | None = None,
    cabin: Annotated[
        str,
        Field(description="Cabin class such as COACH, PREMIUM-COACH, BUSINESS, or FIRST."),
    ] = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
    outbound: JsonObject | None = None,
) -> JsonObject:
    """Run a convenience one-way exact-date search."""

    request = build_one_way_exact_request(
        origin_codes=origin_codes,
        destination_codes=destination_codes,
        departure_date=departure_date,
        outbound=outbound,
        summarizer_set=summarizer_set,
        page=page,
        page_size=page_size,
        pax=_dump_input(pax),
        cabin=cabin,
        max_stop_count=max_stop_count,
        max_legs_relative_to_min=max_legs_relative_to_min,
        change_of_airport=change_of_airport,
        check_availability=check_availability,
        currency=currency,
        sales_city=sales_city,
    )
    return _api_result(_client().search, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_search_multi_city_exact(
    slices: Annotated[
        list[ExactSliceInput],
        Field(
            min_length=2,
            description=(
                "At least two exact slices, e.g. "
                "[{'origin': 'TYO', 'destination': 'OSA', 'date': '2026-08-06'}, "
                "{'origin': 'OSA', 'destination': 'TYO', 'date': '2026-08-21'}]. "
                "Use origin/destination/date inside each slice, not origin_codes/destination_codes."
            ),
        ),
    ],
    summarizer_set: str = "wholeTrip",
    page: int = 1,
    page_size: int = 25,
    pax: PaxInput | None = None,
    cabin: Annotated[
        str,
        Field(description="Cabin class such as COACH, PREMIUM-COACH, BUSINESS, or FIRST."),
    ] = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
) -> JsonObject:
    """Run a convenience multi-city exact-date search."""

    request = build_multi_city_exact_request(
        slices=_dump_input(slices),
        summarizer_set=summarizer_set,
        page=page,
        page_size=page_size,
        pax=_dump_input(pax),
        cabin=cabin,
        max_stop_count=max_stop_count,
        max_legs_relative_to_min=max_legs_relative_to_min,
        change_of_airport=change_of_airport,
        check_availability=check_availability,
        currency=currency,
        sales_city=sales_city,
    )
    return _api_result(_client().search, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_build_calendar_search_request(
    trip_type: TripType,
    origin_codes: AirportCodes,
    destination_codes: AirportCodes,
    start_date: DateText,
    end_date: DateText,
    min_stay: int | None = None,
    max_stay: int | None = None,
    page_size: int = 25,
    pax: PaxInput | None = None,
    cabin: Annotated[
        str,
        Field(description="Cabin class such as COACH, PREMIUM-COACH, BUSINESS, or FIRST."),
    ] = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
    filters: JsonObject | None = None,
    extra_slice_fields: JsonObject | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build but do not send a fuzzy calendar search request.

    Use lowercase `round-trip` for round-trip calendars.
    """

    request = build_calendar_search_request(
        trip_type=trip_type,
        origin_codes=origin_codes,
        destination_codes=destination_codes,
        start_date=start_date,
        end_date=end_date,
        min_stay=min_stay,
        max_stay=max_stay,
        page_size=page_size,
        pax=_dump_input(pax),
        cabin=cabin,
        max_stop_count=max_stop_count,
        max_legs_relative_to_min=max_legs_relative_to_min,
        change_of_airport=change_of_airport,
        check_availability=check_availability,
        currency=currency,
        sales_city=sales_city,
        filter_=filters,
        extra_slice_fields=extra_slice_fields,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return {"ok": True, "request": request}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_search_calendar(
    trip_type: TripType,
    origin_codes: AirportCodes,
    destination_codes: AirportCodes,
    start_date: DateText,
    end_date: DateText,
    min_stay: int | None = None,
    max_stay: int | None = None,
    page_size: int = 25,
    pax: PaxInput | None = None,
    cabin: Annotated[
        str,
        Field(description="Cabin class such as COACH, PREMIUM-COACH, BUSINESS, or FIRST."),
    ] = "COACH",
    max_stop_count: int | None = None,
    max_legs_relative_to_min: int | None = 1,
    change_of_airport: bool = True,
    check_availability: bool = True,
    currency: str | None = None,
    sales_city: str | None = None,
    filters: JsonObject | None = None,
    extra_slice_fields: JsonObject | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Run a fuzzy calendar search, including round-trip duration ranges.

    Use lowercase `round-trip` for round-trip calendars.
    """

    request = build_calendar_search_request(
        trip_type=trip_type,
        origin_codes=origin_codes,
        destination_codes=destination_codes,
        start_date=start_date,
        end_date=end_date,
        min_stay=min_stay,
        max_stay=max_stay,
        page_size=page_size,
        pax=_dump_input(pax),
        cabin=cabin,
        max_stop_count=max_stop_count,
        max_legs_relative_to_min=max_legs_relative_to_min,
        change_of_airport=change_of_airport,
        check_availability=check_availability,
        currency=currency,
        sales_city=sales_city,
        filter_=filters,
        extra_slice_fields=extra_slice_fields,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return _api_result(_client().search, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_extract_calendar_options(
    calendar_response: JsonObject,
    include_raw: bool = False,
) -> JsonObject:
    """Extract clickable date/duration options from a calendar search response."""

    return {"ok": True, "options": extract_calendar_options(calendar_response, include_raw=include_raw)}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_extract_solution_options(
    search_response: JsonObject,
    include_raw: bool = False,
) -> JsonObject:
    """Extract selectable whole-trip solutions from a `solutionList` response."""

    return {"ok": True, "options": extract_solution_options(search_response, include_raw=include_raw)}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_extract_slice_solution_options(
    result_view_response: JsonObject,
    include_raw: bool = False,
) -> JsonObject:
    """Extract selectable per-slice options from a `solutionListSlice` response."""

    return {"ok": True, "options": extract_slice_solution_options(result_view_response, include_raw=include_raw)}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_extract_result_metadata(response: JsonObject) -> JsonObject:
    """Extract session, solution-set, counts, and page metadata from a Matrix response."""

    return {"ok": True, "metadata": extract_result_metadata(response)}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_extract_booking_details_summary(
    booking_details: JsonObject,
    include_raw: bool = False,
) -> JsonObject:
    """Extract itinerary slices, segments, pricing, and fare rule keys from bookingDetails."""

    return {"ok": True, "summary": extract_booking_details_summary(booking_details, include_raw=include_raw)}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_extract_fare_rules_text(
    fare_rules_response: JsonObject,
    include_raw: bool = False,
) -> JsonObject:
    """Flatten fareRules into readable rule text while preserving rule categories."""

    return {"ok": True, "fareRulesText": extract_fare_rules_text(fare_rules_response, include_raw=include_raw)}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_build_calendar_followup_request(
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
    """Build but do not send a Matrix calendar follow-up search request."""

    request = build_calendar_followup_request(
        base_calendar_request=base_calendar_request,
        calendar_session=calendar_session,
        departure_date=departure_date,
        return_date=return_date,
        stay_duration_nights=stay_duration_nights,
        summarizer_set=summarizer_set,
        page=page,
        page_size=page_size,
        slice_index=slice_index,
        sorts=sorts,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return {"ok": True, "request": request}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_build_calendar_followup_request_from_option(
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
    """Build a calendar follow-up request from an extracted calendar option."""

    request = build_calendar_followup_request_from_option(
        base_calendar_request=base_calendar_request,
        calendar_session=calendar_session,
        calendar_option=calendar_option,
        summarizer_set=summarizer_set,
        page=page,
        page_size=page_size,
        slice_index=slice_index,
        sorts=sorts,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return {"ok": True, "request": request}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_search_calendar_followup(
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
    """Run the search Matrix performs after selecting a fuzzy-calendar cell."""

    request = build_calendar_followup_request(
        base_calendar_request=base_calendar_request,
        calendar_session=calendar_session,
        departure_date=departure_date,
        return_date=return_date,
        stay_duration_nights=stay_duration_nights,
        summarizer_set=summarizer_set,
        page=page,
        page_size=page_size,
        slice_index=slice_index,
        sorts=sorts,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return _api_result(_client().search, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_search_calendar_followup_from_option(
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
    """Run a Matrix calendar follow-up search from an extracted calendar option."""

    request = build_calendar_followup_request_from_option(
        base_calendar_request=base_calendar_request,
        calendar_session=calendar_session,
        calendar_option=calendar_option,
        summarizer_set=summarizer_set,
        page=page,
        page_size=page_size,
        slice_index=slice_index,
        sorts=sorts,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return _api_result(_client().search, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_search_raw(request_body: JsonObject) -> JsonObject:
    """Run `/v1/search` with an arbitrary body for full advanced UI coverage."""

    return _api_result(_client().search, request_body)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_build_summarize_request(
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    summarizer_set: str,
    solution: str | None = None,
    fare_keys: str | None = None,
    selected: JsonObject | None = None,
    selected_slice_indices: list[int] | None = None,
    slice_index: int | None = None,
    page: JsonObject | None = None,
    sorts: str | None = None,
    filters: JsonObject | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Build but do not send a `/v1/summarize` request."""

    request = build_summarize_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        summarizer_set=summarizer_set,
        solution=solution,
        fare_keys=fare_keys,
        selected=selected,
        selected_slice_indices=selected_slice_indices,
        slice_index=slice_index,
        page=page,
        sorts=sorts,
        filters=filters,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return {"ok": True, "request": request}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_get_result_view(
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    summarizer_set: str,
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
    """Fetch Matrix result views such as by-slice, timebar, and selected-slice followups."""

    if solution is None and solution_id is not None:
        solution = f"{solution_set}/{solution_id}"
    request = build_summarize_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        summarizer_set=summarizer_set,
        solution=solution,
        selected_slice_indices=selected_slice_indices,
        slice_index=slice_index,
        page=page,
        sorts=sorts,
        filters=filters,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return _api_result(_client().summarize, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_get_by_slice_view(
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
    """Fetch Matrix's individual-flights/by-slice result view."""

    request = build_by_slice_view_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        solution_id=solution_id,
        solution=solution,
        selected_slice_indices=selected_slice_indices,
        slice_index=slice_index,
        page=page,
        sorts=sorts,
        filters=filters,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return _api_result(_client().summarize, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_get_timebar_view(
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    one_way: bool | None = None,
    page: JsonObject | None = None,
    sorts: str | None = None,
    filters: JsonObject | None = None,
    extra_inputs: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Fetch Matrix's time bars view for one-way or multi-slice searches."""

    request = build_timebar_view_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        one_way=one_way,
        page=page,
        sorts=sorts,
        filters=filters,
        extra_inputs=extra_inputs,
        extra_request_fields=extra_request_fields,
    )
    return _api_result(_client().summarize, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_get_slice_selection_complete(
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    solution_id: str | None = None,
    solution: str | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Fetch `sliceSelectionsComplete` for a complete Matrix solution."""

    request = build_slice_selection_complete_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        solution_id=solution_id,
        solution=solution,
        extra_request_fields=extra_request_fields,
    )
    return _api_result(_client().summarize, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_get_booking_details(
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    solution_id: str,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Fetch booking details for a solution returned by `/v1/search`."""

    request = build_booking_details_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        solution_id=solution_id,
        extra_request_fields=extra_request_fields,
    )
    return _api_result(_client().summarize, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_get_fare_rules(
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    solution_id: str | None = None,
    solution: str | None = None,
    pricing_index: int | None = 0,
    fare_index: int | None = 0,
    fare_keys: str | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Fetch fare rules for a solution and pricing/fare index."""

    request = build_fare_rules_request(
        base_search_request=base_search_request,
        solution_set=solution_set,
        session=session,
        solution_id=solution_id,
        solution=solution,
        pricing_index=pricing_index,
        fare_index=fare_index,
        fare_keys=fare_keys,
        extra_request_fields=extra_request_fields,
    )
    return _api_result(_client().summarize, request)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_get_all_fare_rules_for_solution(
    base_search_request: JsonObject,
    solution_set: str,
    session: str,
    solution_id: str,
    booking_details: JsonObject | None = None,
    extra_request_fields: JsonObject | None = None,
) -> JsonObject:
    """Fetch raw complete fare rules for every fare in a Matrix solution."""

    client = _client()
    try:
        if booking_details is None:
            details_request = build_booking_details_request(
                base_search_request=base_search_request,
                solution_set=solution_set,
                session=session,
                solution_id=solution_id,
            )
            details_response = client.summarize(details_request)
            booking_details = details_response["bookingDetails"]

        fare_rule_keys = extract_fare_rule_keys(booking_details)
        requests = build_all_fare_rules_requests(
            base_search_request=base_search_request,
            solution_set=solution_set,
            session=session,
            solution_id=solution_id,
            booking_details=booking_details,
            extra_request_fields=extra_request_fields,
        )
        fare_rules = []
        for key_info, request in zip(fare_rule_keys, requests, strict=True):
            fare_rules.append(
                {
                    "key": key_info,
                    "request": request,
                    "response": client.summarize(request),
                }
            )
        return {
            "ok": True,
            "bookingDetails": booking_details,
            "fareRuleKeys": fare_rule_keys,
            "fareRules": fare_rules,
        }
    except ItaMatrixApiError as exc:
        return {"ok": False, **exc.to_dict()}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "status_code": None, "payload": None}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
def ita_matrix_extract_fare_rule_keys(booking_details: JsonObject) -> JsonObject:
    """List fare rule key candidates from a bookingDetails response."""

    return {"ok": True, "fare_rule_keys": extract_fare_rule_keys(booking_details)}


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_summarize_raw(request_body: JsonObject) -> JsonObject:
    """Run `/v1/summarize` with an arbitrary body from a previous search."""

    return _api_result(_client().summarize, request_body)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
def ita_matrix_raw_api_request(
    method: str,
    path: str,
    query_params: JsonObject | None = None,
    body: Any = None,
) -> JsonObject:
    """Call a discovered Matrix API path directly for research or new UI features."""

    return _api_result(_client().request, method, path, query_params=query_params, body=body)


def main() -> None:
    """Run the MCP server over stdio."""

    mcp.run()


if __name__ == "__main__":
    main()
