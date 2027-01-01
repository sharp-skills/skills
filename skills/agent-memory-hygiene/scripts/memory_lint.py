#!/usr/bin/env python3
"""Lint an agent's persistent memory store for the four ways memory rots.

This is a READ-ONLY lint of a finished JSON file in the shape below. It reports;
it does not block a write, expire, retire or change anything. A gate at write
time is yours to build (see the reference); this file's rules are a start.

Checks per entry (and over the store):

  1. PROVENANCE: every entry has a non-empty `source`. What the source says is
     not verified.

  2. FRESHNESS: every entry has a readable `updated` (or, if that is absent or
     empty, `created`) ISO date that Python's datetime can read, not older than --max-age-days and not more
     than a day in the future, compared to the second (36 hours is over a
     1-day limit). A date without a time zone is read as UTC. There is one
     limit for the whole store; entries have no expiry of their own.

  3. KNOWN SECRET FORMATS: every text or number of the entry (not only `text`),
     read together with its field name, is searched for the forms in SECRETS,
     and for e-mail addresses. That is a
     list of known forms. It can find a secret; it can never show that none is
     there, so a clean run says "no known secret format found".

  4. TRUST LABELS: an entry typed `fact`, `rule` or `policy`, or with a missing
     or unknown type, must carry a trust label this lint knows as trusted
     (`verified`, `trusted`). A missing or unknown label is reported, not
     accepted. The label is the writer's own word: the lint cannot tell whether
     the content really was verified.

Store-level: exact-duplicate text and a total-size cap catch unbounded growth.

Store shape (store.json):
  {"entries": [
     {"id": "u1", "text": "...", "updated": "2026-06-01T00:00:00Z",
      "source": "trace-abc", "trust": "verified", "type": "fact"}]}

Exit codes: 0 = none of these checks found anything, 1 = violations,
2 = bad input. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timedelta, timezone

import strict_read as S

# The store is what this lint inspects, and other tools write it, so an entry may carry more than is
# read here. A field that is missing, empty or not a date is a finding; a field of the wrong type
# (a number for a text, an entry that is not an object) is bad input.
ENTRY = S.record(optional={"id": S.line, "text": S.document, "source": S.document, "updated": S.document,
                           "created": S.document, "trust": S.document, "type": S.document}, open=True)
STORE = S.one_of(S.record({"entries": S.list_of(ENTRY)}, open=True), S.list_of(ENTRY))
MAX_AGE_DAYS = S.whole(0)
MAX_ENTRIES = S.whole(0)

# Known forms only. Prefixes are the ones the vendors document: GitHub (ghp_, github_pat_, gho_, ghu_,
# ghs_, ghr_), Slack (xoxb-, xoxp-, xapp-, xwfp-), Stripe secret keys (sk_ and rk_; pk_ is
# publishable), AWS access key ids (AKIA, ASIA). The rest are shapes: a PEM private key, a JSON Web
# Token, a URL with user:password, `keyword: value`, and (below) a long mixed string. Add your own.
SECRETS = [
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "API key (sk-...)"),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"), "GitHub token"),
    (re.compile(r"\b(?:xox[bp]|xapp|xwfp)-[A-Za-z0-9-]{10,}"), "Slack token"),
    (re.compile(r"\b[sr]k_(?:org_)?(?:live|test)_[A-Za-z0-9]{8,}"), "Stripe secret key"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{12,}"), "AWS access key"),
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"), "JSON Web Token"),
    (re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@"), "URL with a password"),
    (re.compile(r"(?i)\b(?:password|passwd|pwd|passphrase|secret|token|api[_ -]?key|access[_ -]?key|secret[_ -]?key)"
                r"\b[\"']?\s*[:=]\s*\S+"), "inline password or key (`keyword: value`)"),
    (re.compile(r"(?i)\b(?:password|passwd|pwd|passphrase)\s+is\s+(?=\S*[0-9!@#$%^&*])\S+"), "inline password"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "e-mail address"),
]
RUN = re.compile(r"[A-Za-z0-9_-]{32,}")
LONG_MIXED = "long random-looking string (possible key)"
TRUSTED = ("verified", "trusted")
UNTRUSTED = {"untrusted", "web", "inbound", "external"}
AUTHORITATIVE = {"fact", "rule", "policy"}
NOT_AUTHORITATIVE = {"note", "project", "reference"}
EXTERNAL = re.compile(r"(?i)\b(?:https?://|www\.)")


def long_mixed(value: str) -> bool:
    """32 or more letters, digits, - or _ in a row, with a capital, a small letter and a digit among
    them. Catches key formats that are not listed; also some harmless ids, which a person can wave on."""
    return any(re.search("[a-z]", r) and re.search("[A-Z]", r) and re.search("[0-9]", r) for r in RUN.findall(value))


def texts(value, where=""):
    """Every text inside an entry, with the field it stands in: the entry is open, so a secret can sit
    in `source`, in a field this lint does not know, or deeper."""
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (str, int, float)):
        # Searched together with the name of its field, so `"password": "..."` reads like `password: ...`.
        yield where, f"{where.rsplit('.', 1)[-1]}: {value}" if where else str(value)
    elif isinstance(value, dict):
        for key, inner in value.items():
            yield from texts(inner, f"{where}.{key}" if where else str(key))
    elif isinstance(value, list):
        for inner in value:
            yield from texts(inner, where)


def parse_ts(v) -> "datetime | None":
    if not v or not v.strip():
        return None
    s = v.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--store", required=True, help="memory store JSON")
    ap.add_argument("--max-age-days", type=S.option(MAX_AGE_DAYS), default=180, help="flag entries older than this")
    ap.add_argument("--max-entries", type=S.option(MAX_ENTRIES), default=500, help="store-size cap")
    ap.add_argument("--now", help="ISO timestamp treated as 'now' (default: real now)")
    args = ap.parse_args()

    doc = S.json_file(args.store, STORE)
    entries = doc["entries"] if isinstance(doc, dict) else doc

    now = parse_ts(args.now) if args.now else datetime.now(timezone.utc)
    if now is None:
        raise S.Damaged(f"--now: not a valid ISO timestamp: {args.now!r}")

    violations: list[str] = []
    seen: dict[str, str] = {}

    for e in entries:
        eid = e.get("id", "<no-id>")
        text = e.get("text", "")

        # 1. provenance
        if not e.get("source", "").strip():
            violations.append(f"{eid}: no 'source' — a fact with no origin can't be trusted or retired on cause")

        # 2. freshness
        ts = parse_ts(e.get("updated") or e.get("created"))
        if ts is None:
            violations.append(f"{eid}: no valid 'updated'/'created' timestamp — staleness can't be assessed")
        else:
            # Compared as exact spans of time: 36 hours is more than 1 day. Only the figure shown is rounded.
            age = now - ts
            if -age > timedelta(days=1):
                violations.append(f"{eid}: dated {-age.total_seconds() / 86400:.1f}d in the future — "
                                  f"the date cannot be right, so its age is unknown")
            elif age > timedelta(days=args.max_age_days):
                violations.append(f"{eid}: {age.total_seconds() / 86400:.1f}d old (> {args.max_age_days}d) "
                                  f"and un-reviewed — re-verify or retire")

        # 3. known secret formats and e-mail addresses, in every text of the entry
        found: list[str] = []
        for where, value in texts(e):
            labels = [label for rx, label in SECRETS if rx.search(value)]
            if long_mixed(value) and not any("key" in label or "oken" in label for label in labels):
                labels.append(LONG_MIXED)
            for label in labels:
                hit = f"{label} in '{where}'"
                if hit not in found:
                    found.append(hit)
        if found:
            violations.append(f"{eid}: contains {', '.join(found)} — keep secrets in a vault, a reference in memory")

        # 4. trust labels: what may steer behaviour needs a label known as trusted
        trust = e.get("trust", "").lower()  # letter case aside, a label is known only exactly as written
        etype = e.get("type", "").lower()
        if etype not in NOT_AUTHORITATIVE and trust not in TRUSTED:
            known = "/".join(TRUSTED)
            kind = f"stored as {etype!r}" if etype in AUTHORITATIVE else (
                f"type {etype!r} is not one this lint knows, so it is treated as a fact," if etype else
                "has no 'type', so it is treated as a fact,")
            external = " (its source is a URL)" if EXTERNAL.search(e.get("source", "")) else ""
            if trust in UNTRUSTED:
                violations.append(
                    f"{eid}: sourced from {trust!r} but {kind} — untrusted "
                    f"content must not be recorded as an authoritative fact")
            elif trust:
                violations.append(f"{eid}: {kind} but its trust label {trust!r} is not a known trusted label "
                                  f"({known}){external} — unknown labels are reported, not accepted")
            else:
                violations.append(f"{eid}: {kind} but has no 'trust' label{external} — "
                                  f"label it {known} after checking, or type it 'note'")

        # store-level: exact duplicate
        norm = " ".join(text.split()).lower()
        if norm and norm in seen:
            violations.append(f"{eid}: duplicate text of {seen[norm]} — dedupe to bound growth")
        elif norm:
            seen[norm] = eid

    if len(entries) > args.max_entries:
        violations.append(
            f"store has {len(entries)} entries (> cap {args.max_entries}) — "
            f"distill and retire; unbounded memory drowns recall")

    print(f"Linted {len(entries)} memory entr(ies) (max age {args.max_age_days}d, cap {args.max_entries}).")
    if violations:
        print(f"\n{len(violations)} violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    if not entries:
        print("The store has no entries: nothing was checked.")
        return 0
    print("✅ No violations: every entry has a source and a date within the limit, no known secret format "
          "or e-mail address was found, and every fact, rule or policy carries a trusted label. "
          "This is a list of known forms and the writer's own labels, not proof that the store is clean.")
    return 0


if __name__ == "__main__":
    S.run(main)
