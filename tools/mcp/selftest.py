#!/usr/bin/env python3
"""A single run of the MCP server without an MCP client.

    python3 tools/mcp/selftest.py

Starts server.py as a separate process and walks the same path as a client:
initialize → resources/list → resources/read → tools/list → tools/call.
Prints a short report and returns 1 if the server answered otherwise than expected.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).with_name("server.py")


def call(proc: subprocess.Popen, msg: dict) -> dict | None:
    proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    return json.loads(line) if line else None


def main() -> int:
    proc = subprocess.Popen([sys.executable, str(SERVER)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True, encoding="utf-8")
    bad = 0

    init = call(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "selftest", "version": "1"}}})
    info = init["result"]["serverInfo"]
    print(f"initialize: server={info['name']} version={info['version']} "
          f"protocol={init['result']['protocolVersion']}")

    res = call(proc, {"jsonrpc": "2.0", "id": 2, "method": "resources/list"})["result"]["resources"]
    print(f"resources/list: {len(res)}")
    for r in res:
        print(f"  - {r['uri']:<22} {r['name']}")

    uri = "contract://openapi"
    read = call(proc, {"jsonrpc": "2.0", "id": 3, "method": "resources/read",
                       "params": {"uri": uri}})
    text = read["result"]["contents"][0]["text"]
    print(f"resources/read {uri}: {len(text)} chars")
    bad += 0 if len(text) > 1000 else 1

    uri = "owner-decisions://product"
    read = call(proc, {"jsonrpc": "2.0", "id": 4, "method": "resources/read",
                       "params": {"uri": uri}})
    decisions = read["result"]["contents"][0]["text"]
    print(f"resources/read {uri}: {len(decisions)} chars")
    bad += 0 if "D-21." in decisions else 1

    tools = call(proc, {"jsonrpc": "2.0", "id": 5, "method": "tools/list"})["result"]["tools"]
    print(f"tools/list: {', '.join(t['name'] for t in tools)}")

    for i, (name, args) in enumerate([
        ("search_reglament", {"query": "book at least 2 hours before the slot starts"}),
        ("task_context", {"issue_text": "Booking right — §3.3–3.5, as in the Slot.bookable flag."}),
        ("check_refs", {}),
    ], start=6):
        ans = call(proc, {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                          "params": {"name": name, "arguments": args}})
        if "result" not in ans:
            print(f"tools/call {name}: ERROR {ans.get('error')}")
            bad += 1
            continue
        out = ans["result"]["content"][0]["text"]
        bad += 1 if ans["result"].get("isError") else 0
        print(f"tools/call {name}: {len(out)} chars")
        print("  " + out.strip().splitlines()[0][:110])

    unknown = call(proc, {"jsonrpc": "2.0", "id": 10, "method": "resources/read",
                          "params": {"uri": "reglament://REG-QUEUE-3"}})
    print(f"resources/read reglament://REG-QUEUE-3: error {unknown['error']['code']} — "
          f"{unknown['error']['message']}")
    bad += 0 if "error" in unknown else 1

    proc.stdin.close()
    proc.wait(timeout=5)
    print("result:", "OK" if bad == 0 else f"problems: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
