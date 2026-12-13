# ITA Matrix MCP

A self-hostable FastMCP server for the ITA Matrix by Google web API.

This project exposes ITA Matrix flight search, fuzzy calendar search, result views, booking details (RBDs, fare basis, aircraft), and full ATPCO fare rules as Model Context Protocol (MCP) tools. Research notes on the underlying API are maintained in [docs/ita-matrix-api.md](docs/ita-matrix-api.md).

## Highlights

- **Lean 11-tool MCP surface** (~75% smaller prompt schema overhead compared to raw helper wrappers)
- **Server-side `search_id` session & dedupe cache** (bounded TTL/LRU) so follow-ups only pass `search_id` + `option_index`/`solution_id`, identical searches deduplicate for 3 minutes, and static airport/currency lookups cache for 24h (all supporting `force_refresh=true` to bypass cache)
- **Resilient outbound HTTP client** with per-route pooled `curl-cffi` sessions, `/v1/search` concurrency capping & spacing, round-robin load balancing across direct egress + configured HTTP/SOCKS proxies with unhealthy-route cooldown failover, transient HTTP 429/5xx & Matrix availability retries, and live Alkali JS bundle API key auto-discovery
- **Self-hosting ready** with Streamable HTTP (`/mcp`), SSE, and `stdio` transports, optional Bearer token authentication (`MCP_AUTH_TOKENS` + fail-closed `MCP_REQUIRE_AUTH`), unauthenticated `/health` probe, multi-stage non-root `Dockerfile`, and Portainer-ready `docker-compose.yml`

## Self-Hosting (Docker / Portainer + Nginx Proxy Manager)

Prebuilt multi-arch images (`linux/amd64`, `linux/arm64`) are published automatically to GitHub Container Registry on every push to `master` (tagged `:latest`, `:sha-<commit>`, and `:YYYYMMDD-<commit>`):

```bash
docker pull ghcr.io/smartjinyu/ita-matrix-mcp:latest
```

Quick local Docker run:

```bash
docker compose up -d
curl -sS http://127.0.0.1:8000/health
```

For full **Portainer stack**, **Nginx Proxy Manager** (custom timeouts/buffering, LAN Access List, and WAN Bearer-auth hardening), and remote MCP client configuration, see **[docs/self-hosting.md](docs/self-hosting.md)**.

## Local / Stdio Usage

### Prerequisites

- `uv` (including `uvx`)
- Python `>=3.13` (`uv` can download it automatically)

### Run via `uvx` (stdio)

```bash
uvx --from git+https://github.com/smartjinyu/ITA-Matrix-MCP.git ita-matrix-mcp
```

### Run via Streamable HTTP locally

```bash
uv run ita-matrix-mcp --transport http --host 127.0.0.1 --port 8000
```

### Local Stdio Client Configs

**Claude Code:**

```bash
claude mcp add -s user ita-matrix -- uvx --from git+https://github.com/smartjinyu/ITA-Matrix-MCP.git ita-matrix-mcp
```

**Codex:**

```bash
codex mcp add ita-matrix -- uvx --from git+https://github.com/smartjinyu/ITA-Matrix-MCP.git ita-matrix-mcp
```

## MCP Tools

| Tool | Purpose |
| :--- | :--- |
| `ita_matrix_search_flights` | Exact-date one-way, round-trip, or multi-city search (supports `routeLanguage`, `commandLine`, filters, cabins, pax). Returns `search_id` + compact `options`. |
| `ita_matrix_search_calendar` | Native fuzzy calendar search (`round-trip` or `one-way`) across a date window. Returns `search_id` + priced date/duration `options`. |
| `ita_matrix_calendar_followup` | Drill into a calendar `search_id` by `option_index` or date/stay duration. Returns a new exact `search_id` + flight `options`. |
| `ita_matrix_get_result_view` | Paginate, sort, filter, or switch view (`wholeTrip`, `bySlice`, `timebar`, `bySliceComplete`) on a cached `search_id`. |
| `ita_matrix_get_booking_details` | Full itinerary breakdown (segments, flight numbers, aircraft, booking codes/RBDs, fare basis, taxes, `fareRuleKeys`) for `search_id` + `option_index`/`solution_id`. |
| `ita_matrix_get_fare_rules` | Readable ATPCO fare rules text for one `fare_keys` (e.g. `0/0`) or all fares in a cached solution. |
| `ita_matrix_lookup_location` | Exact airport/city code lookup (`exact=True`) or partial-name autocomplete (`exact=False`). |
| `ita_matrix_find_airports_near_coords` | Find airports within a radius of latitude/longitude coordinates. |
| `ita_matrix_list_currencies` | List currencies supported by ITA Matrix. |
| `ita_matrix_api_metadata` | Return discovered cabins, sort keys, time presets, stop limits, and summarizer sets. |
| `ita_matrix_raw_request` | Escape hatch for calling relative ITA Matrix API paths (`/v1/search`, `/v1/summarize`, etc.) directly. |

## Agent Skill & Playbook

An optional agent skill with an execution playbook and live-verified QPX `routeLanguage` / `commandLine` syntax is included at [skills/ita-matrix/SKILL.md](skills/ita-matrix/SKILL.md) (and exposed on-demand as the read-only MCP resource `ita-matrix://playbook`).

You can install or symlink `skills/ita-matrix/` into your agent's skills directory (for example `~/.agents/skills/ita-matrix`, `~/.claude/skills/ita-matrix`, or `~/.gemini/config/skills/ita-matrix`).

## Environment Variables

See [.env.example](.env.example) for the complete list of supported environment variables (`MCP_TRANSPORT`, `MCP_HOST`, `MCP_PORT`, `MCP_PATH`, `MCP_STATELESS_HTTP`, `MCP_AUTH_TOKENS`, `MCP_REQUIRE_AUTH`, `MCP_TRUST_PROXY_HEADERS`, `MCP_FORWARDED_ALLOW_IPS`, `ITA_MATRIX_TIMEOUT_SECONDS`, `ITA_MATRIX_CACHE_TTL_SECONDS`, `ITA_MATRIX_API_KEY`, etc.).

## Development Checks

```bash
uv sync --group dev
uv run ruff check src tests scripts
uv run python -m unittest discover -s tests -v
uv run python scripts/smoke_test.py
```

The smoke test calls the live ITA Matrix backend and can take several minutes.
