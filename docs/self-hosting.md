# Self-Hosting Guide (Homelab / Portainer + Nginx Proxy Manager)

This guide covers deploying `ita-matrix-mcp` in a Docker homelab managed by **Portainer**, fronted by **Nginx Proxy Manager (NPM)** for LAN-only access today and safe optional WAN exposure later.

---

## Architecture Overview

```text
MCP Client (Antigravity / Claude Code / Codex / opencode)
   │  HTTPS (Streamable HTTP POST/GET /mcp, optional Bearer token)
   ▼
Nginx Proxy Manager (TLS termination, LAN Access List, long read timeout, buffering off)
   │  Docker internal network (or loopback)
   ▼
ita-matrix-mcp container (:8000)
   ├── GET  /health   (unauthenticated health probe for Docker/Portainer/Uptime Kuma)
   └── POST/GET /mcp  (Streamable HTTP MCP endpoint; Bearer auth when MCP_AUTH_TOKENS is set)
          │
          ▼
   https://alkalimatrix-pa.googleapis.com (ITA Matrix backend via curl-cffi)
```

---

## 1. Deploy in Portainer

### Option A: Portainer Stack (Web Editor — Easiest)

1. In Portainer, open **Stacks → Add stack**.
2. Name the stack `ita-matrix-mcp`.
3. Paste the contents of [`docker-compose.yml`](../docker-compose.yml) into the Web Editor.
4. **Networking choice:**
   - **NPM on the same Docker host (recommended):** Uncomment the `networks:` blocks in `docker-compose.yml`, replace `npm_network` with your Nginx Proxy Manager Docker network name (check in Portainer → Networks), and remove the `ports:` section so port `8000` is never exposed on the host.
   - **NPM on a different host/VM:** Keep `ports:`, and set `BIND_IP=<homelab-lan-ip>` in Portainer's Environment Variables.
5. Add any Environment Variables you want to override (see [`.env.example`](../.env.example)).
6. Click **Deploy the stack** and verify the container turns **healthy** (Docker checks `GET http://127.0.0.1:8000/health` every 30s).

### Option B: Portainer GitOps Stack

1. In Portainer, open **Stacks → Add stack → Repository**.
2. Repository URL: `https://github.com/smartjinyu/ITA-Matrix-MCP`
3. Reference: `refs/heads/master`
4. Compose path: `docker-compose.yml`
5. Configure environment variables in the Portainer UI and deploy.

---

## 2. Configure Nginx Proxy Manager (NPM)

### A. Create a Proxy Host

1. Go to **Hosts → Proxy Hosts → Add Proxy Host**.
2. **Details tab:**
   - **Domain Names:** e.g. `ita-mcp.home.arpa` or `ita-mcp.yourdomain.com`
   - **Scheme:** `http`
   - **Forward Hostname / IP:** `ita-matrix-mcp` (if sharing a Docker network) or your Docker host's LAN IP
   - **Forward Port:** `8000`
   - **Cache Assets:** Off
   - **Block Common Exploits:** On
   - **Websockets Support:** Optional (Streamable HTTP uses standard HTTP/1.1 + chunked SSE, not WebSockets)
3. **SSL tab:**
   - Select your wildcard or Let's Encrypt certificate.
   - Enable **Force SSL** and **HTTP/2 Support**.

### B. Required Custom Nginx Configuration (**Advanced** tab)

> [!IMPORTANT]
> Live ITA Matrix searches routinely take **15–60 seconds** (and up to ~90s for complex multi-city queries), and Streamable HTTP streams responses. Without increasing timeouts and disabling buffering, Nginx will return `504 Gateway Time-out` or stall responses.

Paste this into the **Advanced → Custom Nginx Configuration** box in NPM (keep these directives at `server` scope and do **not** define a `location /` block, which would suppress NPM's generated `location /` and bypass its Access Lists):

```nginx
# Keep at server scope (do NOT wrap in `location /`) so NPM retains
# its generated `location /` block, including Access Lists and proxy headers.

# ITA Matrix searches can take 30-90+ seconds
proxy_connect_timeout 30s;
proxy_send_timeout 180s;
proxy_read_timeout 180s;

# Required for MCP Streamable HTTP / SSE responses
proxy_buffering off;
proxy_cache off;
chunked_transfer_encoding on;
```

### C. Restrict to LAN-Only (Default Phase)

1. In NPM, go to **Access Lists → Add Access List** (e.g. `LAN Only`).
2. Under **Access**:
   - `allow 192.168.0.0/16`
   - `allow 10.0.0.0/8`
   - `allow 172.16.0.0/12`
   - `deny all`
   - Enable **Satisfy Any**.
3. Assign the `LAN Only` Access List to your `ita-matrix-mcp` Proxy Host.

Verify from a LAN machine:

```bash
curl -sS https://ita-mcp.yourdomain.com/health
```

Expected response:

```json
{"status":"ok","service":"ita-matrix-mcp","version":"7dc7f4e","auth_enabled":false,"cache_entries":0,"static_cache_entries":0,"outbound_routes":1}
```

### D. Outbound Throttling, Proxy Balancing, and Caching

To protect your residential/homelab IP when agents run parallel flight searches:

- **Concurrency & spacing:** `ITA_MATRIX_MAX_CONCURRENT_SEARCHES=2` caps simultaneous `/v1/search` calls, and `ITA_MATRIX_MIN_SEARCH_INTERVAL_SECONDS` enforces minimum spacing per outbound route.
- **Direct + HTTP/SOCKS proxy balancing:** Set `ITA_MATRIX_HTTP_PROXIES` to a comma-separated list of proxies (e.g. `http://user:pass@proxy1:8080,http://proxy2:8080`). By default (`ITA_MATRIX_PROXY_INCLUDE_DIRECT=true`), outbound requests round-robin across direct egress **and** every configured proxy, with automatic unhealthy-route cooldown (`ITA_MATRIX_PROXY_COOLDOWN_SECONDS=60`) and failover on retries. Proxy credentials are always redacted in logs.
- **Caching with explicit live refresh:** Static lookups (`lookup_location`, `list_currencies`, `find_airports_near_coords`) are cached for 24h (`ITA_MATRIX_STATIC_CACHE_TTL_SECONDS=86400`) and identical search payloads are deduplicated for 3 minutes (`ITA_MATRIX_SEARCH_DEDUPE_TTL_SECONDS=180`). Every cached tool accepts `force_refresh=true` when you want fresh live data immediately.

---

## 3. Hardening Checklist Before Opening to WAN

If you later decide to expose the MCP server to the public internet (instead of using Tailscale/WireGuard VPN), complete **all** steps below before removing your LAN Access List:

1. **Generate a strong bearer token:**
   ```bash
   openssl rand -hex 32
   ```
2. **Enable mandatory authentication in Portainer stack env vars:**
   ```env
   MCP_AUTH_TOKENS=<your-generated-64-char-hex-token>
   MCP_REQUIRE_AUTH=true
   ```
   - `MCP_REQUIRE_AUTH=true` is a fail-closed safeguard: the container refuses to boot if the token variable is accidentally cleared.
   - To issue separate revocable tokens per client (or rotate zero-downtime), pass a comma-separated list or `label:token` pairs:
     ```env
     MCP_AUTH_TOKENS=antigravity:<token1>,claude:<token2>
     ```
3. **Restrict trusted proxy IPs:**
   Set `MCP_FORWARDED_ALLOW_IPS` to your NPM Docker bridge subnet (e.g. `172.18.0.0/16`) instead of `*`.
4. **Enforce TLS in NPM:**
   Ensure **Force SSL** and **HSTS** are enabled in NPM's SSL tab. Never send Bearer tokens over plain HTTP on WAN.
5. **Verify unauthenticated requests are rejected:**
   ```bash
   # /health remains 200 OK for monitoring
   curl -i https://ita-mcp.yourdomain.com/health

   # /mcp without Authorization header MUST return 401 Unauthorized
   curl -i -X POST https://ita-mcp.yourdomain.com/mcp \
     -H "Content-Type: application/json" \
     -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}'
   ```
6. **Optional defense-in-depth:**
   - Restrict `/health` in NPM to internal monitoring IPs if you do not want version/cache metadata visible externally:
     ```nginx
     location = /health {
         allow 192.168.0.0/16;
         allow 10.0.0.0/8;
         allow 172.16.0.0/12;
         deny all;
         proxy_pass $forward_scheme://$server:$port;
     }
     ```
   - Or keep the endpoint LAN-only and access remotely via Tailscale / WireGuard instead of opening port 443 to the public internet.

---

## 4. Connecting MCP Clients Over Streamable HTTP

Replace `https://ita-mcp.yourdomain.com/mcp` with your NPM URL, and include the `Authorization` header whenever `MCP_AUTH_TOKENS` is enabled.

### Claude Code

```bash
# LAN (no auth)
claude mcp add --transport http -s user ita-matrix https://ita-mcp.yourdomain.com/mcp

# With Bearer token
claude mcp add --transport http -s user ita-matrix https://ita-mcp.yourdomain.com/mcp \
  --header "Authorization: Bearer <your-token>"
```

### Codex (`~/.codex/config.toml`)

```toml
[mcp_servers.ita_matrix]
url = "https://ita-mcp.yourdomain.com/mcp"
bearer_token_env_var = "ITA_MATRIX_MCP_TOKEN"
tool_timeout_sec = 180
```

### Antigravity / Standard MCP JSON Config

```json
{
  "mcpServers": {
    "ita-matrix": {
      "serverUrl": "https://ita-mcp.yourdomain.com/mcp",
      "headers": {
        "Authorization": "Bearer <your-token>"
      }
    }
  }
}
```

### opencode (`opencode.jsonc`)

```jsonc
{
  "mcp": {
    "ita-matrix": {
      "type": "remote",
      "url": "https://ita-mcp.yourdomain.com/mcp",
      "headers": {
        "Authorization": "Bearer <your-token>"
      },
      "enabled": true,
      "timeout": 180000
    }
  }
}
```

---

## 5. Updating in Portainer

Every push to `master` that passes lint, unit tests, and Docker smoke tests automatically builds and pushes a fresh multi-arch image (`linux/amd64`, `linux/arm64`) to GitHub Container Registry tagged:

- `ghcr.io/smartjinyu/ita-matrix-mcp:latest`
- `ghcr.io/smartjinyu/ita-matrix-mcp:sha-<short-commit>`
- `ghcr.io/smartjinyu/ita-matrix-mcp:<YYYYMMDD>-<short-commit>`

The running commit hash is also reported in `GET /health` (`version`) and MCP server metadata.

In Portainer:
1. Open your `ita-matrix-mcp` container or stack.
2. Click **Pull and redeploy** to update to the latest `master` build (or pin a specific commit tag like `ghcr.io/smartjinyu/ita-matrix-mcp:sha-7dc7f4e` in `docker-compose.yml` to lock or roll back).
