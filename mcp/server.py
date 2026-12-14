#!/usr/bin/env python3
"""MCP server for the Heavy Truck Sales & S&P 500 Tracker.

Stdlib-only Model Context Protocol (stdio, newline-delimited JSON-RPC)
server so AI agents can query the generated tracker dataset natively:
latest metrics, monthly series ranges, NBER recession ranges, signal
summary, Class 8 orders, and range statistics.

Reads <repo>/data/tracker.json (override with $TRACKER_JSON). The file is
re-read on every request, so agents always see the latest pipeline output.
No pip dependencies: run with `python3 mcp/server.py` (see mcp/README.md).
"""

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

SERVER_NAME = "heavy-truck-tracker-mcp"
SERVER_VERSION = "1.0.0"
SUPPORTED_PROTOCOLS = ["2024-11-05", "2025-03-26", "2025-06-18"]
DEFAULT_PROTOCOL = "2024-11-05"

REPO_ROOT = Path(__file__).resolve().parent.parent
TRACKER_PATH = Path(os.environ.get("TRACKER_JSON", REPO_ROOT / "data" / "tracker.json"))

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def load_tracker() -> dict:
    with open(TRACKER_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def valid_month(value, field):
    if not isinstance(value, str) or not MONTH_RE.match(value):
        raise ValueError(f"{field} must be a YYYY-MM string, got {value!r}")
    return value


def filter_series(data, arguments):
    start = arguments.get("start")
    end = arguments.get("end")
    if start is not None:
        valid_month(start, "start")
    if end is not None:
        valid_month(end, "end")
    if start and end and start > end:
        raise ValueError(f"start {start} is after end {end}")
    return [
        row for row in data.get("series", [])
        if (start is None or row["month"] >= start)
        and (end is None or row["month"] <= end)
    ]


def tool_result(payload, is_error=False):
    return {
        "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
        "isError": is_error,
    }


def call_tool(name, arguments):
    arguments = arguments or {}
    data = load_tracker()

    if name == "get_latest_metrics":
        return tool_result({
            "updated_utc": data.get("updated_utc"),
            "latest": data.get("latest"),
        })

    if name == "get_series":
        rows = filter_series(data, arguments)
        return tool_result({
            "start": rows[0]["month"] if rows else arguments.get("start"),
            "end": rows[-1]["month"] if rows else arguments.get("end"),
            "count": len(rows),
            "series": rows,
        })

    if name == "get_recessions":
        return tool_result({
            "count": len(data.get("recessions", [])),
            "recessions": data.get("recessions", []),
        })

    if name == "get_signal_summary":
        rows = filter_series(data, arguments)
        counts = Counter(row["signal"] for row in rows)
        last_change = None
        for prev, cur in zip(rows, rows[1:]):
            if cur["signal"] != prev["signal"]:
                last_change = cur["month"]
        return tool_result({
            "range": {
                "start": rows[0]["month"] if rows else None,
                "end": rows[-1]["month"] if rows else None,
            },
            "count": len(rows),
            "counts_by_signal": dict(counts),
            "current_signal": rows[-1]["signal"] if rows else None,
            "last_signal_change_month": last_change,
        })

    if name == "get_class8_orders":
        limit = arguments.get("limit")
        orders = data.get("class8_orders", [])
        if limit is not None:
            if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
                raise ValueError(f"limit must be a non-negative integer, got {limit!r}")
            orders = orders[:limit]
        return tool_result({"count": len(orders), "class8_orders": orders})

    if name == "get_range_stats":
        if "start" not in arguments or "end" not in arguments:
            raise ValueError("get_range_stats requires both start and end (YYYY-MM)")
        rows = filter_series(data, arguments)
        if not rows:
            raise ValueError("no series rows in the requested range")
        trucks = [r["trucks_saar"] for r in rows if r.get("trucks_saar") is not None]
        spx_rows = [r for r in rows if r.get("sp500_close") is not None]
        spx_change_pct = None
        if len(spx_rows) >= 2 and spx_rows[0]["sp500_close"]:
            spx_change_pct = round(
                (spx_rows[-1]["sp500_close"] / spx_rows[0]["sp500_close"] - 1) * 100, 2
            )
        return tool_result({
            "range": {"start": rows[0]["month"], "end": rows[-1]["month"]},
            "months": len(rows),
            "trucks_saar": {
                "first": rows[0]["trucks_saar"],
                "last": rows[-1]["trucks_saar"],
                "min": min(trucks) if trucks else None,
                "max": max(trucks) if trucks else None,
            },
            "spx": {
                "first_month": spx_rows[0]["month"] if spx_rows else None,
                "first": spx_rows[0]["sp500_close"] if spx_rows else None,
                "last_month": spx_rows[-1]["month"] if spx_rows else None,
                "last": spx_rows[-1]["sp500_close"] if spx_rows else None,
                "change_pct": spx_change_pct,
                "covered_months": len(spx_rows),
            },
            "recession_months": sum(r.get("recession", 0) for r in rows),
            "counts_by_signal": dict(Counter(r["signal"] for r in rows)),
        })

    raise ValueError(f"unknown tool: {name}")


TOOLS = [
    {
        "name": "get_latest_metrics",
        "description": "Latest observation from data/tracker.json: trucks SAAR (millions), YoY %, 12M drawdown, signal, S&P 500 level/YoY, recession flag, and sync timestamp.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_series",
        "description": "Monthly tracker series (trucks, YoY, 3M change, drawdown, signal, S&P 500, recession flag). Optionally bounded by start/end months (YYYY-MM, inclusive); defaults to the full 1967-01..latest range.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "First month, YYYY-MM"},
                "end": {"type": "string", "description": "Last month, YYYY-MM"},
            },
        },
    },
    {
        "name": "get_recessions",
        "description": "NBER recession ranges [start_month, end_month] (YYYY-MM) intersecting the series.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_signal_summary",
        "description": "Count of months by signal (Expanding / Growth Slowing / Recession Warning) over an optional start/end range, plus the current signal and month of its last change.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "First month, YYYY-MM"},
                "end": {"type": "string", "description": "Last month, YYYY-MM"},
            },
        },
    },
    {
        "name": "get_class8_orders",
        "description": "Manual ACT Research / FTR Class 8 net orders log, newest first. Optional limit caps the number of records returned.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Max records to return", "minimum": 0},
            },
        },
    },
    {
        "name": "get_range_stats",
        "description": "Aggregate stats over a required start..end month range (YYYY-MM): trucks SAAR first/last/min/max, S&P 500 first/last/change %, recession-month count, and signal counts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "First month, YYYY-MM"},
                "end": {"type": "string", "description": "Last month, YYYY-MM"},
            },
            "required": ["start", "end"],
        },
    },
]

RESOURCES = [
    {"uri": "tracker://latest", "name": "Latest metrics", "description": "Latest tracker observation and sync timestamp.", "mimeType": "application/json"},
    {"uri": "tracker://recessions", "name": "NBER recession ranges", "description": "Recession [start, end] month ranges.", "mimeType": "application/json"},
    {"uri": "tracker://class8-orders", "name": "Class 8 orders log", "description": "ACT/FTR Class 8 orders, newest first.", "mimeType": "application/json"},
    {"uri": "tracker://metadata", "name": "Dataset metadata", "description": "Coverage, counts, and provenance of data/tracker.json.", "mimeType": "application/json"},
]


def read_resource(uri):
    data = load_tracker()
    if uri == "tracker://latest":
        payload = {"updated_utc": data.get("updated_utc"), "latest": data.get("latest")}
    elif uri == "tracker://recessions":
        payload = {"count": len(data.get("recessions", [])), "recessions": data.get("recessions", [])}
    elif uri == "tracker://class8-orders":
        payload = {"count": len(data.get("class8_orders", [])), "class8_orders": data.get("class8_orders", [])}
    elif uri == "tracker://metadata":
        series = data.get("series", [])
        payload = {
            "updated_utc": data.get("updated_utc"),
            "series_count": len(series),
            "first_month": series[0]["month"] if series else None,
            "last_month": series[-1]["month"] if series else None,
            "spx_covered_months": sum(1 for r in series if r.get("sp500_close") is not None),
            "recession_range_count": len(data.get("recessions", [])),
            "class8_record_count": len(data.get("class8_orders", [])),
            "sources": {
                "trucks": "FRED HTRUCKSSAAR (SAAR, millions of units)",
                "recessions": "FRED USREC (NBER)",
                "spx": "Shiller S&P Composite monthly averages via datasets/s-and-p-500; Stooq ^SPX fills unpublished months",
                "class8": "data/class8_orders.json (ACT Research / FTR, manual)",
            },
        }
    else:
        raise ValueError(f"unknown resource: {uri}")
    return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(payload, indent=2)}]}


def handle(message):
    """Return a JSON-RPC response dict, or None for notifications."""
    method = message.get("method", "")
    msg_id = message.get("id")
    params = message.get("params") or {}

    def result(payload):
        return {"jsonrpc": "2.0", "id": msg_id, "result": payload}

    def error(code, text):
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": text}}

    if msg_id is None:  # notification (e.g. notifications/initialized)
        return None

    if method == "initialize":
        requested = params.get("protocolVersion", "")
        version = requested if requested in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
        return result({
            "protocolVersion": version,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
            },
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
    if method == "ping":
        return result({})
    if method == "tools/list":
        return result({"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name", "")
        try:
            return result(call_tool(name, params.get("arguments") or {}))
        except FileNotFoundError:
            return result(tool_result({"error": f"tracker data not found at {TRACKER_PATH}; run scripts/update_data.py first"}, is_error=True))
        except Exception as exc:
            known = any(tool["name"] == name for tool in TOOLS)
            if not known:
                return error(-32602, str(exc))
            return result(tool_result({"error": str(exc)}, is_error=True))
    if method == "resources/list":
        return result({"resources": RESOURCES})
    if method == "resources/read":
        try:
            return result(read_resource(params.get("uri", "")))
        except FileNotFoundError:
            return error(-32000, f"tracker data not found at {TRACKER_PATH}")
        except Exception as exc:
            return error(-32002, str(exc))
    if method == "prompts/list":
        return result({"prompts": []})
    return error(-32601, f"method not found: {method}")


def main():
    log(f"{SERVER_NAME} {SERVER_VERSION} serving {TRACKER_PATH} over stdio")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"parse error: {exc}"}}
            print(json.dumps(response), flush=True)
            continue
        try:
            response = handle(message)
        except Exception as exc:  # never die on a single bad request
            log(f"internal error handling {message.get('method')}: {exc!r}")
            response = {"jsonrpc": "2.0", "id": message.get("id"), "error": {"code": -32603, "message": "internal error"}}
        if response is not None:
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()
