#!/usr/bin/env python3
"""
autonomy_check — audit the grants that decide what an agent may do without asking.

Autonomy is not a setting, it is a position on a ladder, and the only defensible
way up is a track record a human produced. This checker reads a grant ledger —
one record per (action, resource, principal) — and refuses the six shapes that
let an agent hold authority nobody deliberately gave it.

The invariant everything else rests on: **an agent cannot grant itself.** If the
ledger can be written by the thing it governs, every other check is decoration.

Usage:
  autonomy_check.py --grants grants.jsonl [--min-streak N] [--strict] [--quiet]

Exit codes:
  0  every grant is earned, scoped and reviewable
  1  at least one violation
  2  usage / unreadable / malformed input (fail loud, never silently pass)

stdlib only, offline. It inspects the ledger, not the runtime, so any system that
can emit one JSON object per grant is supported.
"""

import argparse

import strict_read as S

# The ladder, lowest authority first. Each rung is a different answer to
# "what happens when the agent decides to act?"
RUNGS = ("observe", "propose", "ask", "act")

# Rungs at which the agent may cause an effect outside itself without a human
# looking at that specific instance first.
AUTONOMOUS = {"act"}

# Verdicts a human can return on a proposal. Only one of them is clean.
CLEAN_VERDICT = "accepted"

DEFAULT_MIN_STREAK = 10

# One grant of the ledger. A ledger may record more per grant (dates, notes), so other keys are left
# alone; the keys this check reads must be present where required and of these kinds. A verdict
# outside the known ones is damage: a typo must not read as a clean verdict, nor as an unclean one.
GRANT = S.record(
    {"grant_id": S.line, "action": S.line, "resource": S.line, "principal": S.line, "rung": S.line, "granted_by": S.line},
    {"evidence": S.record(optional={"scope": S.line, "verdicts": S.list_of(S.choice(CLEAN_VERDICT, "edited", "rejected", "ignored"))},
                          open=True),
     "side_effect": S.flag, "review_channel": S.record(optional={"name": S.line, "watched": S.flag}, open=True),
     "expires": S.line}, open=True)
MIN_STREAK = S.whole(1)


def trailing_clean_streak(verdicts):
    """Consecutive clean verdicts counting back from the most recent.

    Trailing, never total: the streak is evidence that the agent is trustworthy
    *now*. One edit resets it, which is the whole point — a counter that only
    accumulates rewards an agent for being right a long time ago.
    """
    streak = 0
    for verdict in reversed(verdicts):
        if verdict == CLEAN_VERDICT:
            streak += 1
        else:
            break
    return streak


def check_grant(grant, min_streak, strict):
    """Yield human-readable violations for one grant record."""
    where, action, resource, rung = grant["grant_id"], grant["action"], grant["resource"], grant["rung"]

    # 0. The rung has to be on the ladder at all.
    if rung not in RUNGS:
        yield (
            f"{where}: rung '{rung}' is not on the ladder "
            f"({', '.join(RUNGS)}) — an unrecognised rung is enforced by nothing"
        )
        return

    # 1. THE invariant: a grant is something a human hands over.
    granted_by = grant["granted_by"]
    if not granted_by.startswith("human:"):
        yield (
            f"{where}: granted_by is '{granted_by}' — authority must be conferred by a human "
            f"principal. An agent that can write this ledger has unbounded authority "
            f"regardless of what the rung says"
        )

    # 2. Autonomy is earned from a trailing run of clean human verdicts.
    evidence = grant.get("evidence", {})
    verdicts = evidence.get("verdicts", [])
    streak = trailing_clean_streak(verdicts)
    if rung in AUTONOMOUS and streak < min_streak:
        yield (
            f"{where}: rung '{rung}' with a trailing clean streak of {streak} "
            f"(needs {min_streak}) — promotion has to be paid for by a track record, "
            f"and one edited or rejected proposal resets the count"
        )

    # 3. The track record must belong to THIS grant.
    scope = evidence.get("scope")
    expected = f"{action}@{resource}"
    if rung in AUTONOMOUS and scope != expected:
        got = scope if scope is not None else "not declared"
        yield (
            f"{where}: evidence scope is {got} but this grant covers {expected} — "
            f"a record earned somewhere else is not evidence for acting here"
        )

    # 4. Scope: the same verb on two resources is two different risks.
    if resource == "*":
        yield (
            f"{where}: resource is '{resource}' — grants key on "
            f"(action, resource, principal). '{action}' against a harmless target and "
            f"against a consequential one are not the same permission"
        )

    # 5. A proposal rung that can cause an effect is a contradiction.
    if rung in ("observe", "propose") and grant.get("side_effect") is True:
        yield (
            f"{where}: rung '{rung}' with side_effect true — at this rung the agent "
            f"produces a proposal (a draft, a pull request, a queued item), never the "
            f"effect itself. Otherwise the rung guarantees nothing"
        )

    # 6. Asking in a channel nobody reads is not a safeguard.
    channel = grant.get("review_channel", {})
    if rung == "ask" and channel.get("watched") is not True:
        name = channel.get("name", "unnamed")
        yield (
            f"{where}: rung 'ask' routes to '{name}', which is not marked watched — "
            f"an approval request in an unwatched channel means the action never "
            f"happens. Either mark the channel watched, or move to a rung that "
            f"does not depend on someone looking"
        )

    # 7. (--strict) A grant with no review date drifts forever.
    if strict and "expires" not in grant:
        yield (
            f"{where}: no expires — authority granted once and never revisited "
            f"outlives the conditions that justified it"
        )


def main():
    parser = argparse.ArgumentParser(
        description="Audit an agent authority ledger: earned, scoped, human-granted, reviewable."
    )
    parser.add_argument("--grants", required=True, help="path to the grant ledger JSONL")
    parser.add_argument(
        "--min-streak",
        type=S.option(MIN_STREAK),
        default=DEFAULT_MIN_STREAK,
        help=f"clean verdicts required to hold an autonomous rung (default {DEFAULT_MIN_STREAK})",
    )
    parser.add_argument(
        "--strict", action="store_true", help="also require an expiry/review date on every grant"
    )
    parser.add_argument("--quiet", action="store_true", help="print the summary line only")
    args = parser.parse_args()

    # Malformed input must never pass quietly: the reader refuses it (exit 2).
    grants = S.json_lines(args.grants, GRANT, comments=True)
    if not grants:
        raise S.Damaged(f"{args.grants}: contains no grants — an empty ledger would pass "
                        f"every check while governing nothing")

    violations = []
    seen = set()

    for grant in grants:
        ident = grant["grant_id"]
        if ident in seen:
            raise S.Damaged(f"{args.grants}: duplicate grant_id '{ident}'")
        seen.add(ident)
        violations.extend(check_grant(grant, args.min_streak, args.strict))

    if violations and not args.quiet:
        for violation in violations:
            print(f"  ✗ {violation}")

    count = len(violations)
    if count:
        print(f"autonomy_check: {count} violation{'s' if count != 1 else ''} "
              f"across {len(grants)} grant(s)")
        return 1

    print(f"autonomy_check: {len(grants)} grant(s) earned, scoped and reviewable")
    return 0


if __name__ == "__main__":
    S.run(main)
