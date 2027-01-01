#!/usr/bin/env python3
"""Two-layer critic policy: tier routing + review-output validation.

Policy (critic-policy.json):
  {"tiers": {"FAST": null, "STANDARD": "cheap", "DEEP": "premium"},
   "max_findings": 3,
   "required_finding_fields": ["severity", "location", "claim", "fix_direction"],
   "severities": ["HIGH", "MEDIUM", "LOW"],
   "verdicts": ["PASS", "FAIL"]}

Subcommands:
  route     --mode X       -> prints the reviewing tier, or "skip" (null tier)
  validate  review.json    -> checks cap, verdict, severity and that the required fields are
                               filled; it does not judge what they say

Review output shape:
  {"verdict": "FAIL",
   "findings": [{"severity": "HIGH", "location": "blueprint §3",
                 "claim": "auth flow lacks a revocation path",
                 "fix_direction": "add revoke endpoint to the token design"}]}

Exit codes: 0 ok · 1 policy violation · 2 bad input. Stdlib only.
"""

from __future__ import annotations

import argparse
import sys

import strict_read as S

# The policy is this skill's own settings: closed. A tier of null means "no review in this mode".
POLICY = S.record(optional={
    "tiers": S.mapping(S.nullable(S.line)), "max_findings": S.whole(0),
    "required_finding_fields": S.list_of(S.line), "severities": S.list_of(S.line), "verdicts": S.list_of(S.line)})
# The review is what this script judges: it must be an object, and everything inside it that breaks
# the policy is a violation (exit 1), not bad input.
REVIEW = S.record(open=True)
DEFAULT_POLICY = {
    "tiers": {"FAST": None, "STANDARD": "cheap", "DEEP": "premium"},
    "max_findings": 3,
    "required_finding_fields": ["severity", "location", "claim", "fix_direction"],
    "severities": ["HIGH", "MEDIUM", "LOW"],
    "verdicts": ["PASS", "FAIL"],
}


def load_policy(path: str | None) -> dict:
    return dict(DEFAULT_POLICY, **(S.json_file(path, POLICY) if path else {}))


def cmd_route(args) -> int:
    policy = load_policy(args.policy)
    tiers = policy["tiers"]
    if args.mode not in tiers:
        raise S.Damaged(f"unknown mode {args.mode!r}; policy modes: {sorted(tiers)}")
    tier = tiers[args.mode]
    if tier is None:
        print("skip  (a fast track with mandatory review is not a fast track)")
    else:
        print(tier)
    return 0


def cmd_validate(args) -> int:
    policy = load_policy(args.policy)
    review = S.json_file(args.review, REVIEW)

    violations: list[str] = []

    verdict = review.get("verdict")
    if verdict not in policy["verdicts"]:
        violations.append(
            f"verdict {verdict!r} — must be one of {policy['verdicts']}; "
            f"scores invite negotiation, pass/fail invites fixes")

    findings = review.get("findings")
    if not isinstance(findings, list):
        violations.append("findings must be a list (structured or it didn't happen)")
        findings = []
    cap = policy["max_findings"]
    if len(findings) > cap:
        violations.append(
            f"{len(findings)} findings > cap {cap} — an uncapped reviewer "
            f"pads with trivia; spend the cap on what matters")
    if verdict == "FAIL" and not findings:
        violations.append("FAIL with zero findings — a fail must name its reasons")

    required = policy["required_finding_fields"]
    severities = policy["severities"]
    for i, f in enumerate(findings, 1):
        if not isinstance(f, dict):
            violations.append(f"finding {i}: not an object")
            continue
        for field in required:
            if not f.get(field):
                violations.append(f"finding {i}: missing/empty {field!r}")
        sev = f.get("severity")
        if severities and sev not in severities:
            violations.append(f"finding {i}: severity {sev!r} not in {sorted(severities)}")

    if violations:
        print(f"{len(violations)} policy violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    print(f"✅ review output has the form the policy asks for "
          f"({len(findings)} finding(s), verdict {verdict}); what the findings say is not judged")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("route", help="print the reviewing tier for a run mode (or skip)")
    r.add_argument("--mode", required=True)
    r.add_argument("--policy")
    r.set_defaults(fn=cmd_route)

    v = sub.add_parser("validate", help="check the form of a review output against the policy: cap, verdict, severity, fields filled")
    v.add_argument("review")
    v.add_argument("--policy")
    v.set_defaults(fn=cmd_validate)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    S.run(main)
