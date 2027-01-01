#!/usr/bin/env python3
"""
autonomy_check — audit the grants that say what an agent may do without asking.

Autonomy is not a setting, it is a position on a ladder, and the only defensible
way up is a track record a human produced. This checker reads a grant ledger that
people keep — one record per (action, resource, principal) — and lists the grants
that break one of its rules:

  1. granted_by does not name a human (`human:<name>`)
  2. an `act` grant without a long enough trailing run of clean verdicts
  3. an `act` grant whose evidence is for another action, resource or principal,
     or does not say whose it is
  4. an action, resource or principal that is not one plain name: a wildcard or any
     other character outside letters, digits and . _ - / : @ # and space, a known
     catch-all word (all, any, ...: a list of known words, not a judgement) as the
     name or as one part of it, a name that ends in a separator, a blank at either end
  5. an `observe` or `propose` grant recorded with side_effect true
  6. an `ask` grant whose review channel is not marked watched
  7. an `expires` date that has passed on the day of the check (--now, default today)
  8. (--strict) no `expires` at all

It reads what the ledger says. It does not check that the ledger is true, that the
named human exists, that a plain name is a narrow target, or what the agent does at
run time; it promotes nobody and stops nothing.

Usage:
  autonomy_check.py --grants grants.jsonl [--min-streak N] [--strict] [--now YYYY-MM-DD] [--quiet]

Exit codes:
  0  none of the listed violations was found
  1  at least one violation
  2  usage / unreadable / malformed input (never a silent pass): also an `expires`
     that is not exactly a day written YYYY-MM-DD (a timestamp is not read), and two grants for the same (action, resource, principal)

stdlib only, offline. It inspects the ledger, not the runtime, so any system that
can emit one JSON object per grant is supported.
"""

import argparse
import datetime
import re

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

# What may stand in an action, a resource or a principal: one plain name.
PLAIN = ". _-/:@#"
SEPARATORS = "./:@"
# Words that mean "everything" when they are the whole name or one part of it. A list of known
# forms: a word that is not here is not thereby narrow.
CATCH_ALL = ("all", "any", "anything", "everything", "anyone", "everyone")


class _Day(S.Shape):
    """A day written YYYY-MM-DD and nothing else; returned as a date. The value is read whole: a
    timestamp, a blank around it or any other form is refused, not cut down to its first ten signs."""
    def __call__(self, value, place=""):
        S.line(value, place)
        try:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                raise ValueError
            return datetime.date.fromisoformat(value)
        except ValueError:
            raise S.Damaged("%s: is %r, which is not a day written YYYY-MM-DD (a time of day is not read)"
                            % (place, value[:40])) from None


DAY = _Day()


def day_option(text):
    try:
        return DAY(text, "value")
    except S.Damaged:
        raise argparse.ArgumentTypeError("%r is not a day written YYYY-MM-DD" % text[:40]) from None

# One grant of the ledger. A ledger may record more per grant (dates, notes), so other keys are left
# alone; the keys this check reads must be present where required and of these kinds. A verdict
# outside the known ones is damage: a typo must not read as a clean verdict, nor as an unclean one.
GRANT = S.record(
    {"grant_id": S.line, "action": S.line, "resource": S.line, "principal": S.line, "rung": S.line, "granted_by": S.line},
    {"evidence": S.record(optional={"scope": S.line, "principal": S.line, "verdicts": S.list_of(S.choice(CLEAN_VERDICT, "edited", "rejected", "ignored"))},
                          open=True),
     "side_effect": S.flag, "review_channel": S.record(optional={"name": S.line, "watched": S.flag}, open=True),
     "expires": DAY}, open=True)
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


def not_one_target(value):
    """Why `value` cannot be taken as the name of one target, or None."""
    odd = sorted({ch for ch in value if not (ch.isalnum() or ch in PLAIN)})
    if odd:
        return "holds %s, so it may be a pattern rather than one name" % " ".join(repr(ch) for ch in odd)
    if value != value.strip():
        return "begins or ends with a blank"
    if value[-1] in SEPARATORS:
        return "ends in '%s', which names a group, not one target" % value[-1]
    word = next((part for part in re.split("[ %s]" % re.escape(SEPARATORS), value.lower()) if part in CATCH_ALL), None)
    return word and "holds the catch-all word '%s'" % word


def check_grant(grant, min_streak, strict, today):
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
    if not granted_by.startswith("human:") or not granted_by[len("human:"):].strip():
        yield (
            f"{where}: granted_by is '{granted_by}', not 'human:<name>' — authority must be conferred by a human "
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

    # 3. The track record must belong to THIS grant: same action, same resource, same principal.
    scope = evidence.get("scope")
    expected = f"{action}@{resource}"
    if rung in AUTONOMOUS and scope != expected:
        got = scope if scope is not None else "not declared"
        yield (
            f"{where}: evidence scope is {got} but this grant covers {expected} — "
            f"a record earned somewhere else is not evidence for acting here"
        )
    earned_by = evidence.get("principal")
    if rung in AUTONOMOUS and earned_by != grant["principal"]:
        got = earned_by if earned_by is not None else "not declared"
        yield (
            f"{where}: evidence principal is {got} but this grant is for {grant['principal']} — "
            f"a record another agent earned, or one that does not say whose it is, buys nothing here"
        )

    # 4. Scope: each of action, resource and principal names one target, not a pattern or "everything".
    for field in ("action", "resource", "principal"):
        reason = not_one_target(grant[field])
        if reason:
            yield (
                f"{where}: {field} is '{grant[field]}', which {reason} — grants key on "
                f"(action, resource, principal), and a grant that covers a harmless target and "
                f"a consequential one at once assessed neither"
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

    # 7. A date that has passed: the grant was due for review and is still in the ledger.
    if "expires" in grant and grant["expires"] < today:
        yield (
            f"{where}: expired on {grant['expires']} (checked as of {today}) — "
            f"renew it deliberately or take it out of the ledger"
        )

    # 8. (--strict) A grant with no review date drifts forever.
    if strict and "expires" not in grant:
        yield (
            f"{where}: no expires — authority granted once and never revisited "
            f"outlives the conditions that justified it"
        )


def main():
    parser = argparse.ArgumentParser(
        description="Audit a ledger of agent grants against a fixed list of rules: granted by a named human, "
                    "earned by a trailing run of clean verdicts on the same action, resource and principal, "
                    "one plain name per scope, no effect below `ask`, a watched channel for `ask`, not expired. "
                    "It reads what the ledger records; it does not check that the record is true."
    )
    parser.add_argument("--grants", required=True, help="path to the grant ledger JSONL")
    parser.add_argument(
        "--min-streak",
        type=S.option(MIN_STREAK),
        default=DEFAULT_MIN_STREAK,
        help=f"clean verdicts required to hold an autonomous rung (default {DEFAULT_MIN_STREAK})",
    )
    parser.add_argument(
        "--strict", action="store_true", help="also require an `expires` date on every grant"
    )
    parser.add_argument(
        "--now", type=day_option, default=datetime.date.today(), metavar="YYYY-MM-DD",
        help="the day the check is made as of: an `expires` before it is a violation (default: today)",
    )
    parser.add_argument("--quiet", action="store_true", help="print the summary line only")
    args = parser.parse_args()

    # Malformed input must never pass quietly: the reader refuses it (exit 2).
    grants = S.json_lines(args.grants, GRANT, comments=True)
    if not grants:
        raise S.Damaged(f"{args.grants}: contains no grants — an empty ledger would pass "
                        f"every check while governing nothing")

    violations = []
    seen, keys = set(), {}

    for grant in grants:
        ident = grant["grant_id"]
        if ident in seen:
            raise S.Damaged(f"{args.grants}: duplicate grant_id '{ident}'")
        seen.add(ident)
        key = (grant["action"], grant["resource"], grant["principal"])
        if key in keys:
            raise S.Damaged(f"{args.grants}: '{keys[key]}' and '{ident}' are both grants for {key[0]}@{key[1]} "
                            f"to {key[2]} — one record per (action, resource, principal), or the rung is ambiguous")
        keys[key] = ident
        violations.extend(check_grant(grant, args.min_streak, args.strict, args.now))

    if violations and not args.quiet:
        for violation in violations:
            print(f"  ✗ {violation}")

    count = len(violations)
    if count:
        print(f"autonomy_check: {count} violation{'s' if count != 1 else ''} "
              f"across {len(grants)} grant(s), as of {args.now}")
        return 1

    print(f"autonomy_check: no listed violation in {len(grants)} grant(s), as of {args.now}"
          f"{'' if args.strict else ' (a missing expires is reported only with --strict)'}. "
          f"Checked: what the ledger records, not whether it is true")
    return 0


if __name__ == "__main__":
    S.run(main)
