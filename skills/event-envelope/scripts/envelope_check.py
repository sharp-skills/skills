#!/usr/bin/env python3
"""Validate the event envelope — the wire contract that lets one control plane
re-enter identically no matter which runtime an agent ran on.

Two independent checks, either or both:

  1. DRIFT (--runtimes-source): the schema's `runtime` enum MUST equal the
     canonical runtime set the dispatcher routes on. If a new runtime is added
     to the dispatcher but not the envelope schema (or vice versa), events from
     that runtime validate in one place and are rejected in the other — the
     single worst envelope bug, because it only bites the runtime you added
     last. This check makes the two enums a provable pair.

  2. WIRE (--events): every envelope in a JSONL stream carries the required
     correlation fields, a known runtime, a known pipeline_mode (if present),
     and an in-range confidence_score (if present). Validated with stdlib only
     so the exact same rules run under every runtime — no jsonschema dependency
     that one runtime might have and another might not.

Schema shape (draft-07 subset this reads):
  properties.runtime.enum        -> allowed runtimes
  properties.pipeline_mode.enum  -> allowed run modes (optional field)
  required                       -> required correlation fields
  properties.confidence_score    -> minimum/maximum (nullable)

A line of the stream that is not one JSON object (or repeats a key, or holds NaN or infinity) is a
violation like any other malformed envelope. The schema itself is read strictly: bad input if the
parts above have the wrong type.

Exit codes: 0 = contract holds, 1 = violations, 2 = bad input. Stdlib only.
"""

from __future__ import annotations

import argparse
import os
import sys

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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--schema", required=True, help="envelope JSON schema")
    ap.add_argument("--runtimes-source", help="canonical runtime enum, one id per line (drift check)")
    ap.add_argument("--events", help="JSONL of envelopes to validate against the schema")
    args = ap.parse_args()

    if not args.runtimes_source and not args.events:
        raise S.Damaged("nothing to check: pass --runtimes-source and/or --events")

    schema = S.json_file(args.schema, SCHEMA)
    props = schema["properties"]
    required = schema.get("required", [])
    schema_runtimes = set(props["runtime"]["enum"])
    schema_modes = set(props.get("pipeline_mode", {}).get("enum", []))
    score_prop = props.get("confidence_score", {})
    score_min = score_prop.get("minimum", 0)
    score_max = score_prop.get("maximum", 100)

    violations: list[str] = []

    # 1. drift between the schema enum and the dispatcher's runtime set
    if args.runtimes_source:
        source = {
            ln.strip()
            for ln in S.text_file(args.runtimes_source).splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")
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
            for key in required:
                v = env.get(key)
                if not (isinstance(v, str) and v.strip()):
                    violations.append(f"line {i}: missing/empty required field {key!r}")
            rt = env.get("runtime")
            if rt is not None and rt not in schema_runtimes:
                violations.append(
                    f"line {i}: runtime {rt!r} not in {sorted(schema_runtimes)}")
            mode = env.get("pipeline_mode")
            if mode is not None and schema_modes and mode not in schema_modes:
                violations.append(
                    f"line {i}: pipeline_mode {mode!r} not in {sorted(schema_modes)}")
            score = env.get("confidence_score")
            if score is not None and not (
                isinstance(score, (int, float)) and not isinstance(score, bool)
                and score_min <= score <= score_max
            ):
                violations.append(
                    f"line {i}: confidence_score must be {score_min}-{score_max} or null")

    print(f"Checked {len(schema_runtimes)} runtime(s), {checked} envelope(s).")
    if violations:
        print(f"\n{len(violations)} violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    print("✅ Envelope contract holds: runtime enum agrees, envelopes well-formed.")
    return 0


if __name__ == "__main__":
    S.run(main)
