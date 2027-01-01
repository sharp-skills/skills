#!/usr/bin/env python3
"""Extract and validate an LLM's structured output before a consumer uses it.

A model asked for JSON rarely returns *only* JSON. It wraps it in ```json
fences, prefaces it with "Here is the result:", leaves a trailing comma, or
returns prose instead. A downstream agent that does `json.loads(raw)` crashes on
all of these. This check does the deterministic part — locate the JSON, apply
safe repairs, validate against a schema — and tells you cleanly whether the
output is usable or a re-ask is needed.

Pipeline:

  1. EXTRACT — a reply that is one object from its first `{` to its last `}`
     is taken as it is. Otherwise take the JSON from the one fenced block (unmarked or marked
     `json`; a block with another mark is reported), or else from the first
     `{` or `[` of the reply to the bracket that closes it (brackets inside
     strings do not count). Two fenced blocks, a second `{` outside the part
     taken, or a `[` in the prose before the object is a re-ask: this check
     cannot tell which part is the answer.
  2. REPAIR  — one safe, deterministic fix: drop a comma directly before } or ],
     outside strings. Never guess values; that is the model's job.
  3. PARSE   — read the candidate strictly (a key given twice, NaN, infinity
     and a number too long to read are not usable JSON).
  4. VALIDATE— required fields present, types match, enums and numeric bounds
     hold, for the top-level fields the schema names.

What is read is a closed list: the table "What this check reads" in SKILL.md,
one case in examples/cases.json per row.

What it does NOT do: rewrite the content, fill missing fields, call a model or
re-ask. On unrepairable/invalid output it exits 1 — the caller's cue to re-ask
with the error as feedback (bounded retry; the loop is the caller's, see the
reference). With --value, exit 0 also prints the validated object as one line
of JSON on standard output, so the caller uses exactly what was checked.

Schema shape (out.schema.json): a JSON-Schema subset —
  {"required": ["action"],
   "properties": {"action": {"type": "string", "enum": ["approve", "reject"]},
                  "confidence": {"type": "number", "minimum": 0, "maximum": 100}}}
Only `required`, `type`, `enum`, `minimum` and `maximum` are applied; `title`, `description` and a
top-level `"type": "object"` may stand beside them. `integer` means a number written without a
decimal point or exponent (5, not 5.0): stricter than JSON Schema. The schema is checked before the
output is read: another keyword, a type name this check does not know, a bound that is not a finite
number, or a schema with neither `required` nor `properties` is bad input (exit 2), because it
would check nothing.

Exit codes: 0 = valid, 1 = unextractable/invalid (re-ask), 2 = bad input.
Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import strict_read as S

TYPES = {
    "string": str, "object": dict, "array": list, "boolean": bool, "null": type(None),
}
TYPE_NAMES = tuple(TYPES) + ("number", "integer")

# The schema is the caller's own file: closed, and read whole before the output is looked at. A part
# this check did not understand would otherwise be skipped, and the output would pass a check that
# was never made. The model's output is not declared here: finding what is wrong with it is the job.
BOUND = S.number()
PROPERTY = S.record(optional={"type": S.choice(*TYPE_NAMES), "enum": S.list_of(S.anything), "minimum": BOUND,
                              "maximum": BOUND, "description": S.document})
SCHEMA = S.record(optional={"required": S.list_of(S.line), "properties": S.mapping(PROPERTY), "type": S.choice("object"),
                            "title": S.document, "description": S.document})


FENCE = re.compile(r"```([A-Za-z0-9_-]*)[ \t]*\r?\n?(.*?)```", re.S)


def balanced(raw: str, start: int) -> "int | None":
    """Index just past the bracket that closes the one at `start`; brackets inside JSON strings do
    not count. None if it never closes."""
    depth, in_string, escaped = 0, False, False
    for j in range(start, len(raw)):
        ch = raw[j]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0:
                return j + 1
    return None


def extract(raw: str) -> "tuple[str | None, str]":
    """(candidate JSON text, why there is none). There must be ONE place the answer can be: two
    fenced blocks, or a `{` outside the block that was taken, may be a draft and a final answer, and
    this check cannot tell which is which."""
    whole = raw.strip()
    if whole.startswith("{") and balanced(whole, 0) == len(whole):
        return whole, ""  # the reply is one object; fence marks inside its strings are text
    blocks = list(FENCE.finditer(raw))
    if len(blocks) > 1:
        return None, f"{len(blocks)} fenced blocks in the output — cannot tell which one is the answer"
    if blocks:
        m = blocks[0]
        if "{" in raw[:m.start()] + raw[m.end():]:
            return None, "a fenced block and a '{' outside it — cannot tell which one is the answer"
        if m.group(1).lower() not in ("", "json"):
            return None, f"the fenced block is marked `{m.group(1)[:20]}`, not json — it is not read"
        return m.group(2).strip(), ""
    starts = [i for i in (raw.find("{"), raw.find("[")) if i >= 0]
    if not starts:
        return None, "no JSON found in the output — the model returned prose"
    start = min(starts)
    end = balanced(raw, start)
    if end is None:
        return None, "the JSON in the output never closes — it looks cut off"
    if "{" in raw[end:]:
        if raw[start] == "[":
            return None, ("a '[' stands before the first '{', so the part taken is a list and a '{' follows "
                          "it — cannot tell which one is the answer")
        return None, "a second '{' after the first JSON value — cannot tell which one is the answer"
    return raw[start:end], ""


def repair(candidate: str) -> str:
    """The one safe repair: drop a comma that stands directly before } or ]. Text inside JSON strings
    is never touched."""
    out, in_string, escaped = [], False, False
    for i, ch in enumerate(candidate):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif (ch == "," and candidate[i + 1:].lstrip()[:1] in ("}", "]")
              and "".join(out).rstrip()[-1:] not in ("{", "[", ",", "")):
            continue  # a comma after a value and before the close; `{,}` and `[1,,]` stay broken
        out.append(ch)
    return "".join(out)


def same(a, b) -> bool:
    """Equal as JSON values. Python calls true and 1 equal; JSON does not, so a boolean only equals
    a boolean (also inside lists and objects). 1 and 1.0 are the same number."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def type_ok(value, jtype: str) -> bool:
    if jtype in ("number", "integer"):
        if isinstance(value, bool):
            return False
        return isinstance(value, int) if jtype == "integer" else isinstance(value, (int, float))
    return isinstance(value, TYPES[jtype])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--schema", required=True, help="output JSON schema (subset)")
    ap.add_argument("--output", required=True, help="raw LLM output text")
    ap.add_argument("--value", action="store_true",
                    help="on exit 0 print the validated object as one line of JSON on standard output")
    args = ap.parse_args()

    schema = S.json_file(args.schema, SCHEMA)
    if not schema.get("required") and not schema.get("properties"):
        raise S.Damaged(f"{args.schema}: no 'required' and no 'properties', so it checks nothing")
    try:
        data = Path(args.output).read_bytes()
    except OSError as exc:
        raise S.Damaged(f"{args.output}: cannot be read: {exc.strerror or exc}") from None

    problems: list[str] = []

    # From here on everything that goes wrong is the model's output, not the caller's input: exit 1
    # (re-ask), never 2. That includes bytes that are not UTF-8, nesting too deep to parse, a number
    # too long to read, NaN or infinity, and a key given twice: the reader refuses all of them.
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        print(f"✗ the output is not UTF-8 text: {exc}; re-ask.", file=sys.stderr)
        return 1
    candidate, why = extract(raw)
    if candidate is None:
        print(f"✗ {why}; re-ask.", file=sys.stderr)
        return 1
    repaired = False
    try:
        try:
            doc = S.json_text(candidate, S.anything, "the output")
        except S.Damaged:
            doc = S.json_text(repair(candidate), S.anything, "the output")
            repaired = True
    except S.Damaged as exc:
        print(f"✗ extracted text is not usable JSON even after safe repair: {exc}; re-ask.", file=sys.stderr)
        return 1

    if not isinstance(doc, dict):
        print("✗ top-level output is not an object; re-ask.", file=sys.stderr)
        return 1

    props = schema.get("properties", {})
    for req in schema.get("required", []):
        if req not in doc:
            problems.append(f"missing required field {req!r}")
    for key, spec in props.items():
        if key not in doc:
            continue
        val = doc[key]
        jtype = spec.get("type")
        if jtype and not type_ok(val, jtype):
            problems.append(f"field {key!r} should be {jtype}, got {type(val).__name__}")
            continue
        enum = spec.get("enum")
        if enum is not None and not any(same(val, allowed) for allowed in enum):
            problems.append(f"field {key!r} = {val!r} not in enum {enum}")
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            if "minimum" in spec and val < spec["minimum"]:
                problems.append(f"field {key!r} = {val} below minimum {spec['minimum']}")
            if "maximum" in spec and val > spec["maximum"]:
                problems.append(f"field {key!r} = {val} above maximum {spec['maximum']}")

    if problems:
        print(f"✗ output extracted and parsed but invalid ({len(problems)}):", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    note = "; a trailing comma was removed" if repaired else ""
    status = ("✅ one JSON object found and valid against the schema "
              f"(checked: required, type, enum, minimum and maximum of the top-level fields the schema "
              f"names; other fields and everything nested are passed on unchecked){note}.")
    if args.value:
        # The value itself on standard output, one line of JSON; the status line goes to standard error.
        print(json.dumps(doc))
        print(status, file=sys.stderr)
    else:
        print(status)
    return 0


if __name__ == "__main__":
    S.run(main)
