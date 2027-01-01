#!/usr/bin/env python3
"""Check a batch of LLM-proposed tool calls against a tool schema, before they execute.

A model driving tools produces calls that a human never would: a destructive
command it didn't mean to run twice, a call with a placeholder path it never
filled in, the same fetch fired seven times "to be sure". This check reads a
file of proposed calls and reports four classes. It reports; it does not stop
anything by itself: the harness that runs it must refuse to dispatch on exit 1 or 2.

What this check reads (the same table, with examples, is in SKILL.md). Of a call line it reads
`tool`, `args` and `approved`, and no other key:

  1. UNKNOWN     `tool` is not a key of the schema's `tools`, compared as written (`Bash` is
                 not `bash`), or the line has no `tool`.
  2. ARGS        a name listed in the tool's `required` is not a key of `args`, or its value is
                 null, [], {} or a list or object that holds only those.
                 A text in `args` (a key or a text value, at any depth) has one of six forms:
                 the whole text is `<...>` on one line; it holds the word TODO, FIXME, assumed
                 or xxx (any letter case); it holds `your-...-here`; it is empty or blank.
  3. DESTRUCTIVE the tool has `"destructive": true`, or one of its `destructive_patterns`
                 (regular expressions, letter case ignored) is found in a text of `args` (a key
                 or a value, at any depth; a number, true or false is read as this program
                 prints it: 1000.0 for 1e3) or in the values of `args` joined by single spaces
                 in the order of the file; and `approved` is not true.
  4. REDUNDANT   an earlier line of the same file has the same `tool` and equal `args` (equal as
                 JSON values: key order aside, 1 equals 1.0, true does not equal 1).

Not read: a placeholder that is only part of a text (`cat <path>`) or of another form; a
destructive command in a form the patterns do not list (`find -delete`, a script file, an
encoded command); a repeat that differs in spacing, letter case or a flag; earlier files.
Real text that uses one of the listed words is reported as well.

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


def by_value(value):
    """The value with every whole-number float as an integer, so that 1 and 1.0 are written alike."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {k: by_value(v) for k, v in value.items()}
    return [by_value(v) for v in value] if isinstance(value, list) else value


def canon(tool: str, args: dict) -> str:
    """Identity of a call: the tool and its arguments as JSON values, key order aside."""
    return tool + "\x00" + json.dumps(by_value(args), sort_keys=True, ensure_ascii=False)


def leaves(value, keys: bool = True) -> list[str]:
    """What is inside a JSON value as texts, in order: text values, keys of objects if `keys`, and
    numbers, true and false as json.dumps prints them. Null carries no text. The branches below are
    the six kinds of JSON value, so nothing inside `value` is passed over."""
    if isinstance(value, str):
        return [value]
    if value is None:
        return []
    if isinstance(value, (bool, int, float)):
        return [json.dumps(value)]
    if isinstance(value, dict):
        return [t for k, v in value.items() for t in ([k] if keys else []) + leaves(v, keys)]
    return [t for v in value for t in leaves(v, keys)]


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
        for k, v in cargs.items():                          # the argument's own name is one of its texts
            found = next((t for t in leaves({k: v}) if PLACEHOLDER.search(t)), None)
            if found is not None:
                violations.append(
                    f"call {i} [{tool}]: arg {k!r} still holds a placeholder "
                    f"{found!r} — the model never filled it in")

        # 3. destructive without approval
        destructive = spec.get("destructive", False)
        # each text on its own, and the values as one line: a command may come in parts
        seen_texts = leaves(cargs) + [" ".join(leaves(cargs, keys=False))]
        hit = next((pat for pat in spec.get("destructive_patterns", [])
                    if any(re.search(pat, t, re.I) for t in seen_texts)), None)
        destructive = destructive or hit is not None
        if destructive and not call.get("approved", False):
            why = f"matches destructive pattern '{hit}'" if hit is not None else "tool is marked destructive"
            violations.append(
                f"call {i} [{tool}]: {why} but is not approved — set "
                f"approved:true only after a human/policy consents")

        # 4. redundant (the same tool and equal arguments earlier in the batch)
        key = canon(str(tool), cargs)
        if key in seen:
            violations.append(
                f"call {i} [{tool}]: the same tool with the same arguments came "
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
    print("✅ No violation found in the forms this check reads (the table \"What this check reads\" in "
          "SKILL.md): tool names, required args, six placeholder forms, repeats with equal arguments, and "
          "approval of calls that are marked destructive or match a pattern listed in this schema. "
          "A destructive command in a form the patterns do not list is not caught.")
    return 0


if __name__ == "__main__":
    S.run(main)
