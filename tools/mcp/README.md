# Project MCP server

One address for questions: the agent asks the project instead of answering from memory.

The server exposes **resources** (documents with an id and a version) and **tools** (actions).
Standard library Python only, no network, no keys.

## Resources — `resources/read`

The reglament in force — `reglament://REG-QUEUE-2` (the edition is picked by `status: active`, not
by number). OpenSpec specs — `spec://windows`, `spec://booking`, `spec://attendance`. The contract —
`contract://openapi`, versioned from `info.version`. The repository rules for agents —
`agents://AGENTS.md`, the project skill «how to change a booking rule» — `skill://rule-change`, and
the approved product decisions — `owner-decisions://product` (D-NN; they do not automatically amend
the reglament).

## Tools — `tools/call`

`search_reglament` finds a reglament clause or a help article for a question; `tools/support/retrieve.py`
does the work — BM25 with an applicability filter. `task_context` finds reglament clauses and owner
decisions quoted in an issue text; `tools/ai/context.py` does it (`cited_points`, `cited_decisions`
and their excerpt helpers). `check_refs` runs
the reglament → specs → contract trace from `tools/check_refs.py`.

The server computes nothing of its own: the rules are not duplicated, it only exposes what the
repository already has. That is why an answer through MCP matches both the support bot and CI.

## Running

```sh
python3 tools/mcp/selftest.py     # a single run without an MCP client: initialize → resources → tools
python3 tools/mcp/server.py       # the server itself: JSON-RPC 2.0 over stdio, one message per line
```

Wiring is the `.mcp.json` file at the repository root: any MCP client (Claude Code, an IDE, a chat)
takes the single entry `python3 tools/mcp/server.py` from there.

## Things to try by hand

- `resources/read {"uri": "spec://windows"}` — what the server hands an agent about windows and slots.
- `tools/call {"name": "search_reglament", "arguments": {"query": "book at least 2 hours before the slot"}}`
  — the search returns clause `REG-QUEUE-2 §3.4`, not a paraphrase in its own words.
- `tools/call {"name": "task_context", "arguments": {"issue_text": "Booking right — §3.3–3.5, D-21"}}`
  — only the quoted clauses and decisions make it into the context.
- `resources/read {"uri": "reglament://REG-QUEUE-3"}` — the draft is not served: that is an error
  `unknown edition: reglament://REG-QUEUE-3 (the one in force is REG-QUEUE-2)`.
