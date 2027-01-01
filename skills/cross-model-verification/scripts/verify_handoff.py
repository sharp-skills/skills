#!/usr/bin/env python3
"""Verify a hand-off artifact: deterministic floor + optional cross-model layer.

Layer 1 (always, $0, stdlib): against a spec —
  * required fields present and non-empty;
  * mechanical contradictions: an item appearing in two fields declared
    conflicting (e.g. no_touch_zones vs files_to_modify).

Layer 2 (optional, fails SOFT): --verifier-cmd runs an external model CLI
(prompt appended as the last argument) that returns a JSON verdict
  {"gaps": ["..."], "contradictions": ["..."]}
against the --upstream source. The verdict counts only if the command ends with
exit 0 and its output holds exactly one JSON object of that form (prose or a
code fence around it is fine). A dead/absent/malformed verifier NEVER fails the
check — it degrades to the deterministic floor with a note that says why
(control arm).

Spec (handoff-spec.json):
  {"required_fields": ["objective", "files_to_modify", "no_touch_zones",
                       "acceptance_criteria"],
   "conflict_pairs": [["no_touch_zones", "files_to_modify"]]}

Exit codes: 0 = complete & consistent, 1 = gaps/contradictions, 2 = bad input.
"""

from __future__ import annotations

import argparse
import json
import sys

import ask_helper
import strict_read as S

# What this script reads. The spec is this skill's own: closed. The hand-off and the upstream source are
# what is inspected: any object; a missing or empty field is a finding, not bad input.
SPEC = S.record(optional={"required_fields": S.list_of(S.line), "conflict_pairs": S.list_of(S.pair(S.line, S.line))})
HANDOFF = S.record(open=True)
UPSTREAM = S.record(open=True)
VERDICT = S.record({"gaps": S.list_of(S.line), "contradictions": S.list_of(S.line)})


def is_empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def as_items(v) -> set[str]:
    if isinstance(v, list):
        return {str(x) for x in v}
    if isinstance(v, str) and v:
        return {v}
    return set()


def deterministic_floor(handoff: dict, spec: dict) -> list[str]:
    findings: list[str] = []
    for f in spec.get("required_fields", []):
        if f not in handoff:
            findings.append(f"GAP: required field {f!r} is missing")
        elif is_empty(handoff[f]):
            findings.append(f"GAP: required field {f!r} is empty — an empty "
                            f"no-touch/criteria list is a decision, state it upstream")
    for a, b in spec.get("conflict_pairs", []):
        overlap = as_items(handoff.get(a)) & as_items(handoff.get(b))
        for item in sorted(overlap):
            findings.append(f"CONTRADICTION: {item!r} appears in both {a!r} "
                            f"and {b!r} — downstream cannot obey both")
    return findings


def cross_model_layer(handoff: dict, upstream: dict | None, cmd: str,
                      spec: dict) -> tuple[list[str], list[str]]:
    """Returns (findings, notes). Fails SOFT: any problem -> ([], [note])."""
    fields = ", ".join(spec.get("required_fields", []))
    prompt = (
        "You are an independent auditor (NOT the author). Decide ONLY whether "
        "this hand-off is COMPLETE and INTERNALLY CONSISTENT against the "
        "upstream source. Do not rewrite it; do not judge quality.\n"
        f"Check every field individually: {fields}.\n"
        "Flag a GAP when an upstream requirement has no corresponding field "
        "content. Flag a CONTRADICTION when fields conflict.\n"
        'Answer with ONLY JSON: {"gaps": [], "contradictions": []}.\n\n'
        f"HAND-OFF:\n{json.dumps(handoff, ensure_ascii=False)[:6000]}\n\n"
        f"UPSTREAM:\n{json.dumps(upstream or {}, ensure_ascii=False)[:6000]}"
    )
    verdict, why = ask_helper.ask(cmd, prompt, VERDICT)
    if verdict is None:
        return [], [f"verifier unavailable ({why}) — degraded "
                    f"to deterministic floor (control arm); pipeline unaffected"]
    findings = ([f"GAP (cross-model): {g}" for g in verdict["gaps"]] +
                [f"CONTRADICTION (cross-model): {c}" for c in verdict["contradictions"]])
    return findings, [f"verifier ran: {len(findings)} finding(s)"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("handoff", help="hand-off artifact JSON (execution prompt, spec, …)")
    ap.add_argument("--spec", required=True, help="handoff-spec.json")
    ap.add_argument("--upstream", help="upstream source JSON (blueprint) for the cross-model layer")
    ap.add_argument("--verifier-cmd", help="external verifier CLI; prompt appended as last arg; fails soft")
    args = ap.parse_args()

    handoff = S.json_file(args.handoff, HANDOFF)
    spec = S.json_file(args.spec, SPEC)
    upstream = S.json_file(args.upstream, UPSTREAM) if args.upstream else None

    findings = deterministic_floor(handoff, spec)
    notes: list[str] = []
    if args.verifier_cmd:
        more, notes = cross_model_layer(handoff, upstream, args.verifier_cmd, spec)
        findings += more

    for n in notes:
        print(f"  [note] {n}")
    if findings:
        print(f"\n{len(findings)} finding(s):", file=sys.stderr)
        for f in findings:
            print(f"  ✗ {f}", file=sys.stderr)
        return 1
    print("✅ hand-off is complete and consistent"
          + ("" if args.verifier_cmd else " (deterministic floor only)"))
    return 0


if __name__ == "__main__":
    S.run(main)
