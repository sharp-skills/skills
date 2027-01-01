#!/usr/bin/env python3
"""Build a tool-call-validator schema (tools.json) from a real MCP tool list.

The validator checks proposed calls against an allowlist of tools and their
required arguments. Hand-writing that allowlist is the weak link: miss a tool
and legitimate calls are blocked; get a required-arg wrong and the check is
theater. But you don't have to write it — an MCP server already publishes the
list (`tools/list`), with each tool's input schema. This extractor turns that
real, authoritative list into the validator's schema, so the allowlist comes
from the server, not from your memory of it.

What it maps:
  * tool name                       -> allowlist key
  * inputSchema.required            -> required args
It deliberately does NOT guess `destructive`. Destructiveness is a policy
decision (a `bash` tool is destructive by what it is told to run, not by name),
so the extractor emits a `_needs_review` list of side-effecting-sounding tools
for a human to annotate — it never marks one destructive on its own. The list
comes from name hints only: a tool that is not on it may still be destructive. Guessing here is
the exact failure the validator exists to prevent.

  python3 extract_tools.py mcp-tools.json                 # -> tools.json on stdout
  python3 extract_tools.py mcp-tools.json --out tools.json

Accepts either a raw `tools/list` result (`{"tools": [...]}`) or a full JSON-RPC
envelope (`{"result": {"tools": [...]}}`).

Of each tool it reads `name` and the `required` list of its input schema, nothing else. Two tools
with one name are bad input, and so is a tool that carries both `inputSchema` and `input_schema`
unless the two are the same JSON (key order aside; `1` and `1.0`, `true` and `1` count as
different): no schema is written. Names are compared as written (`Read` and `read` are two tools).

Exit codes: 0 = schema written, 2 = bad input. Stdlib only, offline.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import strict_read as S

# The list is the server's and carries much more than is used here (open records). Two forms:
# a full JSON-RPC envelope {"result": {"tools": [...]}} or the raw result {"tools": [...]}.
INPUT = S.record(optional={"required": S.list_of(S.line)}, open=True)
TOOLS = S.record({"tools": S.list_of(S.record({"name": S.line}, {"inputSchema": INPUT, "input_schema": INPUT}, open=True), 1)},
                 open=True)
MCP = S.one_of(S.record({"result": TOOLS}, open=True), TOOLS)

# A general executor is destructive by its ARGUMENT, not its name (`bash` running
# `rm`), so it needs destructive_patterns — or the destructive flag, where one
# command the patterns miss would be costly. Kept a separate bucket so the
# hint for the most dangerous tool class is specific, not silent.
GENERAL_EXECUTOR = re.compile(r"^(bash|sh|shell|zsh|cmd|powershell|pwsh|exec|eval|run_?command|system)$", re.I)

# Other name substrings that *suggest* a side effect — flagged for review, never auto-marked.
SIDE_EFFECT_HINT = re.compile(
    r"write|delete|remove|drop|truncate|exec|run|post|put|patch|create|update|"
    r"send|deploy|push|kill|reset|format", re.I)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mcp", help="MCP tools/list JSON (raw result or JSON-RPC envelope)")
    ap.add_argument("--out", help="write the schema here (default: stdout)")
    args = ap.parse_args()

    doc = S.json_file(args.mcp, MCP)
    tools = doc["result"]["tools"] if "result" in doc else doc["tools"]

    schema: dict[str, dict] = {}
    executors: list[str] = []
    side_effecting: list[str] = []
    for n, t in enumerate(tools, 1):
        name = t["name"]
        if name in schema:
            raise S.Damaged(f"{args.mcp}: tools: item {n}: a second tool is named {name!r} — "
                            f"one entry cannot stand for both, so no schema is written")
        given = [t[key] for key in ("inputSchema", "input_schema") if key in t]
        if len({json.dumps(one, sort_keys=True) for one in given}) > 1:     # as written: true is not 1
            raise S.Damaged(f"{args.mcp}: tools: item {n} ({name}): inputSchema and input_schema differ — "
                            f"which one holds is not known, so no schema is written")
        schema[name] = {"required": given[0].get("required", []) if given else []}
        if GENERAL_EXECUTOR.match(name):
            executors.append(name)          # dangerous by argument -> destructive_patterns
        elif SIDE_EFFECT_HINT.search(name):
            side_effecting.append(name)      # dangerous by identity -> destructive: true

    out: dict = {"tools": schema}
    review: dict = {}
    if executors:
        review["general_executors"] = {
            "note": ("these run arbitrary commands — destructive by ARGUMENT, not "
                     "name (e.g. bash running 'rm'). Add 'destructive_patterns' to each; "
                     "the validator tries them on each text in the arguments. Patterns "
                     "catch the forms listed and nothing else: where one miss is costly, "
                     "mark the tool 'destructive': true instead, or sandbox it."),
            "tools": sorted(executors),
        }
    if side_effecting:
        review["side_effecting"] = {
            "note": ("these tool names suggest a side effect; a human must mark "
                     "each 'destructive': true — the extractor never guesses."),
            "tools": sorted(side_effecting),
        }
    if review:
        out["_needs_review"] = review

    text = json.dumps(out, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        flagged = len(executors) + len(side_effecting)
        print(f"wrote {len(schema)} tool(s) -> {args.out}"
              + (f"; {flagged} flagged for destructive-review "
                 f"({len(executors)} executor, {len(side_effecting)} side-effecting)" if flagged else ""),
              file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    S.run(main)
