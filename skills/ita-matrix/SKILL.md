---
name: ita-matrix
description: >-
  Fast execution playbook and live-verified QPX routing/extension code reference
  for the ita-matrix MCP server. Activate whenever searching cash airfares,
  multi-month fare calendars, specific booking classes (RBDs), fare basis codes,
  routing/connection constraints, or ATPCO fare rules using ita-matrix MCP tools.
---

# ITA Matrix MCP Playbook & Live-Verified Syntax

Live `ita-matrix` searches hit Google's QPX/Alkali backend and typically take **20–55 seconds per call**. Minimize round-trips by batching upfront, using only live-verified QPX syntax below, and stopping promptly on empty results.

---

## 1. Fast Execution Playbook

1. **Batch Multi-Month Calendars Smartly**:
   - `ita_matrix_search_calendar` searches ~1 month (30–31 days) per call. For multi-month windows (e.g., Feb–Jun), batch **2–3 monthly calls in parallel per wave** rather than probing one month at a time.
   - Note: `ita-matrix-mcp` caps outbound `/v1/search` concurrency at `ITA_MATRIX_MAX_CONCURRENT_SEARCHES=2` by default; firing 5–6+ searches in one burst queues tail requests behind the semaphore and can hit MCP client or reverse-proxy timeouts unless concurrency/proxies are scaled up.
   - Skip `ita_matrix_api_metadata` unless an enum changes — valid constants are listed in Section 2.
2. **Use Fast (<1s) Location Helpers First**:
   - Use `ita_matrix_lookup_location` or `ita_matrix_find_airports_near_coords` to resolve multi-airport city codes (e.g., `TYO`, `LON`, `NYC`, `SEL`) before running slow fare searches.
   - Use `ita_matrix_lookup_location(..., location_type="SALES_CITIES")` when resolving non-airport point-of-sale cities.
3. **Strict `0`-Result Stop Rule (Max 1 Diagnostic Round)**:
   - If a constrained search (e.g., a specific booking class `f bc=g` on a specific flight) returns `0` solutions:
     1. Run **1** single-date check with `check_availability: false` (separates *sold out* from *no published fare filed in ATPCO*).
     2. Optionally run **1** single-date unfiltered check (without `bc=`) to confirm the flight operates on that day and see the actual lowest published RBD.
     3. **Stop there.** Do not speculatively probe unrelated routes, points of sale, or unrequested fallback calendars unless the user asks.
4. **Reuse `search_id` & Server Caches Instead of Re-Searching**:
   - Drill down with `ita_matrix_calendar_followup`, paginate/sort/filter with `ita_matrix_get_result_view`, inspect RBDs/fare basis/aircraft with `ita_matrix_get_booking_details`, and pull ATPCO rules with `ita_matrix_get_fare_rules` (omit `fare_keys` to fetch **all** fare components automatically, or pass a specific key such as `fare_keys: "0/0"` from `fareRuleKeys`).
   - Identical searches deduplicate server-side for 3 minutes and location/currency lookups cache for 24h; pass `force_refresh: true` only when an explicit live re-check is needed.

---

## 2. MCP Tool & Form Semantics Quick Reference

- **`ita_matrix_search_calendar`**: `trip_type` (`"one-way"` | `"round-trip"`), `origin_codes` (`["SEA"]`), `destination_codes` (`["ICN"]`), `start_date`, `end_date`, `min_stay` / `max_stay` (nights; `0` = same-day), `max_stop_count` (`0` nonstop, `1` up to 1 stop, `2` up to 2 stops, `-1` no limit), `max_legs_relative_to_min` (extra stops beyond minimum possible; **defaults to `1`**), `cabin`, `change_of_airport` (default `true`), `check_availability` (default `true`), `currency` (defaults to sales city currency), `sales_city` (defaults to origin city; affects POS fares/taxes), `pax`.
  - Pass outbound routing/extension codes via `extra_slice_fields: {"routeLanguage": "...", "commandLine": "..."}`.
  - **Round-trip calendar slice fields**: `extra_slice_fields` applies **only to the outbound slice** (`slices[0]`). Pass `return_slice_fields: {"routeLanguage": "...", "commandLine": "..."}` to constrain the return slice (`slices[1]`) independently (mirroring Matrix's separate outbound/return boxes). Both slices' `routeLanguage` and `commandLine` carry forward automatically into `ita_matrix_calendar_followup`.
- **`ita_matrix_search_flights`**: `slices` array (`origin`, `destination` — string or list of codes — `date`, optional `routeLanguage`, `commandLine`, `dateModifier: {"minus": 1, "plus": 1}` up to `±2`, `timeRanges: [{"min": "08:00", "max": "14:00"}]`, `isArrivalDate: true` for date-line arrivals, `filter`), plus top-level `cabin`, `max_stop_count`, `max_legs_relative_to_min`, `change_of_airport`, `check_availability`, `currency`, `sales_city`, `sorts`, `filters`, `page_size`.
- **Extra-stops trap (`max_legs_relative_to_min`)**: Defaults to `1`. On routes that have nonstop service (min = 0 stops), this caps results at 1 stop even if `max_stop_count: -1` — pass `max_legs_relative_to_min: -1` to allow 2+ stop routings.
- **`cabin` enum** (Matrix dropdown labels):
  - `"COACH"` = *Cheapest available*
  - `"PREMIUM-COACH"` (alias `"PREMIUM"`) = *Premium Economy*
  - `"BUSINESS"` = *Business class or higher*
  - `"FIRST"` = *First class*
  - Note: When results in the requested cabin are sparse, Matrix may backfill other cabins (flagged in advisories). To strictly enforce or exclude cabins, use `+CABIN` / `-CABIN` in `commandLine` (Section 4).
- **Direct vs. Nonstop**: `F` / bare carrier (`UA`) matches a *direct* flight (single flight number, may include an en-route stop); `N` / `N:UA` requires a strict *nonstop* (single leg).

---

## 3. Live-Verified Routing Codes (`routeLanguage`)

Enter in `routeLanguage` (per slice in `search_flights`, or in `extra_slice_fields` / `return_slice_fields` for `search_calendar`). Space-separate sequential legs/points; comma-separate alternatives (no spaces after commas). Prefixes `C:`, `X:`, `F:` are optional. Operators: `?` (0 or 1), `+` (1 or more), `*` (0 or more), `~` (negation).

| Syntax | Meaning | Example |
| :--- | :--- | :--- |
| `AA` / `C:AA` | Direct flight marketed by `AA` (allows codeshares) | `C:AA` |
| `AA+` | 1 or more flights marketed by `AA` | `AA+` |
| `AA151` / `F:AA151` | Specific flight number | `F:AA151` |
| `UA100-999` | Flight number range on carrier | `UA100-999` |
| `~UA882+` / `~UA500-510+` | Exclude specific flight or flight number range | `~UA882+`, `~UA500-510+` |
| `O:AA` / `O:AA,DL` | **Operating** carrier(s) (physical metal; carrier code only) | `O:AA`, `O:AA,DL` |
| `N` / `N:UA` | Any nonstop flight / nonstop on `UA` | `N`, `N:UA` |
| `F`, `F F`, `F?` | Any 1 flight / 2 flights / optional 0–1 flight | `F ~SFO F`, `AA F?` |
| `X` / `X?` | 1 connection point / 0–1 connection point | `X?` |
| `X:SFO` / `X:SFO,PDX` | Force connection at `SFO` (or `SFO`/`PDX`) | `X:SFO`, `C:AS X:SFO,PDX C:AS` |
| `DL CHI DL` | Sandwich routing (carrier -> hub -> carrier) | `DL CHI DL` |
| `~DL,UA+` | Exclude carriers `DL` and `UA` across 1+ flights | `~DL,UA+` |
| `~SFO` | Exclude connection airport | `F ~SFO F` |
| `~l:nUS+` | Exclude connections in a 2-letter ISO country (e.g., `US`) | `~l:nUS+` |

---

## 4. Live-Verified Extension Codes (`commandLine`)

Enter in `commandLine` **without** a leading `/` (the MCP maps `commandLine` directly to Matrix's Extension Codes box). Separate multiple commands with semicolons (`;`). Commands are case-insensitive.

### Faring: Booking Class & Fare Basis (`F ...`)
| Syntax | Meaning | Example |
| :--- | :--- | :--- |
| `F bc=y` | Require prime booking class (actual RBD may vary per booking code exception tables) | `f bc=l` |
| `F bc=y\|bc=b` | Match any of multiple RBDs (must repeat `bc=`) | `f bc=l\|bc=m` |
| `F ~bc=x` | Exclude booking class (e.g., skip Basic Economy) | `f ~bc=x` |
| `F ~bc=x; F ~bc=l` | Chain exclusions with `;` to step up the fare ladder | `f ~bc=x; f ~bc=l` |
| `F CC.AAA+BBB.FFFFFF` | Exact carrier + city-pair market + fare basis | `f aa.lon+chi.yup` |
| `F CC..FFFFFF` | Carrier + fare basis (any market) | `f aa..yup` |
| `F ..FFFFFF` | Fare basis only (any carrier/market) | `f ..yup\|..f` |
| `F .AAA+BBB.` | City-pair market only (force through fares) | `f .lon+chi.` |
| `F ..Y-\|..B-` | Fare basis prefix wildcard (`-` matches variable chars) with `\|` OR | `f ..y-\|..b-` |
| `F ..-tmn` | Fare basis suffix wildcard (`-` before suffix) | `f ..-tmn` |

### Cabins, Alliances & Airlines
| Syntax | Meaning | Example |
| :--- | :--- | :--- |
| `+CABIN 1` / `2` / `3` | Require First (`1`), Business (`2`), or Economy (`3`) | `+cabin 2`, `+cabin 3` |
| `+CABIN premium-coach` / `pe` | Require Premium Economy (`premium-coach` or `pe`) | `+cabin premium-coach`, `+cabin pe` |
| `-CABIN code1 ...` | Prohibit booking in specified cabin(s) | `-cabin 1` |
| `ALLIANCE oneworld` | Restrict to alliance (`oneworld`, `skyteam`, `star-alliance`) | `alliance oneworld` |
| `ALLIANCE oneworld star-alliance` | Allow multiple alliances (**space-separated**, not `\|`) | `alliance oneworld star-alliance` |
| `AIRLINES AA DL` / `-AIRLINES NK` | Allow only / prohibit space-separated marketing carriers | `airlines AA DL`, `-airlines NK` |
| `OPAIRLINES AA` / `-OPAIRLINES DL` | Allow only / prohibit space-separated **operating** carriers | `opairlines AA`, `-opairlines DL` |

### Connections, Timing, Distance, Aircraft & Exclusions
| Syntax | Meaning | Example |
| :--- | :--- | :--- |
| `-CITIES DFW ORD` | Prohibit connections at space-separated cities | `-cities DFW ORD` |
| `MINCONNECT 60` / `1:00` | Minimum connection time (minutes or `HH:MM`) | `minconnect 1:00` |
| `MAXCONNECT 180` / `3:00` | Maximum connection time (minutes or `HH:MM`) | `maxconnect 3:00` |
| `PADCONNECT 15` / `0:15` | Extra buffer above airline MCT (minutes or `HH:MM`) | `padconnect 0:15` |
| `MAXDUR 360` / `6:00` | Max slice total duration (minutes or `HH:MM`) | `maxdur 6:00` |
| `MAXSTOPS 1` | Max stops on slice (plural `MAXSTOPS`, not `MAXSTOP`) | `maxstops 1` |
| `MINMILES 900` / `MAXMILES 1500` | Min / max flown distance in miles | `minmiles 900; maxmiles 1500` |
| `AIRCRAFT T:789` / `T:787` | Require specific IATA equipment (`T:789`) or parent family (`T:787`, `T:32S`, `T:350`, `T:777`, `T:330`, `T:737`) | `aircraft t:787` |
| `-AIRCRAFT T:738` | Exclude specific equipment code or family | `-aircraft t:738` |
| `AIRCRAFT C:<cat>` / `-AIRCRAFT C:<cat>` | Include/exclude category: `C:JET`, `C:TURBOPROP`, `C:PISTON`, `C:TRAIN`, `C:HELICOPTER`, `C:AMPHIBIAN`, `C:SURFACE` | `-aircraft c:turboprop c:train` |
| `-CODESHARE` | Disallow codeshare flights | `-codeshare` |
| `-OVERNIGHT` / `-OVERNIGHTS` | Disallow overnight stops (singular & plural both work) | `-overnight` |
| `-REDEYE` / `-REDEYES` | Disallow red-eye flights (singular & plural both work) | `-redeye` |
| `-PROP` / `-PROPS` | Disallow propeller aircraft (singular & plural both work) | `-props` |
| `-CHANGE` | Disallow airport changes during connections | `-change` |
| `-TRAIN` | Disallow rail segments | `-train` |
| `-NOFIRSTCLASS` | All flights must offer a First Class cabin (even if booked in another cabin) | `-nofirstclass` |

---

## 5. Live-Verified Pitfalls & Doc Bugs to Avoid

All of these were tested live against QPX via `ita-matrix` MCP and **rejected or silently returned `0`** (including errors in Matrix's own Help UI and third-party guides):

- **`C:PROP`** *(even though Matrix's own Help example shows `AIRCRAFT T:737 C:PROP`)* -> QPX error (`"C:PROP" is not an Aircraft`). Use `C:TURBOPROP` or `-PROPS`.
- **`~UA5000-9999,AA,DL+`** *(even though Matrix's own Help example shows this)* -> QPX error (`Bad route specification`). Do **not** mix flight numbers/ranges with bare carrier codes in one comma list; put `~UA5000-9999+` in `routeLanguage` and `-AIRLINES AA DL` in `commandLine`.
- **`+alliance ...` / `-alliance ...`** -> QPX error (`Illegal COMMAND-LINE prefix`). Use bare `ALLIANCE <name>`.
- **`ALLIANCE oneworld|star-alliance`** *(shown on some third-party guides)* -> QPX error (`is not a Carrier Alliance`). Separate multiple alliances with **spaces**: `ALLIANCE oneworld star-alliance`.
- **`MAXSTOP 2`** *(typo in some third-party guides)* -> Use plural `MAXSTOPS 2`.
- **`O:AA151`** -> QPX error (`Bad route specification`). `O:` accepts carrier codes only (`O:AA`), not flight numbers.
- **`bc=g`** (without `F `) -> QPX error (`Illegal COMMAND-LINE prefix`). Always prefix with `F ` (`F bc=g`).
- **`F bc=l|m`** -> Silently returns `0`. Repeat `bc=`: `F bc=l|bc=m`.
- **`F ..tmn`** -> Silently returns `0` for suffix matching. Include the `-` wildcard: `F ..-tmn`.
- **`-bus` / `refundable`** -> QPX error (`Illegal COMMAND-LINE prefix`).
