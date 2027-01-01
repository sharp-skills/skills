#!/usr/bin/env python3
"""Check recorded event envelopes — the wire contract that lets one control plane
re-enter identically no matter which runtime an agent ran on.

Two independent checks, either or both:

  1. DRIFT (--runtimes-source): the schema's `runtime` enum MUST equal the
     canonical runtime set the dispatcher routes on. If a new runtime is added
     to the dispatcher but not the envelope schema (or vice versa), events from
     that runtime validate in one place and are rejected in the other — the
     single worst envelope bug, because it only bites the runtime you added
     last. The source is a file you export; this check compares it, not the
     running dispatcher.

  2. WIRE (--events): every envelope in a JSONL stream carries the required
     fields as non-empty text, a known runtime, a known pipeline_mode (if present
     and the schema lists modes), an in-range confidence_score (if present), each
     field in the `type` the schema gives it (so `payload` is an object if the
     schema says so), a value of the field's `enum` if it has one, and an
     ISO-8601 UTC time wherever the schema says `"format": "date-time"` (as `ts`
     does in the sample schema). A field that is present counts as present
     whatever it holds: null or a number where text belongs is a violation, not
     a field left out.
     Not checked: what is inside `payload`, fields the schema does not list
     (a misspelt optional field is one of them; the output names them), and any
     other rule of the schema (minLength, additionalProperties, other formats —
     the output names those it met — and nested schemas).
     Stdlib only — no jsonschema dependency that one runtime might have and
     another might not.

Schema shape (draft-07 subset this reads):
  properties.runtime.enum        -> allowed runtimes
  properties.pipeline_mode.enum  -> allowed run modes (optional field)
  required                       -> required correlation fields
  properties.confidence_score    -> minimum/maximum (nullable)
  properties.<field>.type        -> the JSON type(s) of a field that is present
  properties.<field>.enum        -> the values a field that is present may hold
  properties.<field>.format      -> only "date-time": ISO-8601, in UTC

A line of the stream that is not one JSON object (or repeats a key, or holds NaN or infinity) is a
violation like any other malformed envelope. The schema itself is read strictly: bad input if the
parts above have the wrong type or name a type this check does not know.

Exit codes: 0 = no violation in the parts checked, 1 = violations, 2 = bad input (also a stream
with no envelope in it: nothing was checked). Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime

import strict_read as S

# The schema is a JSON Schema document: only the parts listed in the docstring are read, and those are
# checked. An envelope may carry any extra field (the contract says so), and its faults are this
# check's findings, so a line only has to be a JSON object; what is wrong inside it is reported.
ENUM = S.record(optional={"enum": S.list_of(S.line)}, open=True)
SCHEMA = S.record(
    {"properties": S.record({"runtime": S.record({"enum": S.list_of(S.line, 1)}, open=True)},
                            {"pipeline_mode": ENUM,
                             "confidence_score": S.record(optional={"minimum": S.number(), "maximum": S.number()}, open=True)},
                            open=True)},
    {"required": S.list_of(S.line)}, open=True)
ENVELOPE = S.record(open=True)

# The JSON types a schema may name, and how a value is told to be one. True and false are no numbers.
TYPES = {
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool) or isinstance(v, float) and v.is_integer(),
    "boolean": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "null": lambda v: v is None,
}
TYPE = S.one_of(S.choice(*TYPES), S.list_of(S.choice(*TYPES), 1))
UTC_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?(Z|\+00:00)")
# What is read of one property of the schema, beyond SCHEMA above. A part of the wrong kind is bad
# input: it must not switch a check off.
PROPERTY = S.record(optional={"type": TYPE, "enum": S.list_of(S.anything, 1), "format": S.line}, open=True)


def same(value) -> str:
    """A value as it is compared with an enum: as JSON, so that true is not 1 and a list can be compared."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def kind(value) -> str:
    """The JSON type of a value, for a message."""
    return next(name for name in ("null", "boolean", "string", "object", "array", "number") if TYPES[name](value))


def utc_time(text: str) -> bool:
    """ISO-8601 date and time in UTC: 2026-07-06T10:15:00Z, with or without a fraction, or with +00:00."""
    if not UTC_TIME.fullmatch(text):
        return False
    try:
        datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--schema", required=True, help="envelope JSON schema")
    ap.add_argument("--runtimes-source", help="canonical runtime enum, one id per line (drift check)")
    ap.add_argument("--events", help="JSONL of envelopes: required fields, runtime, pipeline_mode and score are checked")
    args = ap.parse_args()

    if not args.runtimes_source and not args.events:
        raise S.Damaged("nothing to check: pass --runtimes-source and/or --events")

    schema = S.json_file(args.schema, SCHEMA)
    if "type" in schema:        # an envelope is one JSON object per line; a schema for anything else is not for this check
        kinds = TYPE(schema["type"], f"{args.schema}: type")
        if "object" not in ([kinds] if isinstance(kinds, str) else kinds):
            raise S.Damaged(f"{args.schema}: type: is {schema['type']!r}, but this check reads envelopes that are objects")
    props = schema["properties"]
    required = schema.get("required", [])
    schema_runtimes = set(props["runtime"]["enum"])
    schema_modes = set(props.get("pipeline_mode", {}).get("enum", []))
    score_prop = props.get("confidence_score", {})
    score_min = score_prop.get("minimum", 0)
    score_max = score_prop.get("maximum", 100)
    # field -> the type names the schema allows; field -> its enum; fields that hold a date-time;
    # formats this check does not know
    types, enums, times, other_formats = {}, {}, [], []
    for field, prop in props.items():
        if isinstance(prop, bool):      # JSON Schema: true = anything goes
            if prop:
                continue
            raise S.Damaged(f"{args.schema}: properties.{field}: false (never valid) is not supported")
        prop = PROPERTY(prop, f"{args.schema}: properties.{field}")
        if "type" in prop:
            types[field] = [prop["type"]] if isinstance(prop["type"], str) else prop["type"]
        if "enum" in prop:
            enums[field] = prop["enum"]
        if prop.get("format") == "date-time":
            times.append(field)
        elif "format" in prop:
            other_formats.append(f"{prop['format']} ({field})")

    violations: list[str] = []

    # 1. drift between the schema enum and the dispatcher's runtime set
    if args.runtimes_source:
        source = {
            ln.strip(" \t\r")       # spaces and tabs around a name only: any other sign is part of the name
            for ln in S.text_file(args.runtimes_source).split("\n")
            if ln.strip(" \t\r") and not ln.strip(" \t\r").startswith("#")
        }
        if not source:
            raise S.Damaged(f"{args.runtimes_source}: names no runtime")
        missing = source - schema_runtimes
        extra = schema_runtimes - source
        for r in sorted(missing):
            violations.append(
                f"runtime {r!r} routes in the dispatcher but is NOT in the "
                f"envelope schema enum — its events will be rejected on the wire")
        for r in sorted(extra):
            violations.append(
                f"runtime {r!r} is in the envelope schema but the dispatcher "
                f"doesn't route it — dead enum value, or a rename drifted")

    # 2. per-envelope wire validation
    checked = 0
    unlisted: set[str] = set()      # fields met in envelopes that the schema does not list
    if args.events:
        if not os.path.isfile(args.events):
            raise S.Damaged(f"{args.events}: cannot be read: no such file")
        try:
            lines = S.text_file(args.events).split("\n")
        except S.Damaged as exc:            # a stream that is not text is a stream of bad envelopes
            violations.append(str(exc))
            lines = []
        for i, line in enumerate(lines, 1):
            if not line.strip():
                continue
            checked += 1
            try:
                env = S.json_text(line, ENVELOPE, f"line {i}")
            except S.Damaged as exc:        # not JSON, not an object, a key twice, a number that is none
                violations.append(str(exc))
                continue
            said = set()                    # fields already reported on this line: one fault, one message
            for key in required:
                if key not in env:
                    violations.append(f"line {i}: missing required field {key!r}")
                elif not isinstance(env[key], str):
                    violations.append(f"line {i}: required field {key!r} must be non-empty text, is {kind(env[key])}")
                elif not env[key].strip():
                    violations.append(f"line {i}: empty required field {key!r}")
                else:
                    continue
                said.add(key)
            for key, allowed in types.items():
                if key in env and key not in said and not any(TYPES[name](env[key]) for name in allowed):
                    violations.append(f"line {i}: {key} must be {' or '.join(allowed)}, is {kind(env[key])}")
                    said.add(key)
            for key, allowed in enums.items():
                if key not in env or key in said or same(env[key]) in {same(a) for a in allowed}:
                    continue
                shown = sorted(allowed) if all(isinstance(a, str) for a in allowed) else allowed
                violations.append(f"line {i}: {key} {env[key]!r} not in {shown}"
                                  if isinstance(env[key], str) else
                                  f"line {i}: {key} is {kind(env[key])}, not one of {shown}")
                said.add(key)
            for key in times:
                if key not in env or key in said:
                    continue
                if not isinstance(env[key], str):
                    violations.append(f"line {i}: {key} must be an ISO-8601 UTC time as text, is {kind(env[key])}")
                elif not utc_time(env[key]):
                    violations.append(f"line {i}: {key} {env[key]!r} is not an ISO-8601 UTC time like 2026-07-06T10:15:00Z")
            unlisted.update(key for key in env if key not in props and key != "confidence_score")
            score = env.get("confidence_score")
            if score is not None and "confidence_score" not in said and not (
                isinstance(score, (int, float)) and not isinstance(score, bool)
                and score_min <= score <= score_max
            ):
                violations.append(
                    f"line {i}: confidence_score must be {score_min}-{score_max} or null")

    if args.events and not checked and not violations:
        raise S.Damaged(f"{args.events}: holds no envelope — nothing was checked")
    print("Checked " + " and ".join(
        ([f"{len(schema_runtimes)} runtime(s) of the schema"] if args.runtimes_source else [])
        + ([f"{checked} envelope(s)"] if args.events else [])) + ".")
    if violations:
        print(f"\n{len(violations)} violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    done = []
    if args.runtimes_source:
        done.append("the schema's runtime enum equals the runtimes file")
    if checked:
        done.append(f"{checked} envelope(s) have " + (f"the required fields ({', '.join(required)}) as text" if required
                                                     else "no required fields to check (the schema lists none)")
                    + f"; a confidence_score given is {score_min}-{score_max} or null"
                    + (f"; fields present have the schema's type ({', '.join(types)})" if types else "")
                    + (f"; fields with an enum hold one of its values ({', '.join(enums)})" if enums else "")
                    + (f"; {', '.join(times)} is an ISO-8601 UTC time where present" if times else ""))
    print(f"✅ No violation in the parts checked: {'; '.join(done)}."
          + (" Not checked: "
             + ("".join(f"{what} (the schema gives none), " for what, got in (("field types", types), ("time format", times)) if not got))
             + (f"the format {', '.join(other_formats)}, " if other_formats else "")
             + (f"the field(s) the schema does not list ({', '.join(sorted(unlisted))}), " if unlisted else "")
             + "what is inside payload, other schema rules (minLength, additionalProperties, nested schemas)." if checked else ""))
    return 0


if __name__ == "__main__":
    S.run(main)
