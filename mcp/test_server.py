#!/usr/bin/env python3
"""Stdio smoke tests for the tracker MCP server (stdlib unittest)."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER = REPO_ROOT / "mcp" / "server.py"
TRACKER = REPO_ROOT / "data" / "tracker.json"


class McpServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tracker = json.loads(TRACKER.read_text(encoding="utf-8"))
        cls.proc = subprocess.Popen(
            [sys.executable, str(SERVER)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )
        cls.next_id = 0

    @classmethod
    def tearDownClass(cls):
        cls.proc.stdin.close()
        cls.proc.wait(timeout=10)

    def send(self, method, params=None, is_notification=False):
        self.next_id += 1
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not is_notification:
            msg["id"] = self.next_id
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        if is_notification:
            return None
        line = self.proc.stdout.readline()
        self.assertTrue(line, f"no response for {method}")
        return json.loads(line)

    def call_tool(self, name, arguments=None):
        resp = self.send("tools/call", {"name": name, "arguments": arguments or {}})
        self.assertIn("result", resp, resp)
        return resp["result"]

    def tool_json(self, result):
        self.assertFalse(result["isError"], result)
        return json.loads(result["content"][0]["text"])

    def test_initialize_and_tools_list(self):
        resp = self.send("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        })
        self.assertEqual(resp["result"]["serverInfo"]["name"], "heavy-truck-tracker-mcp")
        self.send("notifications/initialized", is_notification=True)
        tools = self.send("tools/list")["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertEqual(names, {
            "get_latest_metrics", "get_series", "get_recessions",
            "get_signal_summary", "get_class8_orders", "get_range_stats",
        })

    def test_latest_metrics(self):
        data = self.tool_json(self.call_tool("get_latest_metrics"))
        self.assertEqual(data["latest"], self.tracker["latest"])

    def test_series_range(self):
        data = self.tool_json(self.call_tool("get_series", {"start": "1967-01", "end": "1967-12"}))
        self.assertEqual(data["count"], 12)
        self.assertEqual(data["series"][0]["month"], "1967-01")
        self.assertEqual(data["series"][-1]["month"], "1967-12")
        self.assertIsNotNone(data["series"][0]["sp500_close"])

    def test_recessions_and_class8(self):
        rec = self.tool_json(self.call_tool("get_recessions"))
        self.assertEqual(rec["count"], len(self.tracker["recessions"]))
        orders = self.tool_json(self.call_tool("get_class8_orders"))
        self.assertEqual(orders["class8_orders"], self.tracker["class8_orders"])
        self.assertTrue(all(
            a["month"] > b["month"]
            for a, b in zip(orders["class8_orders"], orders["class8_orders"][1:])
        ))

    def test_range_stats_great_recession(self):
        data = self.tool_json(self.call_tool("get_range_stats", {"start": "2008-01", "end": "2009-12"}))
        self.assertEqual(data["months"], 24)
        self.assertGreater(data["recession_months"], 0)
        self.assertEqual(data["spx"]["covered_months"], 24)

    def test_bad_input_is_tool_error(self):
        result = self.call_tool("get_series", {"start": "1967-13"})
        self.assertTrue(result["isError"])

    def test_unknown_tool_is_rpc_error(self):
        resp = self.send("tools/call", {"name": "nope", "arguments": {}})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_resources(self):
        listed = self.send("resources/list")["result"]["resources"]
        uris = {r["uri"] for r in listed}
        self.assertIn("tracker://metadata", uris)
        resp = self.send("resources/read", {"uri": "tracker://metadata"})
        meta = json.loads(resp["result"]["contents"][0]["text"])
        self.assertEqual(meta["series_count"], len(self.tracker["series"]))
        self.assertEqual(meta["spx_covered_months"], len(self.tracker["series"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
