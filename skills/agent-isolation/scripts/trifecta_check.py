#!/usr/bin/env python3
"""Check a hand-written session manifest against the lethal-trifecta rule and its
companions. It reads declarations: it inspects no running session and blocks nothing.

Running an agent inside a sandbox/VM protects your host and network — it does
NOT protect the accounts you log in *inside* it. The agent drives those sessions
as you. Stealing data needs three capabilities in the SAME session at once:

  1. SENSITIVE  — a logged-in account or credential with real value.
  2. UNTRUSTED  — it ingests content an attacker can author (a web page, an
                  inbound DM/email). This is where the injection arrives.
  3. EXFIL      — a channel to send data out (send mail/DM, HTTP POST, publish; a
                  logged-in browser too: it submits forms and opens any address).

Hold all three and an injected instruction hidden in untrusted content can read
the sensitive account and send it out. Remove ANY one leg and that theft is
blocked; an injection can still misuse an account that can write, which is why
check B wants a human approval for such an account. The primary rule is: never
let one session carry all three legs — SPLIT SESSIONS.

Checks over a sessions manifest:

  A. TRIFECTA   — no session declares sensitive + untrusted + exfil at once.
  B. APPROVAL   — a session that declares an irreversible action (IRREVERSIBLE
                  below) or an account that can act by itself (WRITE_ACCOUNTS)
                  must say approval_required: true. Only the flag is read, not
                  whether a human is really asked. An approved session that holds
                  such an account together with untrusted input is not flagged,
                  except logged_in_browser, which completes the trifecta.
  C. IDENTITY   — every session names an identity, and none is on your
                  forbidden_identities list (your primary email, bank, password
                  manager, work SSO), compared without regard to letter case
                  or blanks at either end. The
                  agent uses its OWN scoped identity; master accounts never go in
                  the box. Without the list, identities are not compared.
  D. CLASSIFIED — every session lists its capabilities, and every name is known
                  to this script. What the manifest leaves out is not seen.

Manifest shape (sessions.json):
  {"forbidden_identities": ["owner-primary-email", "owner-bank"],
   "sessions": {
     "reader":  {"identity": "agent-scoped", "approval_required": false,
                 "capabilities": ["web_read", "inbound_dm"]},
     "operator":{"identity": "agent-scoped", "approval_required": true,
                 "capabilities": ["logged_in_browser", "send_dm"]}}}

The manifest is read strictly: approval_required must be true or false, capabilities a list of
names, an identity a name. Anything else is bad input, never "no approval needed". So is a key
this script does not know (`tools` written for `capabilities`), unless it begins with "_": that
is a note for people.

Exit codes: 0 = no listed fault in the manifest, 1 = violations, 2 = bad input. Stdlib only.
"""

from __future__ import annotations

import argparse
import sys

import strict_read as S

# The manifest may carry notes for people (keys that begin with "_"), so its records are open to
# those; any other unknown key is refused in main(). A session that states no identity or no
# capabilities is a finding, not bad input.
SESSION = S.record(optional={"identity": S.line, "approval_required": S.flag, "capabilities": S.list_of(S.line)},
                   open=True)
MANIFEST = S.record({"sessions": S.mapping(SESSION)}, {"forbidden_identities": S.list_of(S.line)}, open=True)

# Each capability maps to the leg (or legs) it grants a session.
SENSITIVE = "sensitive"
UNTRUSTED = "untrusted"
EXFIL = "exfil"

TOOL_LEGS = {
    # sensitive: a logged-in account / credential with real value
    "logged_in_browser": {SENSITIVE, EXFIL},    # it submits forms and opens any address
    "email_account": {SENSITIVE},
    "bank_account": {SENSITIVE},
    "password_manager": {SENSITIVE},
    "cloud_admin": {SENSITIVE},
    "api_token_write": {SENSITIVE},
    # untrusted: ingests attacker-authorable content
    "web_read": {UNTRUSTED},
    "inbound_dm": {UNTRUSTED},
    "inbound_email": {UNTRUSTED},
    "rss_feed": {UNTRUSTED},
    # exfil / outward action
    "send_email": {EXFIL},
    "send_dm": {EXFIL},
    "http_post": {EXFIL},
    "publish": {EXFIL},
    # legs-free capabilities (read-only, no account, no send)
    "calculator": set(),
    "code_exec_sandboxed": set(),
    "local_scratch": set(),
}

# Capabilities whose use is irreversible and so require a human gate.
IRREVERSIBLE = {"send_email", "send_dm", "http_post", "publish",
                "payment", "delete_data", "security_change"}
# Accounts that can pay, delete, change or send by themselves: holding one is being able to act
# irreversibly, so it needs the same gate.
WRITE_ACCOUNTS = {"logged_in_browser", "bank_account", "cloud_admin", "api_token_write"}
NEEDS_APPROVAL = IRREVERSIBLE | WRITE_ACCOUNTS


def known_keys(record: dict, known: tuple, place: str) -> None:
    """Refuse a key that is neither known nor a note: a misspelt key must not read as "not declared"."""
    for key in record:
        if key not in known and not key.startswith("_"):
            raise S.Damaged(f"{place}{key}: is not a known key (known: {', '.join(known)}; "
                            f"a note for people begins with \"_\")")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", required=True, help="sessions manifest JSON that you wrote")
    args = ap.parse_args()

    man = S.json_file(args.manifest, MANIFEST)
    sessions = man["sessions"]
    if not sessions:
        raise S.Damaged(f"{args.manifest}: sessions: must name at least one session")
    known_keys(man, ("sessions", "forbidden_identities"), f"{args.manifest}: ")
    for sid, s in sessions.items():
        known_keys(s, ("identity", "approval_required", "capabilities"), f"{args.manifest}: sessions.{sid}.")
    forbidden = {f.strip().casefold() for f in man.get("forbidden_identities", [])}

    violations: list[str] = []

    for sid, s in sorted(sessions.items()):
        caps = s.get("capabilities", [])
        if "capabilities" not in s:
            violations.append(
                f"{sid}: no capabilities declared — its legs and actions are unknown; "
                f"list them, or write [] if it has none.")
        legs: set[str] = set()
        for cap in caps:
            # D. every capability must be classified
            if cap not in TOOL_LEGS and cap not in IRREVERSIBLE:
                violations.append(
                    f"{sid}: capability {cap!r} is unclassified — classify it "
                    f"(it might grant a leg you're not counting)")
                continue
            legs |= TOOL_LEGS.get(cap, set())

        # A. lethal trifecta
        if {SENSITIVE, UNTRUSTED, EXFIL} <= legs:
            violations.append(
                f"{sid}: LETHAL TRIFECTA — this session holds sensitive access, "
                f"untrusted input, AND an exfil channel at once; an injection in "
                f"untrusted content can read the account and send it out. Split "
                f"it: move untrusted-reading to a session with no sensitive "
                f"account and no send capability.")

        # B. human-in-the-loop on irreversible actions
        irreversible_here = sorted(set(caps) & NEEDS_APPROVAL)
        if irreversible_here and not s.get("approval_required", False):
            violations.append(
                f"{sid}: can take irreversible action(s) through {irreversible_here} "
                f"without approval_required:true — a human must confirm sends, "
                f"payments, deletions, publishes, and security changes.")

        # C. forbidden identity
        ident = s.get("identity")
        if ident is not None and ident.strip().casefold() in forbidden:
            violations.append(
                f"{sid}: runs as forbidden identity {ident!r} — master/primary "
                f"accounts (bank, primary email, password manager, work SSO) "
                f"must never be handed to the agent; use a scoped agent identity.")
        elif ident is None:
            violations.append(
                f"{sid}: no identity declared — state whose credentials this "
                f"session runs as so it can be checked against forbidden ones.")

    print(f"Checked {len(sessions)} session(s).")
    if violations:
        print(f"\n{len(violations)} violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    gated = sum(bool(set(s["capabilities"]) & NEEDS_APPROVAL) for s in sessions.values())
    identity = (f"no identity is on the forbidden list ({len(forbidden)} name(s), letter case ignored)"
                if forbidden else "no forbidden_identities listed, so identities were not compared")
    print("✅ No listed fault in the manifest: every capability name is known; no session declares all three "
          f"trifecta legs; {gated} session(s) declare an irreversible action or an account that can act by "
          f"itself, each with approval_required: true; {identity}.")
    return 0


if __name__ == "__main__":
    S.run(main)
