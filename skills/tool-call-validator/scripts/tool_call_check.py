#!/usr/bin/env python3
"""Check a batch of LLM-proposed tool calls against a tool schema, before they execute.

A model driving tools produces calls that a human never would: a destructive
command it didn't mean to run twice, a call with a placeholder path it never
filled in, the same fetch fired seven times "to be sure". This check reads a
file of proposed calls and reports four classes. It reports; it does not stop
anything by itself: the harness that runs it must refuse to dispatch on exit 1 or 2.

  1. UNKNOWN     — the tool isn't in the allowed schema (typo or hallucinated
                   tool). Never dispatch to a tool you didn't declare.
  2. ARGS        — a required argument is missing or empty (null, "", [], {},
                   or a list or object holding only those),
                   or an argument holds one of the listed placeholder forms: a
                   whole text in angle brackets (`<path>`), the words `TODO`,
                   `FIXME`, `assumed`, `xxx`, `your-...-here`, or a blank text.
                   Every text inside lists and objects, keys too, is looked at, so an
                   empty text anywhere in the arguments is reported, also where
                   it was meant. Other placeholders are not recognised, and real
                   text that uses one of these words is reported as well. A null
                   is reported only in a required argument.
  3. DESTRUCTIVE — the tool is marked `destructive`, or the call's arguments
                   match one of the tool's `destructive_patterns`, and the call
                   is not approved. Patterns are tried, ignoring case, on every
                   value in the arguments however deep (keys of objects,
                   numbers, true and false too; not null) and on all the values
                   joined by spaces, so a command given
                   in parts (["rm", "-rf", "data"]) is seen as one line.
                   A pattern list catches the forms it lists and nothing else:
                   `rm -rf` misses `rm -fr`; no list covers `find -delete`, a
                   script file, or an encoded command. Where a miss is costly,
                   mark the tool `destructive` (every call then needs approval)
                   or run it in a sandbox.
  4. REDUNDANT   — the same tool with exactly the same arguments (key order
                   aside) came earlier in the batch. A repeat that differs in
                   spacing, letter case or an extra flag is a different call to
                   this check.

Schema shape (tools.json):
  {"tools": {
     "bash":       {"required": ["command"],
                    "destructive_patterns": ["(?<![\\w-])rm(?![\\w-])", "\\bdrop\\s+table\\b"]},
     "write_file": {"required": ["path", "content"], "destructive": true},
     "read_file":  {"required": ["path"]}}}

Calls (calls.jsonl), one proposed call per line, in dispatch order:
  {"tool": "bash", "args": {"command": "rm -rf build"}, "approved": true}
`approved` is read from this file as it stands: whoever writes the file must take it from a person
or a policy, never from the model.

A call line that is not JSON, or whose `tool`, `args` or `approved` is of the wrong kind, is bad input
(exit 2): the batch cannot be judged, and must not be dispatched either way.

Exit codes: 0 = no violation found (or no calls in the file), 1 = violations, 2 = bad input.
Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

import strict_read as S

# The schema is this skill's own file: closed. `_needs_review` is what extract_tools.py adds for a person.
SCHEMA = S.record(
    {"tools": S.mapping(S.record(optional={
        "required": S.list_of(S.line), "destructive": S.flag, "destructive_patterns": S.list_of(S.pattern)}))},
    {"_needs_review": S.anything})
# One proposed call. The argument values are the model's and may be anything; the harness may add keys.
CALL = S.record(optional={"tool": S.line, "args": S.mapping(S.anything, S.document), "approved": S.flag}, open=True)

PLACEHOLDER = re.compile(r"(^<.*>$|\bTODO\b|\bFIXME\b|\bassumed\b|\bxxx\b|your-[\w-]*-here|^\s*$)", re.I)


def canon(tool: str, args: dict) -> str:
    """Order-independent identity of a call, for dedup."""
    return tool + "\x00" + json.dumps(args, sort_keys=True, ensure_ascii=False)


def leaves(value, keys: bool = True) -> list[str]:
    """Every value inside an argument as text, however deep, in order: texts, keys of objects if
    `keys`, and numbers, true and false as JSON writes them. Only null carries no text."""
    if isinstance(value, str):
        return [value]
    if value is None:
        return []
    if isinstance(value, (bool, int, float)):
        return [json.dumps(value)]
    if isinstance(value, dict):
        return [t for k, v in value.items() for t in ([k] if keys else []) + leaves(v, keys)]
    if isinstance(value, list):
        return [t for v in value for t in leaves(v, keys)]
    return []


def placeholder(value) -> bool:
    """A listed placeholder form in the argument: the value itself or any text nested in it, keys of
    objects too; a blank text included wherever it stands."""
    return any(PLACEHOLDER.search(t) for t in leaves(value))


def hollow(value) -> bool:
    """Nothing in it: null, or a list or object that holds only such things. ("" is a placeholder.)"""
    if isinstance(value, dict):
        value = list(value.values())
    return value is None or (isinstance(value, list) and all(hollow(v) for v in value))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--schema", required=True, help="allowed tools JSON: required args, destructive flag, destructive patterns")
    ap.add_argument("--calls", required=True, help="proposed calls JSONL (dispatch order)")
    args = ap.parse_args()

    tools = S.json_file(args.schema, SCHEMA)["tools"]
    if not tools:
        raise S.Damaged(f"{args.schema}: tools: is empty")
    calls = S.json_lines(args.calls, CALL)

    violations: list[str] = []
    seen: set[str] = set()
    checked = len(calls)

    for i, call in enumerate(calls, 1):
        tool = call.get("tool")
        cargs = call.get("args", {})

        # 1. unknown tool
        spec = tools.get(tool)
        if spec is None:
            violations.append(
                f"call {i}: tool {tool!r} is not in the allowed schema "
                f"(typo or hallucinated tool)")
            continue

        # 2. args: required present, no placeholders
        for req in spec.get("required", []):
            if req not in cargs:
                violations.append(f"call {i} [{tool}]: missing required arg {req!r}")
            elif hollow(cargs[req]):
                violations.append(f"call {i} [{tool}]: required arg {req!r} is empty")
        for k, v in cargs.items():
            if placeholder(v):
                violations.append(
                    f"call {i} [{tool}]: arg {k!r} still holds a placeholder "
                    f"{v!r} — the model never filled it in")

        # 3. destructive without approval
        destructive = spec.get("destructive", False)
        # every text on its own, and the values as one line: a command may come in parts
        seen_texts = leaves(cargs) + [" ".join(leaves(cargs, keys=False))]
        hit = next((pat for pat in spec.get("destructive_patterns", [])
                    if any(re.search(pat, t, re.I) for t in seen_texts)), None)
        destructive = destructive or hit is not None
        if destructive and not call.get("approved", False):
            why = f"matches destructive pattern '{hit}'" if hit is not None else "tool is marked destructive"
            violations.append(
                f"call {i} [{tool}]: {why} but is not approved — set "
                f"approved:true only after a human/policy consents")

        # 4. redundant (exact repeat earlier in the batch)
        key = canon(str(tool), cargs)
        if key in seen:
            violations.append(
                f"call {i} [{tool}]: the same tool with exactly the same arguments came "
                f"earlier in this batch — redundant (the 'run it again to be sure' loop)")
        seen.add(key)

    print(f"Checked {checked} call(s) against {len(tools)} allowed tool(s).")
    if violations:
        print(f"\n{len(violations)} violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    if not checked:
        print("No calls in the file: nothing was checked.")
        return 0
    print("✅ No violation found: every tool is in the schema; required args are present and not "
          "empty; no arg holds a listed placeholder form; no call repeats an earlier one exactly; "
          "every call that is marked destructive, or matches a pattern listed in this schema, is "
          "approved. A destructive command in a form the patterns do not list is not caught.")
    return 0


if __name__ == "__main__":
    S.run(main)
