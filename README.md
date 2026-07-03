# ITA Matrix MCP

A FastMCP server for the ITA Matrix by Google web API.

This project exposes ITA Matrix search, result-view, booking-detail, and fare-rule
workflows as Model Context Protocol tools. It was built by inspecting the live
ITA Matrix web app bundle and network traffic. Research notes are maintained in
[docs/ita-matrix-api.md](docs/ita-matrix-api.md).

## Prerequisites

- `uv`, including the `uvx` shortcut
- Python `>=3.13`; `uv` can manage and download Python when allowed
- An MCP-capable client, such as Codex, Claude Code, or opencode

## Quick Smoke Test

Run the server directly from GitHub:

```bash
uvx --from git+https://github.com/Sakura-Byte/ITA-Matrix-MCP.git ita-matrix-mcp
```

The server uses stdio by default. When started by an MCP client, the client owns
the process and communicates with it over stdin/stdout.

For local development from a clone:

```bash
uv run ita-matrix-mcp
```

## Install In Codex

Use the Codex MCP CLI:

```bash
codex mcp add ita-matrix -- uvx --from git+https://github.com/Sakura-Byte/ITA-Matrix-MCP.git ita-matrix-mcp
```

In the Codex TUI, run `/mcp` to confirm that `ita-matrix` is active.

Equivalent `~/.codex/config.toml` configuration:

```toml
[mcp_servers.ita_matrix]
command = "uvx"
args = ["--from", "git+https://github.com/Sakura-Byte/ITA-Matrix-MCP.git", "ita-matrix-mcp"]
startup_timeout_sec = 30
tool_timeout_sec = 180
```

Codex also supports project-scoped `.codex/config.toml` files for trusted
projects if you want this server available only in one repository.

## Install In Claude Code

Add the stdio server to your user-level Claude Code MCP configuration:

```bash
claude mcp add -s user ita-matrix -- uvx --from git+https://github.com/Sakura-Byte/ITA-Matrix-MCP.git ita-matrix-mcp
claude mcp list
```

Scope options:

- `-s user`: available globally for your user
- `-s local`: project-local configuration
- `-s project`: shared project configuration

Inside Claude Code, use `/mcp` to inspect configured MCP servers and their
connection status.

## Install In opencode

Add the server to `opencode.jsonc`:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "ita-matrix": {
      "type": "local",
      "command": [
        "uvx",
        "--from",
        "git+https://github.com/Sakura-Byte/ITA-Matrix-MCP.git",
        "ita-matrix-mcp"
      ],
      "enabled": true,
      "timeout": 30000
    }
  }
}
```

Restart opencode after changing the config so it can start the MCP server and
fetch the tool list.

## Tool Coverage

Search workflows:

- Exact-date one-way, round-trip, and multi-city searches
- Fuzzy calendar searches for one-way and round-trip trips
- Calendar follow-up searches after selecting a priced date or duration option
- Raw `/v1/search` requests for advanced or newly discovered Matrix fields

Search construction helpers:

- Passenger counts, pages, sort keys, cabin and availability options
- Exact-date slices, date flexibility, preferred time windows, routing code, and extension code
- Top-level and per-slice filters for carriers, stops, time windows, price, warnings, airports, and duration

Result and detail workflows:

- Whole-trip solution extraction
- By-slice result views and selectable slice options
- Timebar result views
- Slice-selection completion
- Booking details, booking-code summaries, fare-rule keys, and full fare-rule text
- Raw `/v1/summarize` requests

Metadata and location tools:

- API metadata and local research notes
- Currency listing
- Exact airport/city/multi-airport code lookup
- Location autocomplete
- Nearby-airport geosearch by coordinates
- Direct raw requests to discovered Matrix API paths

## Example Prompts

After installing the MCP server in your client, try:

- "Search ITA Matrix for LAX to JFK on 2026-09-10, one passenger, nonstop if possible."
- "Find the cheapest round-trip calendar options from SFO to HND in October 2026 for 7 to 10 nights."
- "Get booking details and fare rules for the first returned solution."

## Development Checks

```bash
uv run python -m unittest discover -s tests
uv run python scripts/smoke_test.py
```

The smoke test calls the live ITA Matrix backend and can take several minutes.
