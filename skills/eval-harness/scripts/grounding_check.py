#!/usr/bin/env python3
"""Audit an agent's factual claims for grounding in the source context it was given.

A hallucination is a claim with no support in the material the agent was working
from. You can't detect that by reading the claim — it's fluent and confident by
construction. You *can* look for it structurally: require every claim to cite a
source, require the cited source to exist, and require the source to share the
claim's words. What fails is flagged before a human trusts it; what passes is
plausibly on-topic, not proven.

Checks per claim:

  1. CITED     — the claim cites at least one source. An uncited factual claim
     is ungrounded by definition; it may be true, but nothing here supports it.
  2. RESOLVES  — every cited source id exists in the provided context. A citation
     to a source that isn't there is a fabricated reference (a common and
     convincing hallucination shape).
  3. SUPPORTED — enough of the claim's words (--min-support) appear in the cited
     source(s). Only ASCII letters (a-z) and digits are read; words under 3 characters
     (12, Q2) are skipped, and a claim with no other words passes. Citing a real but irrelevant source ("cited [3], which is about
     something else") fails here. This is a lexical-overlap heuristic, not
     entailment — it catches the obvious mis-cite, not subtle misreading.

Output (output.json):
  {"claims": [{"id": "c1", "text": "Revenue rose 12% in Q2.", "sources": ["s1"]}]}
Context (context.json):
  {"sources": {"s1": {"text": "Q2 revenue increased 12% year over year."}}}

Exit codes: 0 = no claim failed these checks, 1 = at least one did, 2 = bad input.
Stdlib only.
"""

from __future__ import annotations

import argparse
import re
import sys

import ask_helper
import strict_read as S

STOP = {
    "the", "a", "an", "and", "or", "but", "of", "to", "in", "on", "for", "with",
    "is", "are", "was", "were", "be", "been", "by", "at", "as", "it", "its",
    "this", "that", "these", "those", "from", "up", "down", "over", "than",
}


ENTAILS = ("yes", "no", "partial")      # the only verdicts the entailment verifier may give

# What this script reads. The output is what is inspected: it must hold a list of claims, and a claim
# that is not of the form below is a finding. The context is the caller's input.
OUTPUT = S.record({"claims": S.list_of(S.anything, 1)}, open=True)
CLAIM = S.record(optional={"id": S.line, "text": S.document, "sources": S.list_of(S.line)}, open=True)
CONTEXT = S.record({"sources": S.mapping(S.record(optional={"text": S.document}, open=True))}, open=True)
SUPPORT = S.number(0, 1)
# The entailment verifier's answer; the verdict word is compared without regard to capitals.
ENTAILMENT = S.record({"entails": S.line}, {"evidence": S.document})


def terms(text: str) -> set[str]:
    words = re.findall(r"[A-Za-z0-9]+", text.lower())
    return {w for w in words if len(w) > 2 and w not in STOP}


def entailment_layer(passed: list[tuple[str, str, str]], cmd: str) -> tuple[list[str], list[str]]:
    """The last mile the lexical floor can't reach: does the source *entail* the claim?

    Runs ONLY on claims that already passed the structural gates (cheap filter
    first), following cross-model-verification's discipline (author != verifier).
    For each surviving claim it asks the external model a closed question and
    collects an ADVISORY finding when the verdict is 'no' or 'partial'. Fails
    SOFT: any problem (no answer in time, an exit code other than 0, output that is
    not exactly one verdict object) degrades to the lexical result with a note, and the layer
    never changes the exit code — promote it to a gate only after calibration
    (see references/grounding-design.md).

    Returns (advisory_findings, notes).
    """
    findings: list[str] = []
    ran = 0
    for cid, claim_text, source_text in passed:
        prompt = (
            "You are an independent grounding verifier (NOT the author). Answer "
            "ONLY whether the SOURCE entails the CLAIM. Reply with ONLY JSON: "
            '{"entails": "yes|no|partial", "evidence": "the supporting sentence or \'\'"}.'
            f"\n\nCLAIM:\n{claim_text[:2000]}\n\nSOURCE:\n{source_text[:6000]}"
        )
        verdict, why = ask_helper.ask(cmd, prompt, ENTAILMENT)
        ent = verdict["entails"].strip().lower() if verdict else None
        if verdict and ent not in ENTAILS:      # an answer without the verdict that was asked for is no answer
            why = f"the answer: entails: must be one of: {', '.join(ENTAILS)}"
        if why:
            return [], [f"entailment verifier unavailable ({why}) — "
                        f"kept the lexical result only (control arm), without any verdicts it gave before; exit code unaffected"]
        ran += 1
        if ent in ("no", "partial"):
            findings.append(
                f"{cid}: lexical overlap passed but the source does NOT fully "
                f"entail the claim (verdict: {ent}) — the mis-entailment the "
                f"overlap heuristic structurally cannot catch [ADVISORY]")
    return findings, [f"entailment verifier ran on {ran} claim(s) that passed: "
                      f"{len(findings)} advisory finding(s)"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--output", required=True, help="agent output with claims JSON")
    ap.add_argument("--context", required=True, help="provided source context JSON")
    ap.add_argument("--min-support", type=S.option(SUPPORT), default=0.5,
                    help="min fraction of a claim's words found in cited sources (ASCII letters a-z and digits only, 3+ characters; default 0.5)")
    ap.add_argument("--entailment-cmd",
                    help="external verifier CLI run on claims that passed the other checks (claim+source appended as last arg); "
                         "JSON verdict on stdout; fails soft; advisory (never changes the exit code)")
    args = ap.parse_args()

    claims = S.json_file(args.output, OUTPUT)["claims"]
    sources = S.json_file(args.context, CONTEXT)["sources"]

    violations: list[str] = []
    grounded = 0
    passed: list[tuple[str, str, str]] = []  # (id, claim_text, cited_source_text) for the entailment layer

    for n, c in enumerate(claims):
        try:
            c = CLAIM(c, f"claims[{n}]")
        except S.Damaged as exc:
            violations.append(f"{exc} — a claim that cannot be read is ungrounded")
            continue
        cid = c.get("id", "<no-id>")
        cited = c.get("sources", [])

        # 1. cited at all
        if not cited:
            violations.append(f"{cid}: no citation — factual claim is ungrounded")
            continue

        # 2. citations resolve
        missing = [s for s in cited if s not in sources]
        if missing:
            violations.append(f"{cid}: cites source(s) {missing} that are not in the context — fabricated reference")
            continue

        # 3. cited sources actually mention the claim's terms
        claim_terms = terms(c.get("text", ""))
        cited_text = " ".join(sources[s].get("text", "") for s in cited)
        src_terms = terms(cited_text)
        if claim_terms:
            overlap = len(claim_terms & src_terms) / len(claim_terms)
            if overlap < args.min_support:
                violations.append(
                    f"{cid}: cited source(s) cover only {overlap:.0%} of the claim's "
                    f"terms (< {args.min_support:.0%}) — the citation doesn't substantiate it")
                continue
        grounded += 1
        passed.append((cid, c.get("text", ""), cited_text))

    print(f"Audited {len(claims)} claim(s); {grounded} passed the citation and word checks.")

    # Optional entailment layer: advisory, fails soft, runs only on survivors.
    if args.entailment_cmd and passed:
        advisory, notes = entailment_layer(passed, args.entailment_cmd)
        for n in notes:
            print(f"  [note] {n}")
        for a in advisory:
            print(f"  ~ {a}", file=sys.stderr)

    if violations:
        print(f"\n{len(violations)} finding(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    print(f"✅ No claim failed: each cites a source in the context, and none shares under "
          f"{args.min_support:.0%} of its compared words with it. Not checked: meaning, words under "
          f"3 characters (12, Q2), letters other than ASCII a-z (accented ones too).")
    return 0


if __name__ == "__main__":
    S.run(main)
