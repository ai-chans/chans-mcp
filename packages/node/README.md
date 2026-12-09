# Chans MCP

Connect your MCP client to manage permitted workspace resources, request calls with explicit goals, and read their outcomes.
Get a workspace API key from **Developer settings → API keys** with the permissions needed for your task. Enable **Start calls** only to place calls; management requires explicitly selected workspace management scopes.
The calling workflow needs `agents:read`, `runs:create` and `runs:read`; stopping a call also needs `runs:cancel`.

## Request a call and retrieve the output

1. Use `list_agents` to choose a published assistant.
2. Use `request_call` with that assistant, the recipient, your objective, contact authorization
   and a unique `request_id`. Optional context supplies facts for the call.
3. Keep the returned `run_id`. Use `get_run` for progress and the final outcome, following
   `next_check_after_seconds` while it is not terminal.
4. Use `get_run_transcript` for what was said and `get_run_recording` when audio was saved.

A disconnected client does not prove that a submitted call failed. Check its status before
retrying; reuse the same `request_id` and arguments for the same intended call. Do not create
another call just to retrieve an outcome. The launcher forwards Core's current tool schemas;
it adds no separate calling workflow or tool catalog.

## Manage agents and knowledge

The launcher forwards the server's current tool catalog without copying it. Calling access alone does not allow editing an agent. An owner or admin must explicitly grant workspace management scopes; keys restricted to one published agent remain calling-only.

Use `get_agent` → `update_agent_draft` → `publish_agent` → `list_agent_versions`. Updates include voice, general instructions, the incoming goal, greetings, knowledge selections and permitted tool connections. Supply `expected_updated_at` from the current draft. Atomic save-and-publish additionally requires publication permission. General instructions apply to both call directions; each outgoing request supplies its own objective.

Knowledge is workspace-owned: use `list_knowledge`, `get_knowledge`, `create_knowledge`, `update_knowledge`, `prepare_knowledge` and `delete_knowledge`. Preparing a source does not publish an agent; republish each agent that should adopt the prepared revision. Management tools use structured document content. Source updates require the current timestamp.

The management catalog also includes draft creation/listing, available voices, integrations, runtime inspection and dependency-checked agent deletion. Management permissions are separate from call-starting and call-stopping permissions. See the [tool names, arguments and permissions](https://www.chans.ai/docs/reference/mcp#manage-agents-and-workspace-knowledge) before granting access. The authenticated connection determines the workspace; MCP callers do not supply a workspace ID.

## Connect directly over HTTP (recommended)

No package installation is needed. Use `https://api.chans.ai/mcp/` and send your
API key in the `Authorization` header.

### Cursor

Open `~/.cursor/mcp.json`, paste the configuration below, and replace the API key.
If `mcpServers` already exists, add only the `chans` entry inside it.

```json
{
  "mcpServers": {
    "chans": {
      "url": "https://api.chans.ai/mcp/",
      "headers": {
        "Authorization": "Bearer YOUR_CHANS_API_KEY"
      }
    }
  }
}
```

[Cursor setup reference](https://prod.cursor.com/help/customization/mcp).

### Claude Code

```sh
claude mcp add --scope user --transport http chans https://api.chans.ai/mcp/ --header "Authorization: Bearer YOUR_CHANS_API_KEY"
```

Run `claude mcp list` to check the connection, or `/mcp` inside Claude Code.
For JSON configuration in `.mcp.json`, use the Cursor example above and add
`"type": "http"` to the `chans` entry.
[Claude Code setup reference](https://code.claude.com/docs/en/mcp).

### VS Code

Run **MCP: Open User Configuration** from the Command Palette and paste:

```json
{
  "servers": {
    "chans": {
      "type": "http",
      "url": "https://api.chans.ai/mcp/",
      "headers": {
        "Authorization": "Bearer YOUR_CHANS_API_KEY"
      }
    }
  }
}
```

Save, then use **MCP: List Servers** to start `chans`.
[VS Code setup reference](https://code.visualstudio.com/docs/agents/reference/mcp-configuration).

### Dev and custom headers

For Cursor, use this configuration. For Claude Code, add `"type": "http"` inside
`chans-dev`. For VS Code, also change `mcpServers` to `servers`.

```json
{
  "mcpServers": {
    "chans-dev": {
      "url": "https://dev-api.chans.ai/mcp/",
      "headers": {
        "Authorization": "Bearer YOUR_DEV_CHANS_API_KEY",
        "CF-Access-Client-Id": "YOUR_CF_CLIENT_ID",
        "CF-Access-Client-Secret": "YOUR_CF_CLIENT_SECRET",
        "X-Custom-Header": "YOUR_VALUE"
      }
    }
  }
}
```

Add any application headers your endpoint needs. Cloudflare's header names use
hyphens as shown above; your Access policy must allow the service token.
Direct connections use your MCP client's header handling.
[Cloudflare service-token setup](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/).

## Use npx or uvx (stdio)

Use the launcher when your client requires a local command, including the
Claude Desktop **Settings → Developer → Edit Config** setup.
You need Node.js 22+ for npx, or uv and Python 3.12+ for uvx.
No global package installation is needed.

Paste one configuration below, replace the API key, save, and restart your client.

### With npx

```json
{
  "mcpServers": {
    "chans": {
      "command": "npx",
      "args": ["-y", "@ai-chans/mcp"],
      "env": {
        "CHANS_API_KEY": "YOUR_CHANS_API_KEY"
      }
    }
  }
}
```

### One-command setup for Claude Code or Codex

Set `CHANS_API_KEY` in your terminal's private environment first. No global npm install is needed:

```sh
# Claude Code
claude mcp add --scope user --transport stdio chans --env CHANS_API_KEY="$CHANS_API_KEY" -- npx -y @ai-chans/mcp --url https://api.chans.ai/mcp/

# Codex CLI (also available through Codex MCP settings)
codex mcp add chans --env CHANS_API_KEY="$CHANS_API_KEY" -- npx -y @ai-chans/mcp --url https://api.chans.ai/mcp/
```

These commands register a launcher that the client starts on demand. For Codex's shared
configuration file, forward credentials from its launch environment explicitly:

```toml
[mcp_servers.chans]
command = "npx"
args = ["-y", "@ai-chans/mcp", "--url", "https://api.chans.ai/mcp/"]
env_vars = ["CHANS_API_KEY"]
```

Claude Desktop and Vargos use the `mcpServers` JSON example above rather than Codex's TOML.
See [Claude Code's stdio setup](https://code.claude.com/docs/en/mcp#option-3-add-a-local-stdio-server)
and [Codex MCP configuration](https://developers.openai.com/codex/mcp/).

### DEV behind Cloudflare Access

Use a DEV Chans API key and a Cloudflare service token allowed by the DEV Access policy:

```json
{
  "mcpServers": {
    "chans-dev": {
      "command": "npx",
      "args": ["-y", "@ai-chans/mcp"],
      "env": {
        "CHANS_MCP_URL": "https://dev-api.chans.ai/mcp/",
        "CHANS_API_KEY": "YOUR_DEV_CHANS_API_KEY",
        "CF_ACCESS_CLIENT_ID": "YOUR_CF_CLIENT_ID",
        "CF_ACCESS_CLIENT_SECRET": "YOUR_CF_CLIENT_SECRET"
      }
    }
  }
}
```

**Environment names use underscores.** `CF-Access-Client-Id` and `CF-Access-Client-Secret`
are HTTP header names, not environment names. A top-level `headers` object is not forwarded
to an npx/stdio child. Use `env` as above, or explicit `--header` arguments below.
For Codex DEV, change the URL in `args` and add both Cloudflare underscore names to `env_vars`.

### With uvx

```json
{
  "mcpServers": {
    "chans": {
      "command": "uvx",
      "args": ["chans-mcp"],
      "env": {
        "CHANS_API_KEY": "YOUR_CHANS_API_KEY"
      }
    }
  }
}
```

[Claude Desktop setup reference](https://modelcontextprotocol.io/docs/develop/connect-local-servers).

### Custom headers with stdio

Use `--header "Name: value"` for each header. With **0.1.4+**, this configuration
needs no environment variables:

```json
{
  "mcpServers": {
    "chans-dev": {
      "command": "npx",
      "args": [
        "-y", "@ai-chans/mcp",
        "--url", "https://dev-api.chans.ai/mcp/",
        "--header", "Authorization: Bearer YOUR_DEV_CHANS_API_KEY",
        "--header", "CF-Access-Client-Id: YOUR_CF_CLIENT_ID",
        "--header", "CF-Access-Client-Secret: YOUR_CF_CLIENT_SECRET",
        "--header", "X-Custom-Header: YOUR_VALUE"
      ]
    }
  }
}
```

For uvx, use `"command": "uvx"` and replace the first two arguments with
`"chans-mcp"`. The same flags work with `doctor`. `--url` overrides
`CHANS_MCP_URL`; it defaults to production when neither is set.

A stdio client does not forward a top-level `headers` field to its child process.
Use the arguments above. `CHANS_API_KEY` remains supported instead of an explicit
Authorization header; do not configure both. The Cloudflare environment variables
from 0.1.3 remain supported for existing configurations.

Headers are checked for valid HTTP names and printable ASCII values. Control
characters (including CR/LF), duplicate names ignoring case, and HTTP/MCP transport
header overrides are rejected. The limit is 64 headers and 16 KiB in total.
Credentials are not printed or forwarded across origins. Header values are not
HTML-escaped or otherwise rewritten; validation protects HTTP framing.

### Other stdio clients

Choose **stdio** and enter:

| Field | npx | uvx |
|---|---|---|
| Command | `npx` | `uvx` |
| Arguments | `-y`, `@ai-chans/mcp` | `chans-mcp` |
| Environment | `CHANS_API_KEY=YOUR_CHANS_API_KEY` | `CHANS_API_KEY=YOUR_CHANS_API_KEY` |

On Windows, use `npx.cmd` if your app cannot launch `npx`. If a command cannot be
found, use its full executable path.

Both connection methods use the tools exposed by Chans Core. Your API key's scopes
determine which tools are available. Keep credentials out of shared configuration files.

[Development](https://github.com/ai-chans/chans-mcp/blob/main/DEVELOPMENT.md) ·
[Releases](https://github.com/ai-chans/chans-mcp/blob/main/RELEASE.md)

## Check a connection without making a call

With the same environment as your MCP client:

```sh
npx -y @ai-chans/mcp doctor --url https://dev-api.chans.ai/mcp/
# Python alternative:
uvx chans-mcp doctor --url https://dev-api.chans.ai/mcp/
```

Doctor initializes MCP and lists authorized tools; it never calls a product tool.

| Failure | What to check |
|---|---|
| Authentication failed / HTTP 401 | Chans key, revocation and the selected DEV/production deployment |
| Cloudflare login or challenge | Service-token ID/secret and the endpoint's Access policy |
| Access denied / HTTP 403 | Key permissions and gateway policy; the status alone does not identify which denied access |
| Wrong endpoint / HTTP 404, 405, 406 or 415 | Exact `/mcp/` path and Streamable HTTP transport |
| Session unavailable / HTTP 404 after connection | Reconnect; check any submitted call's status first |
| Rate limit / HTTP 429 | Wait before reconnecting |
| Server/gateway failure or network closure | Service availability, DNS, TLS and connectivity |

Version 0.1.6 and later report these categories without printing remote bodies, URLs
or credentials. It also rejects hyphenated Cloudflare environment names before connecting.
Version 0.1.5 already supports the underscore `env` configuration above.

## Protocol compatibility

This is a thin stdio-to-Streamable-HTTP bridge using official SDK transports. The tested
compatibility contract is handshake-based MCP `2025-11-25`, including JSON/SSE results,
negotiated protocol headers, pagination, sessions and cancellation. It is not a claim of
full compatibility with the newer handshake-free `2026-07-28` revision. This stdio launcher uses preconfigured workspace API keys. OAuth-capable clients can connect directly to the hosted server using its discovery and approval flow.

For this call-and-result workflow, use a compatible client mode; no custom tasks protocol
or extra polling service is needed. The bridge never rewrites schemas/results or replays
failed tool POSTs. Redirects are not followed, protecting custom credentials.

Specification references: [handshake-based HTTP transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports),
[current HTTP transport](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http)
and [authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization).
