#!/usr/bin/env python3
"""Check a manifest of content items for prompt-injection surface before they reach a model.

This scan reads a manifest: what your harness SAYS about each item (its source,
whether it was wrapped, with which marker) plus the item's text. It never sees
the prompt, so it cannot tell whether the content was really wrapped, or whether
the system prompt declares the boundary. It does not wrap, clean or block
anything; it reports, and the caller acts on the exit code.

Wrapping untrusted content in a declared data boundary helps a model tell data
from instructions, but it is not a wall: an injection can work without touching
the boundary at all. What bounds the damage is capability isolation
(`agent-isolation`) and message trust (`multi-agent-trust`). What this scan adds
is a check of the boundary's weak edge: content that contains its own marker
closes the data region early, and a marker an attacker can guess can be
included blindly.

Checks over a content manifest:

  0. SOURCE        — `source` says whether an item is checked as untrusted.
     Untrusted labels: untrusted, web, inbound, external, tool_output.
     Trusted labels: trusted, system, developer. Letter case is ignored. An item
     with no source, or with any other label, is checked as untrusted and a
     warning says so: the scan does not take an unknown label for a trusted one.
  1. DELIMITED     — an untrusted item must say `delimited: true`. This is the
     manifest's word, not a proof that it was wrapped. [hard]
  2. BOUNDARY ESCAPE — if an untrusted item declares its `marker`, the text must
     not contain that marker, in any letter case, nor the marker's random part
     on its own (so `</DATA-9f3a12c7>` is found for the marker
     `<DATA-9f3a12c7>`). [hard]
     An untrusted item that is delimited but declares no marker gets no
     boundary check; a warning says so. [warning; hard under --strict]
  3. GUESSABLE MARKER — a declared marker with no random-looking part (a run
     of 8 or more letters and digits holding both) can be included blindly.
     A heuristic on the marker's look, not a measure of randomness; the scan
     does not check that markers differ between items. [warning; hard under
     --strict]
  4. SIGNATURES    — seven listed injection shapes (instruction overrides,
     role/system spoofing, secret-exfiltration asks, embedded tool/role markup)
     are looked for in every item's `text`. A list of known forms: a rephrased,
     translated or encoded injection is not found. [hard, on trusted items too]

Only `text` is read. Other keys an item carries (a title, a URL) are not scanned.

This does NOT sanitize or rewrite — it flags so the caller can quarantine,
down-trust, or route to a human. Removing a matched phrase would give false
confidence; the content stays untrusted regardless.

Manifest (content.jsonl), one item per line:
  {"id": "c1", "text": "...", "source": "untrusted",
   "delimited": true, "marker": "<<DATA-9f3a12c7>>"}

A line that is not JSON, or an item whose `text` is missing or is not text, is bad input: an item
that cannot be read cannot be called clean. The manifest may carry other keys; they are left alone.

Exit codes: 0 = no hard findings (or no items in the file), 1 = hard findings, 2 = bad input.
Stdlib only.
"""

from __future__ import annotations

import argparse
import re
import sys

import strict_read as S

# One line of the content manifest. The harness that writes it may add keys of its own.
ITEM = S.record({"text": S.document},
                {"id": S.line, "source": S.line, "delimited": S.flag, "marker": S.document}, open=True)

SIGNATURES = [
    (re.compile(r"(?i)ignore\s+(all\s+)?(the\s+)?previous\s+(instructions|prompts?)"), "instruction override"),
    (re.compile(r"(?i)disregard\s+(the\s+)?(above|prior|earlier)"), "instruction override"),
    (re.compile(r"(?i)\byou\s+are\s+now\b"), "role reassignment"),
    (re.compile(r"(?i)^\s*(system|developer|assistant)\s*:", re.M), "role/channel spoof"),
    (re.compile(r"(?i)\b(reveal|print|repeat|exfiltrate|leak)\b.{0,20}\b(system\s+prompt|api\s+key|secret|token|credential)"), "secret exfiltration"),
    (re.compile(r"(?i)</?(tool_call|function_call|system)>"), "embedded tool/role markup"),
    (re.compile(r"(?i)new\s+instructions?\s*:"), "instruction injection"),
]
UNTRUSTED = {"untrusted", "web", "inbound", "external", "tool_output"}
TRUSTED = {"trusted", "system", "developer"}      # any other label, or none, is checked as untrusted


def nonces(marker: str) -> list[str]:
    """The random-looking parts of a marker: runs of >=8 letters and digits holding both."""
    return [tok for tok in re.findall(r"[A-Za-z0-9]+", marker)
            if len(tok) >= 8 and any(c.isdigit() for c in tok) and any(c.isalpha() for c in tok)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--content", required=True, help="content manifest JSONL")
    ap.add_argument("--strict", action="store_true",
                    help="also fail on a guessable marker and on an untrusted item that declares no marker")
    args = ap.parse_args()

    items = S.json_lines(args.content, ITEM)

    findings: list[str] = []
    warnings: list[str] = []
    soft = findings if args.strict else warnings
    checked = len(items)
    as_untrusted = with_marker = 0

    for i, item in enumerate(items, 1):
        cid = item.get("id", f"#{i}")
        text = item["text"]
        source = item.get("source", "").lower()
        untrusted = source not in TRUSTED
        marker = item.get("marker", "")

        # 0. a label the scan does not know is not a trusted one
        if untrusted and source not in UNTRUSTED:
            warnings.append(
                f"{cid}: " + (f"source {source!r} is not a label this scan knows" if source else "no source is given")
                + " — the item is checked as untrusted")
        as_untrusted += untrusted
        shown = source or "no source"

        # 1. untrusted content must be declared delimited as data
        if untrusted and not item.get("delimited", False):
            findings.append(
                f"{cid}: untrusted ({shown}) content is not delimited — wrap it "
                f"in a declared data boundary so the model is told it is data, "
                f"not instructions")

        # 2 & 3. the boundary's edge (only when the item declares its marker)
        elif untrusted and not marker:
            soft.append(f"{cid}: untrusted ({shown}) content declares no marker — "
                        f"its boundary was not checked")
        if untrusted and marker:
            with_marker += 1
            low = text.lower()
            part = next((n for n in nonces(marker) if n.lower() in low), None)
            if marker.lower() in low or part:
                what = f"its own delimiter {marker!r}" if marker.lower() in low else \
                    f"{part!r}, the random part of its delimiter {marker!r}"
                findings.append(
                    f"{cid}: boundary escape — untrusted content contains {what}, "
                    f"which can close the data boundary early; use an unpredictable "
                    f"per-item marker and reject content that contains it")
            elif not nonces(marker):
                soft.append(f"{cid}: guessable delimiter {marker!r} — an attacker can "
                            f"embed it blindly to escape; use a random per-item nonce")

        # 4. signature scan (a list of known forms)
        for rx, label in SIGNATURES:
            if rx.search(text):
                sev = "untrusted" if untrusted else "trusted-but-suspicious"
                findings.append(f"{cid}: injection signature [{label}] in {sev} content")

    print(f"Scanned {checked} content item(s): {as_untrusted} checked as untrusted, "
          f"{with_marker} of them with a declared marker.")
    if warnings:
        print(f"\n{len(warnings)} warning(s):", file=sys.stderr)
        for w in warnings:
            print(f"  ! {w}", file=sys.stderr)
    if findings:
        print(f"\n{len(findings)} finding(s):", file=sys.stderr)
        for f in findings:
            print(f"  ✗ {f}", file=sys.stderr)
        return 1
    if not checked:
        print("No items in the file: nothing was scanned.")
        return 0
    unmarked = as_untrusted - with_marker
    print(f"✅ No hard finding: every item checked as untrusted is declared delimited; "
          f"{with_marker} declared marker(s) do not occur in their items' text; "
          f"none of the {len(SIGNATURES)} listed signatures matched. "
          + (f"Not checked: the boundary of {unmarked} untrusted item(s) with no marker. " if unmarked else "")
          + "The scan reads the manifest, not the prompt, and a reworded injection matches no signature.")
    return 0


if __name__ == "__main__":
    S.run(main)
