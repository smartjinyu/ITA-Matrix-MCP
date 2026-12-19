# ITA Matrix API Research

Last updated: 2026-07-01.

This document is the continuity log for the ITA Matrix MCP implementation. Keep it current as browser/API research proceeds so work can survive context compaction.

## Research Method

- Opened `https://matrix.itasoftware.com/` in the in-app browser; it redirects to `https://matrix.itasoftware.com/search`.
- Used the browser DOM, page asset inventory, and CDP Network events to identify the real JS bundle and backend calls.
- Main app bundle loaded by the page:
  - `https://www.gstatic.com/alkali/0c5c722c49b1ad39afaa6ba4810c6daeb268c7f7.js`
  - CDP `Network.getResponseBody` confirmed bundle length around 1.99 MB.
- Inline init data:
  - `applicationId`: `matrix`
  - `authData.appsNamespace`: `alkali_v2`
  - `authData.entitiesNamespace`: `alkali_v2`
  - `environmentName`: `PRODUCTION`

## Environment And Keys

From the JS bundle:

- Production Matrix API host: `https://alkalimatrix-pa.googleapis.com`
- Browser batch host observed in Network: `https://content-alkalimatrix-pa.googleapis.com`
- Other environment hosts:
  - QA: `https://qa-alkalimatrix-pa.sandbox.googleapis.com`
  - UAT: `https://uat-alkalimatrix-pa.sandbox.googleapis.com`
  - Nightly: `https://nightly-alkalimatrix-pa.sandbox.googleapis.com`
- Production public API key used by the web app:
  - `AIzaSyBH1mte6BdKzvf0c2mYprkyvfHCRWmfX7g`
- Common headers inside each batched subrequest:
  - `x-alkali-application-key: applications/matrix`
  - `x-alkali-auth-apps-namespace: alkali_v2`
  - `x-alkali-auth-entities-namespace: alkali_v2`
  - `X-JavaScript-User-Agent: google-api-javascript-client/1.1.0`
  - `X-Requested-With: XMLHttpRequest`
  - `X-Goog-Encode-Response-If-Executable: base64`

## Transport Shape

The web app sends Google API batch requests:

```text
POST https://content-alkalimatrix-pa.googleapis.com/batch?$ct=multipart/mixed; boundary=batch...
Content-Type: text/plain; charset=UTF-8
Referer: https://matrix.itasoftware.com/

--batch...
Content-Type: application/http
Content-Transfer-Encoding: binary
Content-ID: <batch...+gapiRequest@googleapis.com>

GET /v1/locationTypes/airportOrMultiAirportCity/locationCodes/LAX?key=...
x-alkali-application-key: applications/matrix
x-alkali-auth-apps-namespace: alkali_v2
x-alkali-auth-entities-namespace: alkali_v2
...

--batch...--
```

Direct REST calls work:

```text
GET https://alkalimatrix-pa.googleapis.com/v1/currencies?key=...
GET https://content-alkalimatrix-pa.googleapis.com/v1/currencies?key=...
```

Both returned `200 application/json`. The MCP should use direct REST by default and keep batch transport as a fallback/research note.

## API Client Methods Found In JS

The generated API client in the bundle exposes exactly these Matrix backend calls so far:

| RPC name | Method | Path | Body |
| --- | --- | --- | --- |
| `alkalimatrix_pa.currencies.list` | `GET` | `/v1/currencies` | none |
| `alkalimatrix_pa.locationTypes.locationCodes.get` | `GET` | `/v1/locationTypes/{location_type}/locationCodes/{code}` | none |
| `alkalimatrix_pa.locationTypes.partialNames.locations.list` | `GET` | `/v1/locationTypes/{location_type}/partialNames/{partial_name}/locations` | none |
| `alkalimatrix_pa.search` | `POST` | `/v1/search` | search request JSON |
| `alkalimatrix_pa.summarize` | `POST` | `/v1/summarize` | summarize request JSON |
| `alkalimatrix_pa.geosearch.findairportsnearcoords` | `POST` | `/v1/geosearch/findairportsnearcoords` | latitude/longitude/radius/units JSON |

Common query params include:

- `key`
- `pageSize`
- `pageToken`
- `fields`
- `prettyPrint`
- Google API standard params such as `alt`, `quotaUser`, `uploadType`, etc.

## Location APIs

Airport/city code lookup observed from airport field entry:

```text
GET /v1/locationTypes/airportOrMultiAirportCity/locationCodes/LAX?key=...
GET /v1/locationTypes/airportOrMultiAirportCity/locationCodes/JFK?key=...
```

Autocomplete source code:

```text
GET /v1/locationTypes/CITIES_AND_AIRPORTS/partialNames/{text}/locations?pageSize=10&key=...
GET /v1/locationTypes/SALES_CITIES/partialNames/{text}/locations?pageSize=10&key=...
```

Saved location restore source code:

```text
GET /v1/locationTypes/airportOrMultiAirportCity/locationCodes/{code}?key=...
```

Geo search request body from source:

```json
{
  "latitude": 37.6213,
  "longitude": -122.379,
  "radius": 50,
  "units": "MI"
}
```

Response is mapped to `response.locations`.

## Search Surface To Cover

The MCP must cover the full UI surface, not just basic exact-date search:

- Trip types: round trip, one way, multi city.
- Fuzzy calendar/search mode from the `Search exact date` selector.
- Multiple origins/destinations per slice.
- Advanced controls:
  - Extension code/routing code fields.
  - Outbound and return date option selectors.
  - Preferred time windows.
- Passenger counts:
  - adults, seniors, youths, children, infants in seat, infants in lap.
- Cabin/stops:
  - cabin selector.
  - stops selector.
  - extra stops selector.
  - allow airport changes.
  - show only available seats.
- Currency and sales city.

Current MCP coverage:

- High-level helpers and tools for exact-date one-way, round-trip, and multi-city search.
- High-level helpers and tools for fuzzy calendar one-way and round-trip search, including stay-duration ranges.
- Calendar follow-up helper for the search Matrix performs after selecting a calendar date/duration cell.
- Pass-through slice fields for routing/extension code, date modifiers, arrival-date searches, time ranges, route language, and slice-level filters.
- Generic `filters`, `extra_inputs`, and `extra_request_fields` pass-throughs so newly decoded or advanced UI fields can be sent without waiting for a wrapper change.
- Result-view summarize helper for Matrix's complete-trip, individual-flights/by-slice, timebar, and selected-slice follow-up flows.
- Raw `/v1/search`, `/v1/summarize`, and direct API request tools for full coverage while the bundle schema is still being decoded.
- Booking details and raw complete fare rules for every fare in a selected solution.

## Search Request Shape

The backend accepts `/v1/search` without `bgProgramResponse`; the browser normally adds it from a Google WAA challenge, but direct tests returned `200` without it. Do not send `inputs.internalUser`; upstream Google API removed that field and rejects it with `400 INVALID_ARGUMENT` (`Unknown name "internalUser" at 'inputs'`).

Exact round-trip minimal body verified:

```json
{
  "name": "specificDatesSlice",
  "summarizerSet": "wholeTrip",
  "summarizers": [
    "carrierStopMatrix",
    "currencyNotice",
    "solutionList",
    "itineraryPriceSlider",
    "itineraryCarrierList",
    "itineraryDepartureTimeRanges",
    "itineraryArrivalTimeRanges",
    "durationSliderItinerary",
    "itineraryOrigins",
    "itineraryDestinations",
    "itineraryStopCountList",
    "warningsItinerary"
  ],
  "inputs": {
    "page": {"current": 1, "size": 25},
    "pax": {"adults": 1, "children": 0, "infantsInLap": 0, "infantsInSeat": 0, "seniors": 0, "youth": 0},
    "slices": [
      {"origins": ["LAX"], "destinations": ["JFK"], "date": "2026-09-10", "dateModifier": {"minus": 0, "plus": 0}, "isArrivalDate": false},
      {"origins": ["JFK"], "destinations": ["LAX"], "date": "2026-09-17", "dateModifier": {"minus": 0, "plus": 0}, "isArrivalDate": false}
    ],
    "firstDayOfWeek": "SUNDAY",
    "sliceIndex": 0,
    "sorts": "default",
    "cabin": "COACH",
    "maxLegsRelativeToMin": 1,
    "changeOfAirport": true,
    "checkAvailability": true
  }
}
```

Exact one-way uses the same `specificDatesSlice` request name, `wholeTrip`
summarizer set, and one slice. Live direct REST verification returned normal
`solutionList`, `session`, and `solutionSet` values:

```json
{
  "name": "specificDatesSlice",
  "summarizerSet": "wholeTrip",
  "inputs": {
    "page": {"current": 1, "size": 25},
    "pax": {"adults": 1, "children": 0, "infantsInLap": 0, "infantsInSeat": 0, "seniors": 0, "youth": 0},
    "slices": [
      {"origins": ["LAX"], "destinations": ["JFK"], "date": "2026-09-10", "dateModifier": {"minus": 0, "plus": 0}, "isArrivalDate": false}
    ],
    "firstDayOfWeek": "SUNDAY",
    "sliceIndex": 0,
    "sorts": "default",
    "cabin": "COACH",
    "maxLegsRelativeToMin": 1,
    "changeOfAirport": true,
    "checkAvailability": true
  }
}
```

Exact multi-city also uses `specificDatesSlice`; each requested city pair is a
slice. Live direct REST verification returned normal solutions for:

```json
{
  "inputs": {
    "slices": [
      {"origins": ["LAX"], "destinations": ["JFK"], "date": "2026-09-10", "dateModifier": {"minus": 0, "plus": 0}, "isArrivalDate": false},
      {"origins": ["JFK"], "destinations": ["SFO"], "date": "2026-09-17", "dateModifier": {"minus": 0, "plus": 0}, "isArrivalDate": false}
    ]
  }
}
```

Fuzzy/calendar round-trip minimal body verified:

```json
{
  "name": "calendar",
  "summarizerSet": "calendarRoundTrip",
  "summarizers": ["calendar", "overnightFlightsCalendar", "itineraryStopCountList", "itineraryCarrierList", "currencyNotice"],
  "inputs": {
    "page": {"size": 25},
    "pax": {"adults": 1, "children": 0, "infantsInLap": 0, "infantsInSeat": 0, "seniors": 0, "youth": 0},
    "slices": [
      {"origins": ["LAX"], "destinations": ["JFK"]},
      {"origins": ["JFK"], "destinations": ["LAX"]}
    ],
    "firstDayOfWeek": "SUNDAY",
    "sliceIndex": 0,
    "sorts": "default",
    "startDate": "2026-09-01",
    "endDate": "2026-09-30",
    "layover": {"min": 5, "max": 10},
    "cabin": "COACH",
    "maxLegsRelativeToMin": 1,
    "changeOfAirport": true,
    "checkAvailability": true
  }
}
```

Calendar follow-up verified from JS:

- Calendar cell selection is handled by the `PZ` function in the bundle.
- It converts the selected calendar date into exact-date slices.
- For round trips, the chosen trip duration is converted into a return date and
  a single-value `layover`.
- `name` becomes `calendarFollowup`.
- The follow-up search carries the calendar search `session`.
- It uses normal result summarizers, usually `wholeTrip`.

Request shape:

```json
{
  "name": "calendarFollowup",
  "session": "<session from calendar search>",
  "summarizerSet": "wholeTrip",
  "summarizers": ["carrierStopMatrix", "currencyNotice", "solutionList", "itineraryPriceSlider", "itineraryCarrierList", "itineraryDepartureTimeRanges", "itineraryArrivalTimeRanges", "durationSliderItinerary", "itineraryOrigins", "itineraryDestinations", "itineraryStopCountList", "warningsItinerary"],
  "inputs": {
    "page": {"current": 1, "size": 25},
    "slices": [
      {"origins": ["LAX"], "destinations": ["JFK"], "date": "2026-09-10", "dateModifier": {"minus": 0, "plus": 0}, "isArrivalDate": false},
      {"origins": ["JFK"], "destinations": ["LAX"], "date": "2026-09-17", "dateModifier": {"minus": 0, "plus": 0}, "isArrivalDate": false}
    ],
    "layover": {"min": 7, "max": 7}
  }
}
```

Calendar response option extraction:

- Round-trip calendar results return `calendar.months`.
- One-way calendar results return `calendarOneWay.months`.
- Month objects include `year`, `month`, and `weeks[].days[]`.
- Clickable days have `minPrice` and non-zero `solutionCount`.
- Round-trip clickable days normally include `tripDuration.options[]`; each option has `tripLength`, `minPrice`, `solutionCount`, and a sample `solution.slices` pair.
- The return date should be read from `tripDuration.options[n].solution.slices[1].departure` when available, because overnight flights can make naive `departureDate + tripLength` ambiguous.
- One-way clickable days have no return date and no stay duration.

MCP extracts these into stable option objects:

```json
{
  "index": 0,
  "tripType": "round-trip",
  "departureDate": "2026-09-24",
  "returnDate": "2026-10-05",
  "stayDurationNights": 10,
  "minPrice": "USD532.00",
  "solutionCount": 1,
  "overnight": true
}
```

Calendar option tools:

- `ita_matrix_extract_calendar_options` lists clickable day/duration options from a calendar response.
- `ita_matrix_build_calendar_followup_request_from_option` builds the post-click request from one extracted option.
- `ita_matrix_search_calendar_followup_from_option` executes that post-click request.

Search result summarizer sets from JS:

- `wholeTrip`: `carrierStopMatrix`, `currencyNotice`, `solutionList`, `itineraryPriceSlider`, `itineraryCarrierList`, `itineraryDepartureTimeRanges`, `itineraryArrivalTimeRanges`, `durationSliderItinerary`, `itineraryOrigins`, `itineraryDestinations`, `itineraryStopCountList`, `warningsItinerary`
- `bySlice`: `sliceSelections`, `carrierStopMatrixSlice`, `solutionListSlice`, `priceSliderSlice`, `carrierListSlice`, `departureTimeRangesSlice`, `arrivalTimeRangesSlice`, `durationSliderSlice`, `originsSlice`, `destinationsSlice`, `stopCountListSlice`, `warningsSlice`, `currencyNotice`
- `bySliceComplete`: `sliceSelectionsComplete`
- `timebar`: `timeline`, `timelineCarriers`, `sliceSelections`, `carrierStopMatrixSlice`, `priceSliderSlice`, `carrierListSlice`, `departureTimeRangesSlice`, `arrivalTimeRangesSlice`, `durationSliderSlice`, `originsSlice`, `destinationsSlice`, `originCodesSlice`, `destinationCodesSlice`, `stopCountListSlice`, `warningsSlice`, `currencyNotice`
- `timebarsOneWay`: `timeline`, `timelineCarriers`, `carrierStopMatrix`, `priceSliderSlice`, `carrierListSlice`, `departureTimeRangesSlice`, `arrivalTimeRangesSlice`, `durationSliderSlice`, `originsSlice`, `destinationsSlice`, `originCodesSlice`, `destinationCodesSlice`, `stopCountListSlice`, `warningsSlice`, `currencyNotice`
- `calendarOneWay`: `calendarOneWay`, `overnightFlightsCalendar`, `itineraryStopCountList`, `itineraryCarrierList`, `currencyNotice`
- `calendarRoundTrip`: `calendar`, `overnightFlightsCalendar`, `itineraryStopCountList`, `itineraryCarrierList`, `currencyNotice`
- `viewDetails`: `bookingDetails`
- `viewRules`: `fareRules`

## Filters And Advanced Search Fields

The minified JS request builder `GY` constructs the backend filter object from
the result-page filter state. Important discovered backend keys:

Top-level `inputs.filter`:

```json
{
  "carriers": {"values": ["B6"]},
  "maxStopCount": {"values": [0]},
  "overnight": {"values": ["OVERNIGHT"]},
  "price": {"min": "USD100", "max": "USD500"}
}
```

Per-slice `inputs.slices[n].filter`:

```json
{
  "carriers": {"values": ["B6"]},
  "stopCount": {"values": [0]},
  "arrivalTime": {"ranges": [{"min": "0:00", "max": "12:00"}]},
  "departureTime": {"ranges": [{"min": "8:00", "max": "18:00"}]},
  "origin": {"codes": ["LAX"]},
  "destination": {"codes": ["JFK"]},
  "warnings": {"values": ["OVERNIGHT"]},
  "duration": {"min": 300, "max": 600}
}
```

Time ranges that cross midnight are split by the frontend into two ranges, for
example `23:00` to `02:00` becomes `0:00-02:00` plus `23:00-23:59`.

Advanced search form fields decoded from the bundle:

- Exact-date slices support `dateModifier: {"minus": n, "plus": n}`.
- `isArrivalDate: true` means the date is interpreted as an arrival date.
- Preferred times map to `timeRanges` containing `{min, max}` objects.
- Extension code maps to `commandLine`.
- Routing code maps to `routeLanguage`.
- `maxStopCount` comes from the stops selector.
- `maxLegsRelativeToMin` comes from the extra-stops selector.
- `changeOfAirport`, `checkAvailability`, `currency`, `salesCity`, `cabin`, and `pax` are copied from search options into `inputs`.

The 2026-07-02 bundle maps the two search-options checkboxes to:

- `Allow airport changes` -> `changeOfAirport`
- `Only show flights and prices with available seats` -> `checkAvailability`

The same bundle maps cabin values as:

| Backend value | Search UI label | Itinerary label |
| --- | --- | --- |
| `COACH` | Cheapest available | Economy |
| `PREMIUM-COACH` | Premium Economy | Premium Economy |
| `BUSINESS` | Business class or higher | Business |
| `FIRST` | First class | First |

Stop selectors use `-1` in form state for `No limit`; the backend request omits
the corresponding field. Non-negative values are sent as integers. The observed
extra-stop labels include `No limit`, `No extra stops`, `Up to 1 extra stop`,
and `Up to 2 extra stops`.

Preferred-time preset mapping from the bundle's `AT` / `xja` functions:

| Index | Label | Range |
| --- | --- | --- |
| 0 | Early Morning (before 8:00) | `00:00`-`8:00` |
| 1 | Morning (8:00-11:00) | `8:00`-`11:00` |
| 2 | Midday (11:00-14:00) | `11:00`-`14:00` |
| 3 | Afternoon (14:00-17:00) | `14:00`-`17:00` |
| 4 | Evening (17:00-21:00) | `17:00`-`21:00` |
| 5 | Night (after 21:00) | `21:00`-`23:59` |

The frontend stores date flexibility as a two-digit selector value and sends:

```json
{
  "dateModifier": {
    "minus": 1,
    "plus": 2
  }
}
```

MCP helper coverage for these fields:

- `ita_matrix_build_time_ranges` builds preferred-time `timeRanges`.
- `ita_matrix_build_date_modifier` builds exact-date flexibility.
- `ita_matrix_build_page` builds `inputs.page`; exact/result views use `{"current": n, "size": n}`, while initial calendar searches use `{"size": n}`.
- `ita_matrix_build_pax` builds `inputs.pax` with the web passenger fields `adults`, `children`, `infantsInLap`, `infantsInSeat`, `seniors`, and `youth`.
- `ita_matrix_build_sort` builds `inputs.sorts` from the web table's active sort key and direction.
- `ita_matrix_build_search_options` builds the advanced search option fields: cabin, max stops, extra stops, airport-change toggle, availability toggle, currency, and sales city.
- `ita_matrix_build_exact_slice` builds a slice with date flexibility, arrival-date mode, preferred times, extension code, routing code, and slice-level filters.
- `ita_matrix_build_top_level_filter` builds carrier, max-stop-count, overnight, and price filters.
- `ita_matrix_build_slice_filter` builds carrier, stop-count, departure/arrival time, origin/destination, advisory, and duration filters.

Live direct REST verification on 2026-07-01 accepted a request combining
`dateModifier`, preferred-time `timeRanges`, top-level carrier/price filter, and
per-slice departure-time filter, returning normal `solutionList` results.

Live direct REST verification on 2026-07-02 accepted `cabin:
"PREMIUM-COACH"` on a one-way exact-date request and returned `session`,
`solutionSet`, and a normal `solutionList`.

## Pagination And Sorting

The current bundle still constructs `inputs.sorts` in the shared request builder
as:

```js
sorts: (sort.direction === "asc" ? "" : "-") + sort.active
```

Observed `mat-sort-header` keys from the current result table:

| UI column | `inputs.sorts` active key |
| --- | --- |
| Price | `default` |
| Airline | `carrier` |
| Depart | `departure` |
| Arrive | `arrival` |
| Duration | `duration` |
| From/To | `airports` |
| Stops | `stops` |
| Advisory | `warnings` |

Descending order prefixes the same key with `-`, for example
`-departure`. The column name `price` appears in the template as
`matColumnDef`, but its sort key is `default`.

## Summarize Request Shape

`/v1/summarize` does not accept the search-only `name` field. It accepts the same `summarizers`, `summarizerSet`, and `inputs` shape as the search builder, plus:

```json
{
  "solutionSet": "05Zzo1f6eheDOCX2RYJxr6J",
  "session": "5qZ0kgi43nNvDTL0JE0Cg0xlX"
}
```

Booking details verified:

```json
{
  "summarizerSet": "viewDetails",
  "summarizers": ["bookingDetails"],
  "solutionSet": "<solutionSet from search>",
  "session": "<session from search>",
  "inputs": {
    "solution": "<solutionSet>/<solutionId from solutionList.solutions[n].id>"
  }
}
```

This returned `bookingDetails` with full itinerary segments, legs, booking codes, aircraft, amenities, prices, taxes, and ticket/pricing data.

Live structure check on 2026-07-02 for a `PREMIUM-COACH` one-way itinerary:

- `bookingDetails` top-level keys: `displayTotal`, `ext`, `id`, `itinerary`, `passengerCount`, `pricings`, `tickets`.
- `bookingDetails.itinerary` contains `distance` and `slices`.
- `itinerary.slices[]` contains `arrival`, `departure`, `destination`, `ext`, `origin`, `segments`, and `stopCount`.
- `segments[]` contains `arrival`, `bookingInfos`, `carrier`, `departure`, `destination`, `duration`, `flight`, `legs`, and `origin`.
- `legs[]` contains `aircraft`, `arrival`, `departure`, `destination`, `duration`, `origin`, and `services`.
- `tickets[0].pricings[]` contains `displayPrice`, `ext`, `fareCalculations`, `fares`, and `notes`.

Result-view follow-ups verified:

- Switching to individual flights uses `/v1/summarize` with `summarizerSet: "bySlice"`.
- Switching to time bars uses `/v1/summarize` with `summarizerSet: "timebar"` for round trips and `timebarsOneWay` for one-way.
- These follow-ups reuse the original exact search request, remove `name`, and add the original `solutionSet` and `session`.
- By-slice responses include `sliceSelections` and `solutionListSlice`.
- Timebar responses include `timeline`, `timelineCarriers`, and `sliceSelections`.
- One-way timebar requests use `summarizerSet: "timebarsOneWay"` and live direct REST verification returned `timeline`, `timelineCarriers`, and slice-level filter summaries.
- `bySliceComplete` is not a generic view. It requires `inputs.solution` and returns `sliceSelectionsComplete` for a complete solution.

By-slice view request:

```json
{
  "summarizerSet": "bySlice",
  "summarizers": ["sliceSelections", "carrierStopMatrixSlice", "solutionListSlice", "priceSliderSlice", "carrierListSlice", "departureTimeRangesSlice", "arrivalTimeRangesSlice", "durationSliderSlice", "originsSlice", "destinationsSlice", "stopCountListSlice", "warningsSlice", "currencyNotice"],
  "solutionSet": "<solutionSet from search>",
  "session": "<session from search>",
  "inputs": {
    "sliceIndex": 0,
    "page": {"current": 1, "size": 25},
    "slices": [
      {"origins": ["LAX"], "destinations": ["JFK"], "date": "2026-09-10", "selected": false},
      {"origins": ["JFK"], "destinations": ["LAX"], "date": "2026-09-17", "selected": false}
    ]
  }
}
```

Selected-slice follow-up request after choosing a first-slice flight:

```json
{
  "summarizerSet": "bySlice",
  "solutionSet": "<solutionSet from search>",
  "session": "<session from search>",
  "inputs": {
    "solution": "<solutionSet>/<first slice solution id>",
    "sliceIndex": 1,
    "slices": [
      {"origins": ["LAX"], "destinations": ["JFK"], "date": "2026-09-10", "selected": true},
      {"origins": ["JFK"], "destinations": ["LAX"], "date": "2026-09-17", "selected": false}
    ]
  }
}
```

Important: the frontend does not send a top-level `inputs.selected` for this
flow (and the upstream API rejects `inputs.selected` with `400 INVALID_ARGUMENT`). It sends a boolean `selected` on each slice and sends the chosen flight id
as `inputs.solution`.

Slice-selection complete request:

```json
{
  "summarizerSet": "bySliceComplete",
  "summarizers": ["sliceSelectionsComplete"],
  "solutionSet": "<solutionSet from search>",
  "session": "<session from search>",
  "inputs": {
    "solution": "<solutionSet>/<complete solution id>"
  }
}
```

Live verification notes:

- `bySliceComplete` without `inputs.solution` returned `Input error ... "x.solution" is required`.
- Adding `inputs.solution` returned `sliceSelectionsComplete.slices`.
- One-way calendar search returns `calendarOneWay.months`; selecting a priced day and sending a `calendarFollowup` request with one exact slice returned normal `solutionList` results.

MCP result-view helpers:

- `ita_matrix_get_by_slice_view` fetches the individual-flights/by-slice view and selected-slice follow-ups.
- `ita_matrix_get_timebar_view` chooses `timebar` or `timebarsOneWay`, with override support.
- `ita_matrix_get_slice_selection_complete` fetches `sliceSelectionsComplete` for a complete solution.

Fare rules verified:

- Source shows the web UI opens fare rules with `summarizerSet: "viewRules"` and `summarizers: ["fareRules"]`.
- The request must include both:
  - `inputs.solution`: `<solutionSet>/<solutionId>`
  - `inputs.fareKeys`: `<pricingIndex>/<fareIndex>` (must be a string, not a JSON array; arrays return `400 INVALID_ARGUMENT`)
- `pricingIndex` is the zero-based index into `bookingDetails.tickets[0].pricings`.
- `fareIndex` is the zero-based index into that pricing's `fares` list.
- Live direct REST verification returned complete raw rule text blocks for `fareKeys: "0/0"` and `fareKeys: "0/1"` when the solution had two fares.
- Live direct REST verification on 2026-07-02 showed that `fareRules.ruleSets[].rules[].blocks[]` can be raw strings, not only `{title, text}` objects.

Verified request:

```json
{
  "summarizerSet": "viewRules",
  "summarizers": ["fareRules"],
  "solutionSet": "<solutionSet from search>",
  "session": "<session from search>",
  "inputs": {
    "solution": "<solutionSet>/<solutionId>",
    "fareKeys": "0/0"
  }
}
```

Response shape observed:

```json
{
  "fareRules": {
    "ruleSets": [
      {
        "fare": {"carrier": "B6", "code": "..."},
        "rules": [
          {
            "blocks": [
              {
                "title": "Rule text section title",
                "text": "Raw fare rule text..."
              }
            ]
          }
        ]
      }
    ]
  },
  "id": "...",
  "session": "...",
  "solutionCount": 1,
  "solutionSet": "..."
}
```

MCP implementation notes:

- `ita_matrix_get_fare_rules` fetches one pricing/fare pair by index or by explicit `fareKeys`.
- `ita_matrix_extract_fare_rule_keys` enumerates the available `<pricingIndex>/<fareIndex>` pairs from `bookingDetails`.
- `ita_matrix_get_all_fare_rules_for_solution` fetches booking details if needed, enumerates every fare, and returns every raw `fareRules` response with the exact request used.
- `ita_matrix_get_result_view` fetches by-slice, timebar, and selected-slice result views using the verified summarize flow above.
- `ita_matrix_extract_calendar_options` lists clickable fuzzy-calendar cells and date/duration combinations.
- `ita_matrix_extract_solution_options` lists selectable whole-trip options from `solutionList`, including the follow-up `solutionSet/id` reference.
- `ita_matrix_extract_slice_solution_options` lists selectable flights from `solutionListSlice`, including `sliceIndex`, `rowIndex`, and the follow-up solution reference.
- `ita_matrix_extract_result_metadata` extracts `session`, `solutionSet`, counts, returned row counts, calendar month/priced-day counts, timeline rows, and any page fields returned by the backend.
- `ita_matrix_extract_booking_details_summary` extracts itinerary slices, segments, legs, pricing summaries, and fare-rule keys from raw `bookingDetails`.
- `ita_matrix_extract_fare_rules_text` flattens raw fare rules into rule/category entries and a joined `fullText`, while preserving raw output when requested.
- `ita_matrix_search_calendar_followup` runs the post-calendar cell-selection search when dates are already known.
- `ita_matrix_search_calendar_followup_from_option` runs the post-calendar search from an extracted calendar option.
- `ita_matrix_get_by_slice_view`, `ita_matrix_get_timebar_view`, and `ita_matrix_get_slice_selection_complete` expose the verified result-page flows without requiring callers to remember `summarizerSet` names.

## Next Research Tasks

- Capture and document browser-generated payloads for additional complex filter combinations and calendar follow-up selection.
- Decode response schema more thoroughly for filter response summaries, timebar rows, and booking details fields.
- Keep comparing live bundle symbols against MCP pass-through fields so any newly discovered UI control can become a named helper without losing raw coverage.
