#!/usr/bin/env python3
"""MCP server of the Sdacha Queue project: one address for questions.

Resources — documents with an id and a version: the reglament in force, OpenSpec specs,
the OpenAPI contract, AGENTS.md and the project skill.
Tools — actions: a reglament search (the same BM25 as support uses), the reglament clauses
quoted in an issue text, and the check_refs trace.

The server computes nothing of its own: it exposes what the repository already has.
Standard library only; works offline, without keys.

Transport — stdio: one JSON-RPC 2.0 message per line.

    python3 tools/mcp/server.py       # the server: reads stdin, writes stdout
    python3 tools/mcp/selftest.py     # a single run without an MCP client
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools" / "support"))
sys.path.insert(0, str(ROOT / "tools" / "ai"))
from tools.reglament import active_path  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SPECS_DIR = ROOT / "openspec" / "specs"
CONTRACT = ROOT / "api" / "openapi.yaml"
AGENTS = ROOT / "AGENTS.md"
SKILL = ROOT / ".skills" / "rule-change" / "SKILL.md"
OWNER_DECISIONS = ROOT / "docs" / "product" / "owner-decisions.md"


def contract_version() -> str:
    m = re.search(r"^  version:\s*(\S+)", CONTRACT.read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else "—"


def active_reglament() -> Path:
    return active_path()


def _key_error(e: KeyError) -> str:
    """KeyError text without quotes: str(KeyError("x")) gives «'x'»."""
    return str(e.args[0]) if e.args else "unknown resource"


def resources() -> list[dict]:
    reg = active_reglament()
    out = [{
        "uri": f"reglament://{reg.stem}",
        "name": f"Reglament {reg.stem} (edition in force)",
        "description": "The course norm: §N.M clauses that the specs and the contract reference",
        "mimeType": "text/markdown",
    }]
    for spec in sorted(SPECS_DIR.glob("*/spec.md")):
        out.append({
            "uri": f"spec://{spec.parent.name}",
            "name": f"OpenSpec specification «{spec.parent.name}»",
            "description": "Requirements and «Given / When / Then» scenarios",
            "mimeType": "text/markdown",
        })
    out.append({
        "uri": "contract://openapi",
        "name": f"OpenAPI contract {contract_version()}",
        "description": "api/openapi.yaml — the single source of the request and response shape",
        "mimeType": "application/yaml",
    })
    if AGENTS.exists():
        out.append({
            "uri": "agents://AGENTS.md",
            "name": "Repository rules for agents",
            "description": "Sources of truth, change rules, checks",
            "mimeType": "text/markdown",
        })
    if SKILL.exists():
        out.append({
            "uri": "skill://rule-change",
            "name": "Project skill rule-change",
            "description": "How to change a booking or cancellation rule: input, what to change, checks",
            "mimeType": "text/markdown",
        })
    if OWNER_DECISIONS.exists():
        out.append({
            "uri": "owner-decisions://product",
            "name": "Product owner decisions (D-NN)",
            "description": "Approved product decisions; these do not automatically amend the reglament",
            "mimeType": "text/markdown",
        })
    return out


def read_resource(uri: str) -> tuple[str, str]:
    scheme, _, rest = uri.partition("://")
    if scheme == "reglament":
        reg = active_reglament()
        if rest != reg.stem:
            raise KeyError(f"unknown edition: {uri} (the one in force is {reg.stem})")
        return reg.read_text(encoding="utf-8"), "text/markdown"
    if scheme == "spec":
        p = SPECS_DIR / rest / "spec.md"
        if not p.exists():
            raise KeyError(f"no such specification: {uri}")
        return p.read_text(encoding="utf-8"), "text/markdown"
    if uri == "contract://openapi":
        return CONTRACT.read_text(encoding="utf-8"), "application/yaml"
    if uri == "agents://AGENTS.md" and AGENTS.exists():
        return AGENTS.read_text(encoding="utf-8"), "text/markdown"
    if uri == "skill://rule-change" and SKILL.exists():
        return SKILL.read_text(encoding="utf-8"), "text/markdown"
    if uri == "owner-decisions://product" and OWNER_DECISIONS.exists():
        return OWNER_DECISIONS.read_text(encoding="utf-8"), "text/markdown"
    raise KeyError(f"unknown resource: {uri}")


TOOLS = [
    {
        "name": "search_reglament",
        "description": "Find reglament clauses and help articles for a question: the same BM25 "
                       "as support uses, with an edition applicability filter.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The question in words"},
                "k": {"type": "integer", "description": "How many passages to return (3 by default)"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "task_context",
        "description": "The reglament clauses an issue text references: quoted ones only, "
                       "not the whole reglament.",
        "inputSchema": {
            "type": "object",
            "properties": {"issue_text": {"type": "string", "description": "The whole issue text"}},
            "required": ["issue_text"],
        },
    },
    {
        "name": "check_refs",
        "description": "Trace reglament → specs → contract: runs tools/check_refs.py.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def call_tool(name: str, args: dict) -> str:
    if name == "search_reglament":
        from retrieve import Retriever  # tools/support/retrieve.py

        query = str(args.get("query", "")).strip()
        if not query:
            return "Empty question: pass the text of the question."
        result = Retriever().search(query, k=int(args.get("k", 3)))
        if result.refused or not result.hits:
            return ("No source: the reglament and the help pages have no answer — "
                    "the question goes to the lecturer.")
        return "\n\n".join(f"[{h.chunk.cid}] {h.chunk.meta}\n{h.chunk.text}" for h in result.hits)

    if name == "task_context":
        import context as ai_context  # tools/ai/context.py

        text = str(args.get("issue_text", ""))
        points = ai_context.cited_points(text)
        decisions = ai_context.cited_decisions(text)
        if not points and not decisions:
            return "The text has no §N.M or D-NN references: name a reglament clause or owner decision."
        excerpts = []
        if points:
            excerpts.append(ai_context.reg_excerpt(points))
        if decisions:
            excerpts.append(ai_context.decision_excerpt(decisions))
        return "\n\n".join(excerpts)

    if name == "check_refs":
        proc = subprocess.run([sys.executable, str(ROOT / "tools" / "check_refs.py")],
                              cwd=ROOT, capture_output=True, text=True, check=False)
        return (proc.stdout + proc.stderr).strip() or f"exit code {proc.returncode}"

    raise KeyError(f"unknown tool: {name}")


def ok(mid, result) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def fail(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def handle(msg: dict) -> dict | None:
    method = msg.get("method")
    mid = msg.get("id")
    params = msg.get("params") or {}

    if msg.get("jsonrpc") != "2.0":
        return fail(mid, -32600, "JSON-RPC 2.0 expected")

    if method == "initialize":
        return ok(mid, {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
            "capabilities": {"resources": {"listChanged": False}, "tools": {"listChanged": False}},
            "serverInfo": {"name": "sdacha-queue", "version": contract_version()},
        })
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return ok(mid, {})
    if method == "resources/list":
        return ok(mid, {"resources": resources()})
    if method == "resources/read":
        uri = params.get("uri", "")
        try:
            text, mime = read_resource(uri)
        except KeyError as e:
            return fail(mid, -32602, _key_error(e))
        return ok(mid, {"contents": [{"uri": uri, "mimeType": mime, "text": text}]})
    if method == "tools/list":
        return ok(mid, {"tools": TOOLS})
    if method == "tools/call":
        try:
            text = call_tool(params.get("name", ""), params.get("arguments") or {})
        except KeyError as e:
            return fail(mid, -32602, _key_error(e))
        except Exception as e:  # a tool error is a tool answer, not a server failure
            return ok(mid, {"content": [{"type": "text", "text": f"Tool error: {e}"}],
                            "isError": True})
        return ok(mid, {"content": [{"type": "text", "text": text}], "isError": False})
    if mid is None:  # an unknown notification is skipped silently
        return None
    return fail(mid, -32601, f"unknown method: {method}")


def write(msg: dict) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            write(fail(None, -32700, f"not JSON: {e}"))
            continue
        if not isinstance(msg, dict):
            write(fail(None, -32600, "a JSON-RPC 2.0 object expected, not a list or a value"))
            continue
        resp = handle(msg)
        if resp is not None:
            write(resp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
