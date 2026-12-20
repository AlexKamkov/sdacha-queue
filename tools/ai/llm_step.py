#!/usr/bin/env python3
"""One CI AI step: prompt + context → OpenAI-compatible model → JSON by schema → Markdown.

Rules of the step (see docs/process/WORKFLOW.md):
* Any OpenAI-compatible provider: OPENAI_BASE_URL, OPENAI_API_KEY, AI_MODEL.
* No key — the step is skipped with exit code 0 and an honest line in the output.
* A provider error (429, 5xx, timeout) does not fail CI: the reason is visible in the output.
* The model's answer is data, not commands. It must pass the JSON schema; an invalid answer
  is rejected and not published. A finding without a quote as evidence is dropped.
* Every call is stored as an artifact: input, answer, tokens, status.

Run:
  python3 tools/ai/llm_step.py --task review --context ctx.md --out out.md --artifacts .ai/review
Standard library Python only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
TASKS = {
    "review": ("prompts/review.md", "schemas/review.json", "render_review"),
    "docs-drift": ("prompts/docs_drift.md", "schemas/docs_drift.json", "render_findings"),
    "release-notes": ("prompts/release_notes.md", "schemas/release_notes.json", "render_release"),
    "triage": ("prompts/triage.md", "schemas/triage.json", "render_triage"),
}
MAX_CONTEXT_CHARS = int(os.environ.get("AI_MAX_CONTEXT_CHARS", "120000"))
MARKER = {
    "review": "<!-- ai-step:review -->",
    "docs-drift": "<!-- ai-step:docs-drift -->",
    "release-notes": "<!-- ai-step:release-notes -->",
    "triage": "<!-- ai-step:triage -->",
}


# ---------------------------------------------------------------- JSON Schema (subset)
SUPPORTED = {
    "type", "required", "properties", "additionalProperties", "enum", "items",
    "minItems", "maxItems", "minLength", "maxLength",
}


def validate(value, schema, path="$"):
    """Validation against a subset of JSON Schema: type, required, properties,
    additionalProperties=false, enum, items, minItems/maxItems, minLength/maxLength.

    An unknown keyword is an error, not silence: a silently skipped `pattern` or
    `oneOf` creates the illusion of a check that does not exist.
    """
    unknown = sorted(set(schema) - SUPPORTED)
    if unknown:
        raise ValueError(f"{path}: the validator does not know these JSON Schema keywords: {', '.join(unknown)}")
    errors = []
    t = schema.get("type")
    types = t if isinstance(t, list) else [t] if t else []
    pytypes = {
        "object": dict, "array": list, "string": str, "boolean": bool,
        "integer": int, "number": (int, float), "null": type(None),
    }
    if types and not any(
        isinstance(value, pytypes[x]) and not (x in ("integer", "number") and isinstance(value, bool))
        for x in types
    ):
        return [f"{path}: expected type {t}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value {value!r} is not from {schema['enum']}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: string is shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: string is longer than {schema['maxLength']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: fewer items than {schema['minItems']}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: more items than {schema['maxItems']}")
        for i, item in enumerate(value):
            errors += validate(item, schema.get("items", {}), f"{path}[{i}]")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing required field {key!r}")
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in props:
                    errors.append(f"{path}: unexpected field {key!r}")
        for key, sub in props.items():
            if key in value:
                errors += validate(value[key], sub, f"{path}.{key}")
    return errors


# ---------------------------------------------------------------- provider
def call_provider(messages, model, base_url, api_key, timeout=180, schema=None):
    body = {"model": model, "messages": messages, "response_format": {"type": "json_object"}}
    if schema is not None:  # AI_STRUCTURED=1: the provider enforces the answer shape (Ollama, OpenAI)
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "answer", "schema": schema, "strict": False}}
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            status = r.status
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code, "error": e.read().decode("utf-8", "replace")[:2000],
                "seconds": round(time.time() - t0, 1)}
    except Exception as e:  # network, timeout
        return {"ok": False, "status": None, "error": repr(e), "seconds": round(time.time() - t0, 1)}
    try:
        data = json.loads(raw)
        text = data["choices"][0]["message"]["content"]
    except Exception:
        return {"ok": False, "status": status, "error": f"answer is not in the Chat Completions format: {raw[:500]}",
                "seconds": round(time.time() - t0, 1)}
    return {"ok": True, "status": status, "text": text, "usage": data.get("usage", {}),
            "model": data.get("model", model), "seconds": round(time.time() - t0, 1)}


# ---------------------------------------------------------------- rendering
def _who(meta):
    return f"_AI step `{meta['task']}` · model `{meta['model']}` · a draft for a human, not a decision._"


def render_review(d, meta):
    icon = {"ok": "No findings blocking the merge",
            "changes_requested": "There are findings worth fixing before the merge",
            "needs_human": "A human decision is needed"}[d["verdict"]]
    out = [MARKER["review"], f"### AI review: {icon}", "", _who(meta), "", d["summary"], ""]
    if d["findings"]:
        out.append("#### Findings")
        for i, f in enumerate(d["findings"], 1):
            where = f"`{f['file']}`" + (f":{f['line']}" if f.get("line") else "")
            out += [
                "",
                f"**{i}. {f['severity']} — {where}**",
                f"Problem: {f['problem']}",
                f"Evidence: «{f['evidence']}»",
                f"Basis: {f['basis']}",
            ]
            if f.get("suggestion"):
                out.append(f"Suggestion: {f['suggestion']}")
        out.append("")
    if d.get("not_checked"):
        out += ["**Not checked:** " + "; ".join(d["not_checked"]), ""]
    return "\n".join(out)


def render_findings(d, meta):
    out = [MARKER["docs-drift"], "### Documentation discrepancies (AI part)", "", _who(meta), "", d["summary"], ""]
    for f in d["findings"]:
        out.append(f"- **{f['file']}** — {f['problem']} Quote: «{f['evidence']}». Source: {f['basis']}.")
    return "\n".join(out) + "\n"


def render_release(d, meta):
    out = [MARKER["release-notes"], f"## {d['title']}", "", d["intro"], ""]
    for sec in d["sections"]:
        out.append(f"### {sec['heading']}")
        out += [f"- {item}" for item in sec["items"]]
        out.append("")
    if d.get("known_limitations"):
        out += ["### Known limitations", *[f"- {x}" for x in d["known_limitations"]], ""]
    out += ["---", _who(meta)]
    return "\n".join(out) + "\n"


def render_triage(d, meta):
    out = [MARKER["triage"], "### Clarifying questions (AI draft)", "", _who(meta), ""]
    out += [f"{i}. {q}" for i, q in enumerate(d["questions"], 1)]
    if d.get("regulation_refs"):
        out += ["", "Related reglament clauses: " + ", ".join(d["regulation_refs"])]
    if d.get("decision_refs"):
        out += ["Related owner decisions: " + ", ".join(d["decision_refs"])]
    return "\n".join(out) + "\n"


def _norm(s: str) -> str:
    return " ".join(s.replace('\\"', '"').split())


def drop_unsupported(d, task, context):
    """A finding without a quote, or with a quote absent from the input, is not published.

    This is a rule of the code, not a request to the model: an invented "quote" is cut off by
    comparison with the context (whitespace is normalised, leading +/- of the diff ignored)."""
    if task not in ("review", "docs-drift"):
        return d, 0
    haystack = _norm("\n".join(line[1:] if line[:1] in "+-" else line for line in context.splitlines()))
    haystack_raw = _norm(context)

    def supported(f):
        ev = f.get("evidence", "")
        if not ev.strip():
            return False
        lines = [_norm(x) for x in ev.splitlines() if x.strip()]
        return all(x in haystack or x in haystack_raw for x in lines)

    kept = [f for f in d["findings"] if supported(f)]
    dropped = len(d["findings"]) - len(kept)
    d = {**d, "findings": kept}
    if dropped and not kept and d.get("verdict") == "changes_requested":
        # the verdict rested only on unconfirmed findings — a human decides
        d["verdict"] = "needs_human"
    return d, dropped


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True, choices=sorted(TASKS))
    ap.add_argument("--context", required=True, help="context file (assembled by tools/ai/context.py)")
    ap.add_argument("--out", required=True, help="Markdown for a comment, a release or a summary")
    ap.add_argument("--artifacts", required=True, help="directory for the input, the answer and the status")
    ap.add_argument("--response", help="a ready JSON answer (replay or manual run); the provider is not called")
    ap.add_argument("--responder", default=None, help="who ran the step with --response")
    args = ap.parse_args()

    prompt_rel, schema_rel, renderer = TASKS[args.task]
    prompt = (HERE / prompt_rel).read_text(encoding="utf-8")
    schema = json.loads((HERE / schema_rel).read_text(encoding="utf-8"))
    context = pathlib.Path(args.context).read_text(encoding="utf-8")
    truncated = len(context) > MAX_CONTEXT_CHARS
    if truncated:
        context = context[:MAX_CONTEXT_CHARS] + "\n\n[CONTEXT TRUNCATED: AI_MAX_CONTEXT_CHARS exceeded]\n"

    art = pathlib.Path(args.artifacts)
    art.mkdir(parents=True, exist_ok=True)
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": context}]
    (art / "request.json").write_text(json.dumps({"messages": messages}, ensure_ascii=False, indent=1), "utf-8")
    model = os.environ.get("AI_MODEL", "gpt-5.4-mini")
    status = {"task": args.task, "time": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "model": model, "context_chars": len(context), "context_truncated": truncated}
    out = pathlib.Path(args.out)

    def finish(state, text, code=0):
        status["state"] = state
        (art / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=1), "utf-8")
        out.write_text(text, encoding="utf-8")
        print(f"[ai-step {args.task}] {state}")
        sys.exit(code)

    if args.response:
        raw_text = pathlib.Path(args.response).read_text(encoding="utf-8")
        status["model"] = model = args.responder or "replay"
        status["source"] = "replay/manual"
    else:
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            finish("skipped", f"{MARKER[args.task]}\n_AI step `{args.task}` skipped: no key "
                   "(the secrets OPENAI_API_KEY, OPENAI_BASE_URL, AI_MODEL are not set). "
                   "The deterministic checks above have run._\n")
        base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        structured = os.environ.get("AI_STRUCTURED", "").strip() in ("1", "true", "yes")
        status["structured"] = structured
        res = call_provider(messages, model, base_url, api_key, timeout=int(os.environ.get("AI_TIMEOUT", "180")),
                            schema=schema if structured else None)
        status.update({k: res.get(k) for k in ("status", "seconds", "usage")})
        (art / "response.raw.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
        if not res["ok"]:
            reason = res["error"]
            try:  # OpenAI-compatible error: {"error": {"message", "code"}}
                err = json.loads(reason)["error"]
                reason = f"{err.get('code') or err.get('type')}: {err.get('message')}"
            except Exception:
                reason = " ".join(reason.split())
            status["error"] = reason[:300]
            finish("provider_error", f"{MARKER[args.task]}\n_AI step `{args.task}` did not run: the provider answered "
                   f"`{res['status']}` — {reason[:300]}. The deterministic checks have run; "
                   "an AI step does not block the merge._\n")
        raw_text = res["text"]
        status["model"] = model = res["model"]

    (art / "response.txt").write_text(raw_text, encoding="utf-8")
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as e:
        status["errors"] = [f"not JSON: {e}"]
        finish("rejected", f"{MARKER[args.task]}\n_AI step `{args.task}`: the model answer is not JSON — rejected, "
               "not published. The answer is saved in the artifacts._\n")
    errors = validate(data, schema)
    if errors:
        status["errors"] = errors[:20]
        finish("rejected", f"{MARKER[args.task]}\n_AI step `{args.task}`: the model answer failed the schema "
               f"`{schema_rel}` ({len(errors)} errors, first: {errors[0]}) — rejected, not published._\n")
    data, dropped = drop_unsupported(data, args.task, context)
    status["dropped_without_evidence"] = dropped
    text = globals()[renderer](data, {"task": args.task, "model": model})
    if dropped:
        text += f"\n_Findings dropped: no quote, or a quote absent from the input: {dropped}._\n"
    if truncated:
        text += (f"\n_Context truncated to {MAX_CONTEXT_CHARS} characters: the review is incomplete, "
                 "the model did not see part of the specs or the reglament._\n")
    finish("published", text)


if __name__ == "__main__":
    main()
