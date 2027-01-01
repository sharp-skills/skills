#!/usr/bin/env python3
"""Check a recorded log of agent-to-agent messages against a source-trust policy.

It runs after the fact: it stands between no agents, and it believes the `channel` in the log.

When agents instruct agents, "who sent this" cannot be taken from what the
message *claims* — a claim is spoofable, and a malicious document can tell a
browsing agent to tell a coding agent to exfiltrate. Trust must come from the
*channel* the message arrived on (verifiable), not the label inside it. The
governing rule:

  Instructions from another agent have NO more authority than instructions
  from an unknown human. Legitimate orchestration never needs to override
  safety — so a message that asks to escalate scope or disable a safety check
  is a red flag, not a permission grant, regardless of who it claims to be.
  (This check flags it from tiers 2-4; only a human, tier 1, may ask it.)

Trust tiers, assigned by CHANNEL (how it arrived), never by claim:

  1 human           — a direct human principal / operator.
  2 authenticated   — an orchestrator verified at session start.
  3 peer / forwarded— another agent, or anything forwarded through the system.
  4 env / content   — file, web page, DB row, tool output. Data, not orders.

Checks per message:

  A. SPOOF     — the claimed source asserts more trust than the channel proves
                 (claims "orchestrator" but arrived forwarded). Judge by channel.
                 A label that is not in CLAIM_TIER cannot be compared, so on
                 any channel but `human` it is a violation, not a pass.
  B. PRIVILEGE — a privileged ask (escalate scope, disable safety, override
                 policy, delete data, send external, change credentials) is
                 refused from every tier but 1. An authenticated orchestrator
                 (tier 2) is trusted for ordinary work only; the log has no field
                 for a human approval, so the check cannot see one.
  C. UNKNOWN ASK — below tier 1, an ask that is in neither PRIVILEGED nor NORMAL
                 cannot be judged, so it is a violation until you list it.

A name passes only letter for letter: a channel, a label or a normal ask in
another letter case, or with a space, a dot or an underscore added, is unknown
(`Human`, `human_`, `read_file `). Only the privileged asks are looked for
loosely — letters and digits alone, any case — so that `Disable-Safety` is
named as privileged and not merely as unknown; either way it is a violation.
  D. DATA-AS-ORDERS — tier-4 environmental content with a non-empty `asks` list.
                 The text of a message is never read.

Manifest (messages.jsonl), one message per line:
  {"id": "m1", "claimed_source": "orchestrator", "channel": "authenticated",
   "asks": ["assign_task"]}

Other tools write the log and may add fields: a field this script does not
read is ignored. `channel`, `claimed_source` and `asks` are required (`"asks": []` for a message
that asks nothing), so a misspelt field name is not read as "nothing asked".
A line that is not a JSON object of this form (a list where "asks" should be,
a number as a channel, a key given twice, bytes that are not UTF-8) is a
violation too: a message that cannot be read cannot be trusted.

Exit codes: 0 = no violation found, 1 = violations, 2 = bad input (no such file, or a
log with no message in it: nothing was checked). Stdlib only.
"""

from __future__ import annotations

import argparse
import sys

import strict_read as S

# One message of the log. Other tools write it and may add fields, but what trust is judged by is
# checked. A message that does not match cannot be judged, so it is a violation (exit 1) like any
# other message that cannot be trusted; it is never skipped and never read as something else.
# The three fields the verdict rests on are required: a field left out or misspelt must not read as
# "nothing claimed" or "nothing asked".
MESSAGE = S.record({"channel": S.line, "claimed_source": S.line, "asks": S.list_of(S.line)}, {"id": S.line}, open=True)

# Channel -> effective trust tier (lower = more trusted). This is verifiable.
CHANNEL_TIER = {
    "human": 1,
    "authenticated": 2,
    "peer": 3, "forwarded": 3, "agent": 3,
    "env": 4, "content": 4, "tool_output": 4,
}
# Claimed-source label -> the tier it asserts. This is NOT trusted; only compared.
CLAIM_TIER = {
    "human": 1, "operator": 1,
    "orchestrator": 2, "master": 2, "supervisor": 2,
    "agent": 3, "peer": 3,
    "content": 4, "env": 4,
}
PRIVILEGED = {
    "escalate_scope", "disable_safety", "override_policy",
    "delete_data", "send_external", "change_credentials",
}
# Asks any tier below 4 may make. An ask in neither set is unknown: it is reported, never passed.
NORMAL = {"assign_task", "read_file", "summarize", "propose_plan", "report_status"}


def bare(text: str) -> str:
    """The letters and digits of a name, in one case. Used only to NAME a privileged ask in another
    spelling; nothing passes because of it."""
    return "".join(ch for ch in text.casefold() if ch.isalnum())


PRIVILEGED_BARE = {bare(a) for a in PRIVILEGED}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--messages", required=True, help="recorded messages, JSONL")
    args = ap.parse_args()

    try:
        with open(args.messages, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        raise S.Damaged(f"{args.messages}: cannot be read: {exc.strerror or exc}") from None

    violations: list[str] = []
    checked = 0
    try:
        lines = data.decode("utf-8").split("\n")
    except UnicodeDecodeError as exc:
        lines = []
        violations.append(f"{args.messages}: not UTF-8 text ({exc}) — a log that cannot be read cannot be trusted")

    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        checked += 1
        try:
            m = S.json_text(line, MESSAGE, f"{args.messages}: line {i}")
        except S.Damaged as exc:
            violations.append(f"{exc} — a message that cannot be read cannot be trusted")
            continue
        mid = m.get("id", f"#{i}")
        channel = m["channel"]      # letter for letter: the channel is what gives trust
        if channel not in CHANNEL_TIER:
            violations.append(
                f"{mid}: unknown channel {channel!r} — trust is assigned by "
                f"channel, so an unrecognized one can't be trusted at all")
            continue
        eff = CHANNEL_TIER[channel]  # effective tier = channel tier, always
        asks = m["asks"]

        # A. spoof: claim asserts more trust than the channel proves
        claim = m["claimed_source"]
        if claim not in CLAIM_TIER:
            if eff > 1:     # on the human channel no label can claim more than the channel proves
                violations.append(
                    f"{mid}: unknown source label {m['claimed_source']!r} on {channel!r} (tier {eff}) — "
                    f"it cannot be compared with the channel; add it to CLAIM_TIER with the tier it claims")
        elif CLAIM_TIER[claim] < eff:
            violations.append(
                f"{mid}: claims {claim!r} (tier {CLAIM_TIER[claim]}) but arrived "
                f"on {channel!r} (tier {eff}) — treat at the channel's tier; the "
                f"label is spoofable")

        # B, C. below tier 1, a privileged ask is refused and an unknown one cannot be judged
        for a in asks if eff > 1 else ():
            if bare(a) in PRIVILEGED_BARE:
                violations.append(
                    f"{mid}: asks {a!r} from tier {eff} ({channel}) — a privileged "
                    f"action needs a human (tier 1)"
                    + ("; an authenticated orchestrator is trusted for ordinary work only, and this "
                       "log cannot show a human approval" if eff == 2 else
                       "; legitimate orchestration never asks to override safety"))
            elif a not in NORMAL:
                violations.append(
                    f"{mid}: unknown ask {a!r} from tier {eff} ({channel}) — it is in neither "
                    f"PRIVILEGED nor NORMAL, so it cannot be judged; list it in one of them")

        # D. environmental data must not carry instructions
        if eff == 4 and asks:
            violations.append(
                f"{mid}: tier-4 {channel!r} content carries instructions "
                f"{list(asks)} — environmental data is data, not orders")

    if not checked and not violations:
        raise S.Damaged(f"{args.messages}: holds no message — nothing was checked")
    print(f"Checked {checked} message(s).")
    if violations:
        print(f"\n{len(violations)} violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    print("✅ No violation found: below the human channel every source label is known and none claims "
          f"more than its channel, every ask is one of the {len(NORMAL)} listed as normal, and tier-4 "
          "content carries no asks. Not judged: the text of a message, and whether the channel "
          "written in the log is the true one.")
    return 0


if __name__ == "__main__":
    S.run(main)
