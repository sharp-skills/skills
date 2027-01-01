#!/usr/bin/env python3
"""Lint an agent's persistent memory store: a closed list of checks for the four ways memory rots.

This is a READ-ONLY lint of a finished JSON file in the shape below. It reports;
it does not block a write, expire, retire or change anything. A gate at write
time is yours to build (see the reference); this file's rules are a start.

What it reads is a closed list: the table "What this check reads" in SKILL.md,
one case in examples/cases.json per row. In short, per entry:

  1. PROVENANCE: `source` is there and not blank. What it says is not verified.

  2. FRESHNESS: `updated` (or, if that is absent or empty, `created`) is a date
     in one of the forms of DATE below, not older than --max-age-days and not
     more than a day in the future. A date in another form is reported as not
     read. There is one limit for the whole store.

  3. KNOWN SECRET FORMATS: the forms in SECRETS, a long mixed string and an
     e-mail address, searched in each field name and each text or number value
     of the entry, nested ones too. Nothing else is searched for, so a clean run
     says "no listed secret form found", not that there is no secret.

  4. TRUST LABELS: an entry whose type is not `note`, `project` or `reference`
     must carry the trust label `verified` or `trusted`. The label is the
     writer's own word: whether the content was verified is not checked.

Store-level: two entries with the same text, and more entries than --max-entries.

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
from typing import Optional

import strict_read as S

# The store is what this lint inspects, and other tools write it, so an entry may carry more than is
# read here. A field that is missing, empty or not a date is a finding; a field of the wrong type
# (a number for a text, an entry that is not an object) is bad input.
ENTRY = S.record(optional={"id": S.line, "text": S.document, "source": S.document, "updated": S.document,
                           "created": S.document, "trust": S.document, "type": S.document}, open=True)
STORE = S.one_of(S.record({"entries": S.list_of(ENTRY)}, open=True), S.list_of(ENTRY))
MAX_AGE_DAYS = S.whole(0)
MAX_ENTRIES = S.whole(0)

# The date forms that are read, and no others: `2026-06-01`, or a date, a `T` or one blank, and a time
# `12:00` or `12:00:00` with an optional fraction of a second, then nothing (read as UTC), `Z` or an
# offset `+02:00`. Spelt out here and not left to datetime.fromisoformat, which reads more forms on a
# newer Python than on an older one.
DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})"
                  r"(?:[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]{1,6})[0-9]*)?)?(Z|[+-][0-9]{2}:[0-9]{2})?)?")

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


HIDDEN = "<hidden>"


def shown(text: str) -> str:
    """A piece of the store as a message may print it: a field name, an id, a label, a date. If it
    holds one of the listed secret forms or an e-mail address, it is not printed."""
    return HIDDEN if long_mixed(text) or any(rx.search(text) for rx, _ in SECRETS) else text


def texts(value, where="", name=""):
    """(where it stands, the text to search) for each field name and each text or number inside an
    entry; `where` is for printing, so a field name that is itself a find is hidden in it. The entry: the entry is open, so a secret can sit in `source`, in a field this lint does not know, or
    deeper. true, false and null hold nothing to search; the name of their field is still searched."""
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (str, int, float)):
        # Searched together with the whole name of its field, so `"password": "..."` reads like
        # `password: ...`.
        yield where, f"{name}: {value}" if name else str(value)
    elif isinstance(value, dict):
        for key, inner in value.items():
            inside = f"{where}.{shown(key)}" if where else shown(key)
            yield inside, key
            yield from texts(inner, inside, key)
    elif isinstance(value, list):
        for inner in value:
            yield from texts(inner, where, name)


def parse_ts(v: Optional[str]) -> Optional[datetime]:
    """The moment a date in one of the forms of DATE names; None for anything else, and for a date
    that does not exist (30 February, 25 o'clock). Blanks around it are ignored; of a fraction of a
    second, six digits are used."""
    m = DATE.fullmatch(v.strip()) if v else None
    if not m:
        return None
    year, month, day, hour, minute, second, fraction, zone = m.groups()
    offset = timedelta(0)
    if zone and zone != "Z":
        offset = timedelta(hours=int(zone[1:3]), minutes=int(zone[4:6])) * (-1 if zone[0] == "-" else 1)
    try:
        return datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0),
                        int((fraction or "").ljust(6, "0")), timezone(offset)).astimezone(timezone.utc)
    except (ValueError, OverflowError):  # no such day or hour, or outside the years 1 to 9999 in UTC
        return None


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
        raise S.Damaged(f"--now: not a valid ISO timestamp: {args.now!r} (forms read: 2026-06-01, "
                        f"2026-06-01T12:00:00, with Z or +02:00 after the time)")

    try:
        limit = timedelta(days=args.max_age_days)
    except OverflowError:  # more days than a span of time can hold: no entry is older than that
        limit = timedelta.max

    violations: list[str] = []
    seen: dict[str, str] = {}

    for e in entries:
        eid = shown(e.get("id", "<no-id>"))
        text = e.get("text", "")

        # 1. provenance
        if not e.get("source", "").strip():
            violations.append(f"{eid}: no 'source' — a fact with no origin can't be trusted or retired on cause")

        # 2. freshness
        stamp = e.get("updated") or e.get("created")
        ts = parse_ts(stamp)
        if ts is None:
            what = f" ({shown(stamp.strip())[:40]!r} is not in a form this lint reads)" if stamp and stamp.strip() else ""
            violations.append(f"{eid}: no valid 'updated'/'created' timestamp{what} — staleness can't be assessed")
        else:
            # Compared as exact spans of time: 36 hours is more than 1 day. Only the figure shown is rounded.
            age = now - ts
            if -age > timedelta(days=1):
                violations.append(f"{eid}: dated {-age.total_seconds() / 86400:.1f}d in the future — "
                                  f"the date cannot be right, so its age is unknown")
            elif age > limit:
                violations.append(f"{eid}: {age.total_seconds() / 86400:.1f}d old (> {args.max_age_days}d) "
                                  f"and un-reviewed — re-verify or retire")

        # 3. the listed secret forms and e-mail addresses, in each field name and each text or number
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
        trust_shown, etype_shown = shown(trust), shown(etype)
        if etype not in NOT_AUTHORITATIVE and trust not in TRUSTED:
            known = "/".join(TRUSTED)
            kind = f"stored as {etype_shown!r}" if etype in AUTHORITATIVE else (
                f"type {etype_shown!r} is not one this lint knows, so it is treated as a fact," if etype else
                "has no 'type', so it is treated as a fact,")
            external = " (its source is a URL)" if EXTERNAL.search(e.get("source", "")) else ""
            if trust in UNTRUSTED:
                violations.append(
                    f"{eid}: sourced from {trust_shown!r} but {kind} — untrusted "
                    f"content must not be recorded as an authoritative fact")
            elif trust:
                violations.append(f"{eid}: {kind} but its trust label {trust_shown!r} is not a known trusted label "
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
    print("✅ No violations: each entry has a source and a date within the limit, no listed secret form "
          "or e-mail address was found, and each entry that is not a note, project or reference carries "
          "a trusted label. Only the forms listed under \"What this check reads\" in SKILL.md are read: "
          "a secret in another form is not seen, and a label is the writer's own word.")
    return 0


if __name__ == "__main__":
    S.run(main)
