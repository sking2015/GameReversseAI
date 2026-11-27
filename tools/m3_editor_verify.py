"""Drive the installed RecoveryTest editor over its local MCP endpoint."""

import itertools
import json

import httpx


class Editor:
    def __init__(self, port=3000):
        self.url = f"http://127.0.0.1:{port}/mcp"
        self.client = httpx.Client(timeout=30, trust_env=False)
        self.sequence = itertools.count(1)
        self.headers = {"Accept": "application/json, text/event-stream"}

    def __enter__(self):
        self.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                "clientInfo": {"name": "local-recovery-check", "version": "1"}})
        return self

    def __exit__(self, *exc):
        self.client.close()

    def rpc(self, method, params):
        response = self.client.post(self.url, headers=self.headers, json={
            "jsonrpc": "2.0", "id": next(self.sequence), "method": method, "params": params})
        response.raise_for_status()
        if response.headers.get("Mcp-Session-Id"):
            self.headers["Mcp-Session-Id"] = response.headers["Mcp-Session-Id"]
        if "application/json" in response.headers.get("content-type", ""):
            data = response.json()
        else:
            data = next(json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: "))
        if "error" in data:
            raise ValueError(data["error"])
        return data["result"]

    def call(self, name, /, **arguments):
        result = self.rpc("tools/call", {"name": name, "arguments": arguments})
        values = []
        for item in result.get("content", []):
            if item.get("type") != "text":
                continue
            text = item["text"]
            try:
                text = json.loads(text)
            except ValueError:
                pass
            values.append(text)
        if result.get("isError") or any(isinstance(item, dict) and item.get("success") is False for item in values):
            raise ValueError(f"{name}: {values}")
        return values[0] if len(values) == 1 else values
