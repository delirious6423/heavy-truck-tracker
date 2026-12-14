# Tracker MCP Server

Agent-native access to the Heavy Truck Sales & S&P 500 dataset over the
[Model Context Protocol](https://modelcontextprotocol.io) (stdio transport).
Agents can query the latest metrics, monthly series, NBER recession ranges,
signal summary, Class 8 orders, and range statistics — no screen-scraping
the dashboard, no CSV parsing on the agent side.

Pure Python 3.10+ standard library: no pip packages to install.

## Run

```bash
# from the repository root
python3 mcp/server.py
```

The server reads `<repo>/data/tracker.json` on every request (override with
the `TRACKER_JSON` environment variable), so it always reflects the latest
pipeline output. It speaks newline-delimited JSON-RPC on stdin/stdout;
logs go to stderr.

## Register with an MCP client

Generic stdio configuration (paths absolute or relative to your client):

```json
{
  "mcpServers": {
    "heavy-truck-tracker": {
      "command": "python3",
      "args": ["/absolute/path/to/heavy-truck-tracker/mcp/server.py"]
    }
  }
}
```

OpenCode (`opencode.json`):

```json
{
  "mcp": {
    "heavy-truck-tracker": {
      "type": "local",
      "command": ["python3", "/absolute/path/to/heavy-truck-tracker/mcp/server.py"]
    }
  }
}
```

## Tools

| Tool | Arguments | Returns |
|---|---|---|
| `get_latest_metrics` | — | Latest observation (trucks SAAR, YoY %, drawdown, signal, S&P 500 level/YoY, recession flag) + sync timestamp |
| `get_series` | `start?`, `end?` (YYYY-MM) | Monthly rows in range (default: full 1967-01→latest) |
| `get_recessions` | — | NBER recession `[start, end]` month ranges |
| `get_signal_summary` | `start?`, `end?` | Counts by signal, current signal, last-change month |
| `get_class8_orders` | `limit?` | ACT/FTR Class 8 orders, newest first |
| `get_range_stats` | `start`, `end` (required) | Trucks first/last/min/max, S&P first/last/change %, recession months, signal counts |

Invalid months/ranges and other bad input return a tool-level error
(`isError: true`) describing the problem; unknown tools/methods return
JSON-RPC errors.

## Resources

| URI | Content |
|---|---|
| `tracker://latest` | Latest observation + sync timestamp |
| `tracker://recessions` | NBER recession ranges |
| `tracker://class8-orders` | Class 8 orders log |
| `tracker://metadata` | Coverage, counts, and data provenance |

## Smoke test

```bash
python3 -m unittest mcp/test_server.py   # or: python3 mcp/test_server.py
```

Spawns the server over stdio and exercises initialize, tools/list,
tools/call, resources/read, and error paths against the real
`data/tracker.json`.
