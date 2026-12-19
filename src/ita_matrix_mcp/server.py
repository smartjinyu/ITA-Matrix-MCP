"""Self-hostable FastMCP server exposing ITA Matrix web API functionality."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import get_version
from .builders import (
    SORT_KEYS,
    TIME_WINDOW_PRESETS,
    build_all_fare_rules_requests,
    build_booking_details_request,
    build_calendar_followup_request,
    build_calendar_followup_request_from_option,
    build_calendar_search_request,
    build_exact_search_request,
    build_fare_rules_request,
    build_page,
    build_summarize_request,
    build_timebar_view_request,
    extract_booking_details_summary,
    extract_calendar_options,
    extract_fare_rule_keys,
    extract_fare_rules_text,
    extract_result_metadata,
    extract_slice_solution_options,
    extract_solution_options,
)
from .cache import SearchCache, SearchCacheEntry, TTLCache, canonical_cache_key
from .client import ItaMatrixApiError, ItaMatrixClient, redact_proxy_url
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

logger = logging.getLogger(__name__)

JsonObject = dict[str, Any]
CodeInput = str | list[str]
AirportCodes = Annotated[
    list[str],
    Field(description="Airport, city, or multi-airport city codes, e.g. ['LAX'], ['TYO'], or ['NRT', 'HND']."),
]
DateText = Annotated[str, Field(description="Date in YYYY-MM-DD format.")]
TripType = Annotated[
    Literal["round-trip", "one-way"],
    Field(description="Calendar trip type: lowercase 'round-trip' or 'one-way'."),
]
CabinClass = Annotated[
    str,
    Field(description="Cabin class: COACH, PREMIUM-COACH, BUSINESS, or FIRST."),
]
ForceRefresh = Annotated[
    bool,
    Field(description="Bypass cached response and fetch fresh live data from ITA Matrix."),
]


class PaxInput(BaseModel):
    """Passenger counts for ITA Matrix searches."""

    model_config = ConfigDict(extra="allow")

    adults: int = Field(default=1, ge=0, description="Adult passengers.")
    children: int = Field(default=0, ge=0, description="Child passengers.")
    infantsInLap: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices("infantsInLap", "infants_in_lap"),
        description="Infants in lap.",
    )
    infantsInSeat: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices("infantsInSeat", "infants_in_seat"),
        description="Infants in seat.",
    )
    seniors: int = Field(default=0, ge=0, description="Senior passengers.")
    youth: int = Field(default=0, ge=0, description="Youth passengers.")


class ExactSliceInput(BaseModel):
    """One specific-date ITA Matrix flight slice."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    origin: CodeInput = Field(
        validation_alias=AliasChoices("origin", "origins"),
        description="Origin airport/city code or list of codes, e.g. 'LAX' or ['NRT', 'HND'].",
    )
    destination: CodeInput = Field(
        validation_alias=AliasChoices("destination", "destinations", "dest"),
        description="Destination airport/city code or list of codes, e.g. 'JFK' or ['KIX', 'ITM'].",
    )
    date: DateText
    dateModifier: JsonObject | None = Field(
        default=None,
        description="Optional date flexibility, e.g. {'minus': 1, 'plus': 1}.",
    )
    isArrivalDate: bool | None = Field(default=None, description="Interpret date as arrival date.")
    timeRanges: list[JsonObject] | None = Field(
        default=None,
        description="Preferred departure/arrival time windows, e.g. [{'min': '8:00', 'max': '11:00'}].",
    )
    commandLine: str | None = Field(
        default=None,
        description="Matrix extension codes, e.g. '-overnight; alliance star-alliance'.",
    )
    routeLanguage: str | None = Field(
        default=None,
        description="Matrix routing codes, e.g. 'UA+' or 'NRT'.",
    )
    filter: JsonObject | None = Field(default=None, description="Optional per-slice result filter object.")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning("Invalid int for %s=%r; using default %s", name, raw, default)
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning("Invalid float for %s=%r; using default %s", name, raw, default)
        return default


def _parse_auth_tokens(*, auth_tokens: str | None = None) -> dict[str, dict[str, Any]]:
    """Parse static bearer tokens from explicit arg or `MCP_AUTH_TOKENS` env var.

    Supports a single raw token (`secret`), comma-separated tokens (`secret1,secret2`),
    or labeled entries (`antigravity:secret1,claude:secret2`).
    """

    token_map: dict[str, dict[str, Any]] = {}
    raw_tokens = auth_tokens if auth_tokens is not None else os.environ.get("MCP_AUTH_TOKENS", "")

    if raw_tokens and raw_tokens.strip():
        for index, raw_item in enumerate(raw_tokens.split(","), start=1):
            item = raw_item.strip()
            if not item:
                continue
            if ":" in item:
                label, secret = item.split(":", 1)
                client_id = label.strip() or f"mcp-client-{index}"
                token_value = secret.strip()
            else:
                client_id = f"mcp-client-{index}"
                token_value = item
            if token_value:
                token_map[token_value] = {"client_id": client_id, "scopes": ["mcp:all"]}

    return token_map


def _dump_input(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="python", exclude_none=True)
    if isinstance(value, list | tuple):
        return [_dump_input(item) for item in value]
    if isinstance(value, dict):
        return {key: _dump_input(item) for key, item in value.items()}
    return value


def _log_tool_call(tool_name: str, started_at: float, *, ok: bool, cached: bool = False) -> None:
    duration_ms = (time.perf_counter() - started_at) * 1000.0
    logger.info("tool=%s ok=%s cached=%s duration_ms=%.1f", tool_name, ok, cached, duration_ms)


def _api_result(
    tool_name: str,
    callable_: Any,
    *args: Any,
    static_cache: TTLCache | None = None,
    cache_key: str | None = None,
    force_refresh: bool = False,
    **kwargs: Any,
) -> JsonObject:
    started_at = time.perf_counter()
    if static_cache is not None and cache_key is not None and not force_refresh:
        cached_data = static_cache.get(cache_key)
        if cached_data is not None:
            _log_tool_call(tool_name, started_at, ok=True, cached=True)
            return {"ok": True, "cached": True, "data": cached_data}

    try:
        data = callable_(*args, **kwargs)
    except ItaMatrixApiError as exc:
        _log_tool_call(tool_name, started_at, ok=False)
        return {"ok": False, **exc.to_dict()}
    except ValueError as exc:
        _log_tool_call(tool_name, started_at, ok=False)
        return {"ok": False, "error": str(exc), "status_code": None, "payload": None}

    if static_cache is not None and cache_key is not None:
        static_cache.set(cache_key, data)
    _log_tool_call(tool_name, started_at, ok=True, cached=False)
    result: JsonObject = {"ok": True, "data": data}
    if static_cache is not None and cache_key is not None:
        result["cached"] = False
    return result


def _resolve_solution_id(
    entry: SearchCacheEntry,
    *,
    solution_id: str | None,
    option_index: int | None,
) -> tuple[str | None, str | None]:
    if solution_id:
        if "/" in solution_id and entry.solution_set and solution_id.startswith(f"{entry.solution_set}/"):
            return solution_id.split("/", 1)[1], None
        return solution_id, None
    if option_index is not None:
        if not entry.options:
            return None, "Cached search contains no selectable options; provide solution_id or run a solution-list view"
        if option_index < 0 or option_index >= len(entry.options):
            return None, f"option_index {option_index} is out of range (0..{len(entry.options) - 1})"
        resolved = entry.options[option_index].get("id")
        if not resolved:
            return None, f"Option at index {option_index} does not contain a solution id"
        return str(resolved), None
    return None, "Provide either solution_id or option_index"


def _find_docs_path() -> Path | None:
    candidates = [
        Path(__file__).resolve().parents[2] / "docs" / "ita-matrix-api.md",
        Path.cwd() / "docs" / "ita-matrix-api.md",
        Path("/app/docs/ita-matrix-api.md"),
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def _find_skill_path() -> Path | None:
    candidates = [
        Path(__file__).resolve().parents[2] / "skills" / "ita-matrix" / "SKILL.md",
        Path.cwd() / "skills" / "ita-matrix" / "SKILL.md",
        Path("/app/skills/ita-matrix/SKILL.md"),
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def create_server(
    *,
    client: ItaMatrixClient | None = None,
    search_cache: SearchCache | None = None,
    static_cache: TTLCache | None = None,
    auth_tokens: str | None = None,
    require_auth: bool | None = None,
) -> FastMCP:
    """Create and configure the ITA Matrix FastMCP server instance."""

    token_map = _parse_auth_tokens(auth_tokens=auth_tokens)
    must_require_auth = _env_bool("MCP_REQUIRE_AUTH", False) if require_auth is None else require_auth
    if must_require_auth and not token_map:
        raise RuntimeError("MCP_REQUIRE_AUTH is enabled, but MCP_AUTH_TOKENS is not configured.")

    auth_provider = StaticTokenVerifier(tokens=token_map) if token_map else None
    api_client = client or ItaMatrixClient()
    cache = search_cache or SearchCache(
        max_entries=_env_int("ITA_MATRIX_CACHE_MAX_ENTRIES", 256),
        ttl_seconds=_env_float("ITA_MATRIX_CACHE_TTL_SECONDS", 1800.0),
        dedupe_ttl_seconds=_env_float("ITA_MATRIX_SEARCH_DEDUPE_TTL_SECONDS", 180.0),
    )
    lookup_cache = static_cache or TTLCache(
        max_entries=_env_int("ITA_MATRIX_STATIC_CACHE_MAX_ENTRIES", 512),
        ttl_seconds=_env_float("ITA_MATRIX_STATIC_CACHE_TTL_SECONDS", 86400.0),
    )

    @asynccontextmanager
    async def _lifespan(_server: FastMCP) -> AsyncIterator[None]:
        try:
            yield
        finally:
            logger.info("Shutting down ITA Matrix MCP server and closing pooled HTTP sessions.")
            api_client.close()

    server_version = get_version()

    server = FastMCP(
        name="ITA Matrix MCP",
        version=server_version,
        auth=auth_provider,
        lifespan=_lifespan,
    )

    @server.custom_route("/health", methods=["GET"])
    async def health_check(_request: Request) -> JSONResponse:
        """Unauthenticated health probe for Docker, Portainer, and reverse proxies."""

        return JSONResponse(
            {
                "status": "ok",
                "service": "ita-matrix-mcp",
                "version": server_version,
                "auth_enabled": bool(token_map),
                "cache_entries": cache.size(),
                "static_cache_entries": lookup_cache.size(),
                "outbound_routes": len(api_client.routes),
            }
        )

    @server.resource(
        "ita-matrix://api-research",
        annotations={"readOnlyHint": True, "idempotentHint": True},
    )
    def api_research_notes() -> str:
        """Return the local ITA Matrix API research notes."""

        docs_path = _find_docs_path()
        if docs_path is None:
            return "No API research notes found."
        return docs_path.read_text(encoding="utf-8")

    @server.resource(
        "ita-matrix://playbook",
        annotations={"readOnlyHint": True, "idempotentHint": True},
    )
    def ita_matrix_playbook() -> str:
        """Return the ITA Matrix MCP execution playbook and live-verified QPX syntax reference."""

        skill_path = _find_skill_path()
        if skill_path is None:
            return "No ITA Matrix playbook found."
        return skill_path.read_text(encoding="utf-8")

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False})
    def ita_matrix_api_metadata() -> JsonObject:
        """Return ITA Matrix constants: cabins, sort keys, time presets, stop options, and summarizer sets."""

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
            "time_window_presets": TIME_WINDOW_PRESETS,
            "sort_keys": SORT_KEYS,
            "passenger_fields": DEFAULT_PAX,
            "cabin_classes": CABIN_CLASSES,
            "cabin_display_names": CABIN_DISPLAY_NAMES,
            "stop_limit_options": STOP_LIMIT_OPTIONS,
            "extra_stop_options": EXTRA_STOP_OPTIONS,
        }

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
    def ita_matrix_search_flights(
        slices: Annotated[
            list[ExactSliceInput],
            Field(
                min_length=1,
                description=(
                    "One or more flight slices (1=one-way, 2=round-trip, 2+=multi-city). "
                    "Each slice requires origin, destination, and date, and optionally supports "
                    "routeLanguage, commandLine, dateModifier, timeRanges, and filter."
                ),
            ),
        ],
        cabin: CabinClass = "COACH",
        pax: PaxInput | None = None,
        max_stop_count: int | None = None,
        max_legs_relative_to_min: int | None = 1,
        change_of_airport: bool = True,
        check_availability: bool = True,
        currency: str | None = None,
        sales_city: str | None = None,
        sorts: str = "default",
        filters: JsonObject | None = None,
        summarizer_set: str = "wholeTrip",
        page: int = 1,
        page_size: int = 25,
        force_refresh: ForceRefresh = False,
        include_raw: bool = False,
    ) -> JsonObject:
        """Search exact-date flights (one-way, round-trip, or multi-city) and cache search_id for follow-ups."""

        started_at = time.perf_counter()
        try:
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
                sorts=sorts,
                filter_=filters,
            )
        except ValueError as exc:
            _log_tool_call("ita_matrix_search_flights", started_at, ok=False)
            return {"ok": False, "error": str(exc), "status_code": None, "payload": None}

        if not force_refresh:
            cached_entry = cache.find_recent(kind="exact", request=request)
            if cached_entry is not None:
                _log_tool_call("ita_matrix_search_flights", started_at, ok=True, cached=True)
                result: JsonObject = {
                    "ok": True,
                    "cached": True,
                    "search_id": cached_entry.search_id,
                    "metadata": cached_entry.metadata,
                    "options": cached_entry.options,
                }
                if include_raw and cached_entry.raw is not None:
                    result["raw"] = cached_entry.raw
                return result

        try:
            response = api_client.search(request)
        except ItaMatrixApiError as exc:
            _log_tool_call("ita_matrix_search_flights", started_at, ok=False)
            return {"ok": False, **exc.to_dict()}

        options = (
            extract_slice_solution_options(response)
            if summarizer_set == "bySlice"
            else extract_solution_options(response)
        )
        metadata = extract_result_metadata(response)
        entry = cache.store(
            kind="exact",
            request=request,
            session=response.get("session"),
            solution_set=response.get("solutionSet"),
            options=options,
            metadata=metadata,
            raw=response,
        )
        _log_tool_call("ita_matrix_search_flights", started_at, ok=True, cached=False)
        result = {
            "ok": True,
            "cached": False,
            "search_id": entry.search_id,
            "metadata": metadata,
            "options": options,
        }
        if include_raw:
            result["raw"] = response
        return result

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
    def ita_matrix_search_calendar(
        trip_type: TripType,
        origin_codes: AirportCodes,
        destination_codes: AirportCodes,
        start_date: DateText,
        end_date: DateText,
        min_stay: int | None = None,
        max_stay: int | None = None,
        cabin: CabinClass = "COACH",
        pax: PaxInput | None = None,
        max_stop_count: int | None = None,
        max_legs_relative_to_min: int | None = 1,
        change_of_airport: bool = True,
        check_availability: bool = True,
        currency: str | None = None,
        sales_city: str | None = None,
        filters: JsonObject | None = None,
        extra_slice_fields: Annotated[
            JsonObject | None,
            Field(
                description=(
                    "Optional outbound slice fields, e.g. "
                    "{'routeLanguage': 'UA+', 'commandLine': 'alliance star-alliance'}."
                )
            ),
        ] = None,
        return_slice_fields: Annotated[
            JsonObject | None,
            Field(
                description=(
                    "Optional return slice fields for round-trip calendars, e.g. "
                    "{'routeLanguage': 'UA+', 'commandLine': '-overnight'}."
                )
            ),
        ] = None,
        page_size: int = 25,
        force_refresh: ForceRefresh = False,
        include_raw: bool = False,
    ) -> JsonObject:
        """Run a fuzzy calendar price search across a date window and cache search_id for follow-up."""

        started_at = time.perf_counter()
        try:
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
                return_slice_fields=return_slice_fields,
            )
        except ValueError as exc:
            _log_tool_call("ita_matrix_search_calendar", started_at, ok=False)
            return {"ok": False, "error": str(exc), "status_code": None, "payload": None}

        if not force_refresh:
            cached_entry = cache.find_recent(kind="calendar", request=request)
            if cached_entry is not None:
                _log_tool_call("ita_matrix_search_calendar", started_at, ok=True, cached=True)
                result: JsonObject = {
                    "ok": True,
                    "cached": True,
                    "search_id": cached_entry.search_id,
                    "metadata": cached_entry.metadata,
                    "options": cached_entry.options,
                }
                if include_raw and cached_entry.raw is not None:
                    result["raw"] = cached_entry.raw
                return result

        try:
            response = api_client.search(request)
        except ItaMatrixApiError as exc:
            _log_tool_call("ita_matrix_search_calendar", started_at, ok=False)
            return {"ok": False, **exc.to_dict()}

        options = extract_calendar_options(response)
        metadata = extract_result_metadata(response)
        entry = cache.store(
            kind="calendar",
            request=request,
            session=response.get("session"),
            solution_set=response.get("solutionSet"),
            options=options,
            metadata=metadata,
            raw=response,
        )
        _log_tool_call("ita_matrix_search_calendar", started_at, ok=True, cached=False)
        result = {
            "ok": True,
            "cached": False,
            "search_id": entry.search_id,
            "metadata": metadata,
            "options": options,
        }
        if include_raw:
            result["raw"] = response
        return result

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
    def ita_matrix_calendar_followup(
        search_id: str,
        option_index: int | None = None,
        departure_date: DateText | None = None,
        return_date: DateText | None = None,
        stay_duration_nights: int | None = None,
        summarizer_set: str = "wholeTrip",
        page: int = 1,
        page_size: int = 25,
        sorts: str = "default",
        force_refresh: ForceRefresh = False,
        include_raw: bool = False,
    ) -> JsonObject:
        """Drill into a priced date/duration from a cached calendar search_id and return flight options."""

        started_at = time.perf_counter()
        entry = cache.get(search_id)
        if entry is None:
            _log_tool_call("ita_matrix_calendar_followup", started_at, ok=False)
            return {
                "ok": False,
                "error": f"Unknown or expired search_id {search_id!r}. Run ita_matrix_search_calendar again.",
                "status_code": None,
                "payload": None,
            }
        if entry.kind != "calendar":
            _log_tool_call("ita_matrix_calendar_followup", started_at, ok=False)
            return {
                "ok": False,
                "error": (
                    f"Cached search {search_id!r} has kind {entry.kind!r}, not 'calendar'. "
                    "Pass a search_id returned by ita_matrix_search_calendar."
                ),
                "status_code": None,
                "payload": None,
            }
        if not entry.session:
            _log_tool_call("ita_matrix_calendar_followup", started_at, ok=False)
            return {
                "ok": False,
                "error": f"Cached search {search_id!r} does not contain a calendar session token.",
                "status_code": None,
                "payload": None,
            }

        try:
            if option_index is not None:
                if option_index < 0 or option_index >= len(entry.options):
                    raise ValueError(
                        f"option_index {option_index} is out of range (0..{max(len(entry.options) - 1, 0)})"
                    )
                request = build_calendar_followup_request_from_option(
                    base_calendar_request=entry.request,
                    calendar_session=entry.session,
                    calendar_option=entry.options[option_index],
                    summarizer_set=summarizer_set,
                    page=page,
                    page_size=page_size,
                    sorts=sorts,
                )
            else:
                if not departure_date:
                    raise ValueError("Provide either option_index or departure_date")
                request = build_calendar_followup_request(
                    base_calendar_request=entry.request,
                    calendar_session=entry.session,
                    departure_date=departure_date,
                    return_date=return_date,
                    stay_duration_nights=stay_duration_nights,
                    summarizer_set=summarizer_set,
                    page=page,
                    page_size=page_size,
                    sorts=sorts,
                )
        except ValueError as exc:
            _log_tool_call("ita_matrix_calendar_followup", started_at, ok=False)
            return {"ok": False, "error": str(exc), "status_code": None, "payload": None}

        if not force_refresh:
            cached_entry = cache.find_recent(kind="exact", request=request)
            if cached_entry is not None:
                _log_tool_call("ita_matrix_calendar_followup", started_at, ok=True, cached=True)
                result: JsonObject = {
                    "ok": True,
                    "cached": True,
                    "search_id": cached_entry.search_id,
                    "parent_search_id": search_id,
                    "metadata": cached_entry.metadata,
                    "options": cached_entry.options,
                }
                if include_raw and cached_entry.raw is not None:
                    result["raw"] = cached_entry.raw
                return result

        try:
            response = api_client.search(request)
        except ItaMatrixApiError as exc:
            _log_tool_call("ita_matrix_calendar_followup", started_at, ok=False)
            return {"ok": False, **exc.to_dict()}

        options = (
            extract_slice_solution_options(response)
            if summarizer_set == "bySlice"
            else extract_solution_options(response)
        )
        metadata = extract_result_metadata(response)
        new_entry = cache.store(
            kind="exact",
            request=request,
            session=response.get("session"),
            solution_set=response.get("solutionSet"),
            options=options,
            metadata=metadata,
            raw=response,
        )
        _log_tool_call("ita_matrix_calendar_followup", started_at, ok=True, cached=False)
        result = {
            "ok": True,
            "cached": False,
            "search_id": new_entry.search_id,
            "parent_search_id": search_id,
            "metadata": metadata,
            "options": options,
        }
        if include_raw:
            result["raw"] = response
        return result

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
    def ita_matrix_get_result_view(
        search_id: str,
        summarizer_set: str = "wholeTrip",
        solution_id: str | None = None,
        option_index: int | None = None,
        selected_slice_indices: list[int] | None = None,
        slice_index: int | None = None,
        page: int | None = None,
        page_size: int | None = None,
        sorts: str | None = None,
        filters: JsonObject | None = None,
        include_raw: bool = False,
    ) -> JsonObject:
        """Paginate, sort, filter, or switch view (wholeTrip, bySlice, timebar, bySliceComplete) for a search_id."""

        started_at = time.perf_counter()
        entry = cache.get(search_id)
        if entry is None:
            _log_tool_call("ita_matrix_get_result_view", started_at, ok=False)
            return {
                "ok": False,
                "error": f"Unknown or expired search_id {search_id!r}. Run a new search first.",
                "status_code": None,
                "payload": None,
            }
        if not entry.session or not entry.solution_set:
            _log_tool_call("ita_matrix_get_result_view", started_at, ok=False)
            return {
                "ok": False,
                "error": f"Cached search {search_id!r} lacks session/solutionSet metadata for summarize views.",
                "status_code": None,
                "payload": None,
            }

        resolved_solution: str | None = None
        if solution_id is not None or option_index is not None:
            resolved_id, err = _resolve_solution_id(entry, solution_id=solution_id, option_index=option_index)
            if err:
                _log_tool_call("ita_matrix_get_result_view", started_at, ok=False)
                return {"ok": False, "error": err, "status_code": None, "payload": None}
            resolved_solution = f"{entry.solution_set}/{resolved_id}"

        cached_page = entry.request.get("inputs", {}).get("page")
        cached_page_dict = cached_page if isinstance(cached_page, dict) else {}

        try:
            if page is not None or page_size is not None:
                cached_current = cached_page_dict.get("current")
                cached_size = cached_page_dict.get("size")
                resolved_page = page if page is not None else (cached_current if cached_current is not None else 1)
                default_page_size = cached_size if cached_size is not None else 25
                resolved_page_size = page_size if page_size is not None else default_page_size
                page_obj = build_page(current=resolved_page, size=resolved_page_size)
            else:
                page_obj = None

            if summarizer_set == "timebar":
                request = build_timebar_view_request(
                    base_search_request=entry.request,
                    solution_set=entry.solution_set,
                    session=entry.session,
                    solution=resolved_solution,
                    selected_slice_indices=selected_slice_indices,
                    slice_index=slice_index,
                    page=page_obj,
                    sorts=sorts,
                    filters=filters,
                )
            else:
                request = build_summarize_request(
                    base_search_request=entry.request,
                    solution_set=entry.solution_set,
                    session=entry.session,
                    summarizer_set=summarizer_set,
                    solution=resolved_solution,
                    selected_slice_indices=selected_slice_indices,
                    slice_index=slice_index,
                    page=page_obj,
                    sorts=sorts,
                    filters=filters,
                )
            response = api_client.summarize(request)
        except ItaMatrixApiError as exc:
            _log_tool_call("ita_matrix_get_result_view", started_at, ok=False)
            return {"ok": False, **exc.to_dict()}
        except ValueError as exc:
            _log_tool_call("ita_matrix_get_result_view", started_at, ok=False)
            return {"ok": False, "error": str(exc), "status_code": None, "payload": None}

        if summarizer_set == "bySlice" or "solutionListSlice" in response:
            options = extract_slice_solution_options(response)
        elif "solutionList" in response:
            options = extract_solution_options(response)
        else:
            options = []

        metadata = extract_result_metadata(response)
        new_entry = cache.store(
            kind="exact",
            request=request,
            session=response.get("session") or entry.session,
            solution_set=response.get("solutionSet") or entry.solution_set,
            options=options,
            metadata=metadata,
            raw=response,
            dedupe=False,
        )
        _log_tool_call("ita_matrix_get_result_view", started_at, ok=True)
        result: JsonObject = {
            "ok": True,
            "search_id": new_entry.search_id,
            "parent_search_id": search_id,
            "metadata": metadata,
            "options": options,
        }
        if include_raw or summarizer_set in {"timebar", "timebarsOneWay", "bySliceComplete"}:
            result["raw"] = response
        return result

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
    def ita_matrix_get_booking_details(
        search_id: str,
        solution_id: str | None = None,
        option_index: int | None = None,
        include_raw: bool = False,
    ) -> JsonObject:
        """Get full itinerary details (flight numbers, aircraft, RBDs, fare basis, taxes, fareRuleKeys)."""

        started_at = time.perf_counter()
        entry = cache.get(search_id)
        if entry is None:
            _log_tool_call("ita_matrix_get_booking_details", started_at, ok=False)
            return {
                "ok": False,
                "error": f"Unknown or expired search_id {search_id!r}. Run a new search first.",
                "status_code": None,
                "payload": None,
            }
        if not entry.session or not entry.solution_set:
            _log_tool_call("ita_matrix_get_booking_details", started_at, ok=False)
            return {
                "ok": False,
                "error": f"Cached search {search_id!r} cannot fetch booking details (missing session/solutionSet).",
                "status_code": None,
                "payload": None,
            }

        resolved_id, err = _resolve_solution_id(entry, solution_id=solution_id, option_index=option_index)
        if err or not resolved_id:
            _log_tool_call("ita_matrix_get_booking_details", started_at, ok=False)
            return {"ok": False, "error": err or "Missing solution_id", "status_code": None, "payload": None}

        try:
            request = build_booking_details_request(
                base_search_request=entry.request,
                solution_set=entry.solution_set,
                session=entry.session,
                solution_id=resolved_id,
            )
            response = api_client.summarize(request)
        except ItaMatrixApiError as exc:
            _log_tool_call("ita_matrix_get_booking_details", started_at, ok=False)
            return {"ok": False, **exc.to_dict()}
        except ValueError as exc:
            _log_tool_call("ita_matrix_get_booking_details", started_at, ok=False)
            return {"ok": False, "error": str(exc), "status_code": None, "payload": None}

        booking_details = response.get("bookingDetails")
        if isinstance(booking_details, dict):
            cache.store_booking_details(search_id, resolved_id, booking_details)

        _log_tool_call("ita_matrix_get_booking_details", started_at, ok=True)
        return {
            "ok": True,
            "search_id": search_id,
            "solution_id": resolved_id,
            "summary": extract_booking_details_summary(response, include_raw=include_raw),
        }

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
    def ita_matrix_get_fare_rules(
        search_id: str,
        solution_id: str | None = None,
        option_index: int | None = None,
        fare_keys: str | None = None,
        include_raw: bool = False,
    ) -> JsonObject:
        """Fetch readable ATPCO fare rules for one fare_keys (e.g. '0/0') or all fares in a cached solution."""

        started_at = time.perf_counter()
        entry = cache.get(search_id)
        if entry is None:
            _log_tool_call("ita_matrix_get_fare_rules", started_at, ok=False)
            return {
                "ok": False,
                "error": f"Unknown or expired search_id {search_id!r}. Run a new search first.",
                "status_code": None,
                "payload": None,
            }
        if not entry.session or not entry.solution_set:
            _log_tool_call("ita_matrix_get_fare_rules", started_at, ok=False)
            return {
                "ok": False,
                "error": f"Cached search {search_id!r} cannot fetch fare rules (missing session/solutionSet).",
                "status_code": None,
                "payload": None,
            }

        resolved_id, err = _resolve_solution_id(entry, solution_id=solution_id, option_index=option_index)
        if err or not resolved_id:
            _log_tool_call("ita_matrix_get_fare_rules", started_at, ok=False)
            return {"ok": False, "error": err or "Missing solution_id", "status_code": None, "payload": None}

        try:
            if fare_keys is not None:
                request = build_fare_rules_request(
                    base_search_request=entry.request,
                    solution_set=entry.solution_set,
                    session=entry.session,
                    solution_id=resolved_id,
                    fare_keys=fare_keys,
                )
                response = api_client.summarize(request)
                _log_tool_call("ita_matrix_get_fare_rules", started_at, ok=True)
                return {
                    "ok": True,
                    "search_id": search_id,
                    "solution_id": resolved_id,
                    "fare_keys": fare_keys,
                    "fareRules": extract_fare_rules_text(response, include_raw=include_raw),
                }

            booking_details = entry.booking_details.get(resolved_id)
            if booking_details is None:
                details_request = build_booking_details_request(
                    base_search_request=entry.request,
                    solution_set=entry.solution_set,
                    session=entry.session,
                    solution_id=resolved_id,
                )
                details_response = api_client.summarize(details_request)
                booking_details = details_response.get("bookingDetails")
                if not isinstance(booking_details, dict):
                    _log_tool_call("ita_matrix_get_fare_rules", started_at, ok=False)
                    return {
                        "ok": False,
                        "error": "bookingDetails payload missing from summarize response",
                        "status_code": None,
                        "payload": details_response,
                    }
                cache.store_booking_details(search_id, resolved_id, booking_details)

            fare_rule_keys = extract_fare_rule_keys(booking_details)
            rule_requests = build_all_fare_rules_requests(
                base_search_request=entry.request,
                solution_set=entry.solution_set,
                session=entry.session,
                solution_id=resolved_id,
                booking_details=booking_details,
            )
            fare_rules = []
            for key_info, req in zip(fare_rule_keys, rule_requests, strict=True):
                rule_response = api_client.summarize(req)
                fare_rules.append(
                    {
                        "key": key_info,
                        "fareRules": extract_fare_rules_text(rule_response, include_raw=include_raw),
                    }
                )
            _log_tool_call("ita_matrix_get_fare_rules", started_at, ok=True)
            return {
                "ok": True,
                "search_id": search_id,
                "solution_id": resolved_id,
                "fareRuleKeys": fare_rule_keys,
                "fareRules": fare_rules,
            }
        except ItaMatrixApiError as exc:
            _log_tool_call("ita_matrix_get_fare_rules", started_at, ok=False)
            return {"ok": False, **exc.to_dict()}
        except ValueError as exc:
            _log_tool_call("ita_matrix_get_fare_rules", started_at, ok=False)
            return {"ok": False, "error": str(exc), "status_code": None, "payload": None}

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
    def ita_matrix_lookup_location(
        query: str,
        exact: bool = False,
        location_type: str | None = None,
        page_size: int = 10,
        page_token: str | None = None,
        force_refresh: ForceRefresh = False,
    ) -> JsonObject:
        """Resolve an exact airport/city code (exact=True) or autocomplete locations by name (exact=False)."""

        if exact:
            resolved_type = location_type or "airportOrMultiAirportCity"
            normalized_code = query.strip().upper()
            cache_key = canonical_cache_key("loc_exact", {"type": resolved_type, "code": normalized_code})
            return _api_result(
                "ita_matrix_lookup_location",
                api_client.get_location_code,
                resolved_type,
                normalized_code,
                static_cache=lookup_cache,
                cache_key=cache_key,
                force_refresh=force_refresh,
            )
        resolved_type = location_type or "CITIES_AND_AIRPORTS"
        normalized_query = query.strip()
        cache_key = canonical_cache_key(
            "loc_auto",
            {
                "type": resolved_type,
                "query": normalized_query.lower(),
                "page_size": page_size,
                "page_token": page_token,
            },
        )
        return _api_result(
            "ita_matrix_lookup_location",
            api_client.autocomplete_locations,
            resolved_type,
            normalized_query,
            page_size=page_size,
            page_token=page_token,
            static_cache=lookup_cache,
            cache_key=cache_key,
            force_refresh=force_refresh,
        )

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
    def ita_matrix_find_airports_near_coords(
        latitude: float,
        longitude: float,
        radius: float = 50,
        units: str = "MI",
        force_refresh: ForceRefresh = False,
    ) -> JsonObject:
        """Find airports within a radius (MI or KM) of latitude/longitude coordinates."""

        normalized_units = units.strip().upper()
        cache_key = canonical_cache_key(
            "geo",
            {
                "lat": round(latitude, 4),
                "lon": round(longitude, 4),
                "radius": radius,
                "units": normalized_units,
            },
        )
        return _api_result(
            "ita_matrix_find_airports_near_coords",
            api_client.find_airports_near_coords,
            latitude,
            longitude,
            radius=radius,
            units=normalized_units,
            static_cache=lookup_cache,
            cache_key=cache_key,
            force_refresh=force_refresh,
        )

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
    def ita_matrix_list_currencies(
        page_size: int | None = None,
        page_token: str | None = None,
        force_refresh: ForceRefresh = False,
    ) -> JsonObject:
        """List currencies supported by ITA Matrix."""

        cache_key = canonical_cache_key("currencies", {"page_size": page_size, "page_token": page_token})
        return _api_result(
            "ita_matrix_list_currencies",
            api_client.list_currencies,
            page_size=page_size,
            page_token=page_token,
            static_cache=lookup_cache,
            cache_key=cache_key,
            force_refresh=force_refresh,
        )

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True})
    def ita_matrix_raw_request(
        method: str,
        path: str,
        query_params: JsonObject | None = None,
        body: Any = None,
    ) -> JsonObject:
        """Call a relative ITA Matrix API path directly (e.g. '/v1/search' or '/v1/summarize')."""

        stripped = path.strip()
        if "://" in stripped or stripped.startswith("//"):
            return {
                "ok": False,
                "error": "path must be a relative ITA Matrix API path (e.g. '/v1/search'), not a full URL.",
                "status_code": None,
                "payload": None,
            }
        return _api_result(
            "ita_matrix_raw_request",
            api_client.request,
            method,
            stripped,
            query_params=query_params,
            body=body,
        )

    return server


mcp = create_server()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the ITA Matrix FastMCP server.")
    parser.add_argument(
        "--transport",
        default=os.environ.get("MCP_TRANSPORT", "stdio"),
        choices=["stdio", "http", "streamable-http", "sse"],
        help="MCP transport mode (env: MCP_TRANSPORT, default: stdio).",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("MCP_HOST", "127.0.0.1"),
        help="HTTP bind host (env: MCP_HOST, default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=_env_int("MCP_PORT", 8000),
        help="HTTP bind port (env: MCP_PORT, default: 8000).",
    )
    parser.add_argument(
        "--path",
        default=os.environ.get("MCP_PATH", "/mcp"),
        help="HTTP mount path (env: MCP_PATH, default: /mcp).",
    )
    parser.add_argument(
        "--stateless-http",
        action=argparse.BooleanOptionalAction,
        default=_env_bool("MCP_STATELESS_HTTP", True),
        help="Run Streamable HTTP in stateless mode for proxy resilience (env: MCP_STATELESS_HTTP, default: true).",
    )
    parser.add_argument(
        "--log-level",
        default=os.environ.get("MCP_LOG_LEVEL", "INFO"),
        help="Logging level (env: MCP_LOG_LEVEL, default: INFO).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Run the ITA Matrix MCP server over stdio, Streamable HTTP, or SSE."""

    args = _parse_args(argv)
    log_level = str(args.log_level).upper()
    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    transport = args.transport
    if transport == "stdio":
        mcp.run(transport="stdio")
        return

    auth_tokens = _parse_auth_tokens()
    if not auth_tokens:
        logger.warning(
            "Starting HTTP MCP server WITHOUT bearer token authentication. "
            "Keep this service LAN-only behind Nginx Proxy Manager Access Lists, "
            "or set MCP_AUTH_TOKENS and MCP_REQUIRE_AUTH=true before exposing to WAN."
        )

    uvicorn_config: dict[str, Any] = {
        "log_level": log_level.lower(),
        "timeout_keep_alive": _env_int("MCP_TIMEOUT_KEEP_ALIVE", 65),
    }
    if _env_bool("MCP_TRUST_PROXY_HEADERS", True):
        uvicorn_config["proxy_headers"] = True
        uvicorn_config["forwarded_allow_ips"] = os.environ.get("MCP_FORWARDED_ALLOW_IPS", "*")

    run_kwargs: dict[str, Any] = {
        "transport": transport,
        "host": args.host,
        "port": args.port,
        "path": args.path,
        "uvicorn_config": uvicorn_config,
    }
    if transport in {"http", "streamable-http"}:
        run_kwargs["stateless_http"] = args.stateless_http

    configured_routes = [redact_proxy_url(route) for route in ItaMatrixClient().routes]
    logger.info(
        "Starting ITA Matrix MCP server (%s) on %s:%s%s (transport=%s, auth=%s, stateless_http=%s, routes=%s)",
        get_version(),
        args.host,
        args.port,
        args.path,
        transport,
        "enabled" if auth_tokens else "disabled",
        args.stateless_http if transport in {"http", "streamable-http"} else "n/a",
        configured_routes,
    )
    mcp.run(**run_kwargs)


if __name__ == "__main__":
    main()
