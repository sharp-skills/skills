#!/usr/bin/env python3
"""
pin_check — check that a model manifest declares pinned model choices.

"Changing anything changes everything." A model identifier that can resolve to
different weights tomorrow is an undeclared dependency: the system's behaviour
changes with no commit, no review, and no way to bisect. This checker reads a
model manifest — one entry per place a model is chosen — and refuses four
declarations that make a version change hard to notice (a fifth with --strict).

The pin test: if `model` and `resolved` differ, you asked for an alias and the
provider picked; that is floating, whatever the naming scheme. Equal is not proof:
a provider that repeats the alias back makes them equal too. `model` is also
searched for a short list of known floating forms: a name that ends in the word
`latest`, `newest` or `stable`, or holds a range sign such as `*` or `>=`.

Usage:
  pin_check.py --manifest models.json [--strict] [--quiet]

Exit codes:
  0  no violation in the declarations
  1  at least one violation
  2  usage / unreadable / malformed input (fail loud, never silently pass)

stdlib only, offline. It inspects the declaration, not the provider, so it needs no
credentials or network. It does not open the probe set (a file that does not exist
passes), does not compare `runtime` with what is installed, and calls no model.
"""

import argparse
import re
import unicodedata

import strict_read as S

# The manifest is this skill's own file: closed. A key whose name is misspelt would otherwise read as
# "not declared", or be skipped. Keys that begin with "_" are notes for people.
COMPONENT = S.record(
    {"id": S.line, "model": S.line, "resolved": S.line},
    {"probe_set": S.path_glob, "upgrade": S.line, "compare": S.line, "pinned_at": S.line,
     "runtime": S.nullable(S.record(optional={"client": S.line, "version": S.line})),
     "_why": S.document, "_fails_because": S.document})
# An empty manifest would pass every check while pinning nothing.
MANIFEST = S.record({"components": S.list_of(COMPONENT, 1)}, {"_note": S.document})

# Marks of an identifier that resolves at call time rather than at pin time. A list of known forms:
# another spelling passes. A word counts only as the last run of letters and digits in the name
# (vendor-large-latest, model:stable, also with a space or a dot after it), so an exact name that merely contains it (stable-diffusion-3.5-large@abc123) is
# not flagged; a sign counts anywhere.
FLOATING_WORDS = ("latest", "newest", "stable", "dev")
FLOATING_SIGNS = ("*", "^", "~", ">=", "<=")

# Upgrade policies that keep a human or a shadow run between a new release and
# production. Anything else means a release reaches users unmeasured.
SAFE_UPGRADE = {"shadow", "manual"}

# Comparison methods. Score-only comparison is the documented trap: deltas stay
# flat while behaviour shifts enough that users notice.
TRAJECTORY_COMPARE = {"trajectory", "trajectory+score"}


def floating_marker(identifier):
    """Return the floating marker found in an identifier, or None."""
    low = unicodedata.normalize("NFKC", identifier).casefold()
    parts = re.findall(r"[^\W_]+", low)      # runs of letters and digits: what stands around or between them
    if parts and parts[-1] in FLOATING_WORDS:   # (space, dot, underscore, any other sign) cannot hide a word
        return parts[-1]
    for marker in FLOATING_SIGNS:
        if marker in low:
            return marker
    return None


def check_component(comp, index, strict):
    """Yield human-readable violations for one manifest entry."""
    where, model, resolved = comp["id"], comp["model"], comp["resolved"]

    # 1. Pinned — the name you request is the artifact you got.
    marker = floating_marker(model)
    if marker:
        yield (
            f"{where}: model '{model}' contains the floating marker '{marker}' — it "
            f"resolves at call time, so the weights can change with no commit"
        )
    elif model != resolved:
        yield (
            f"{where}: model '{model}' resolved to '{resolved}' — you named an alias "
            f"and the provider chose; pin the resolved identifier instead"
        )

    # 2. A frozen probe set — without one there is nothing to compare against.
    if "probe_set" not in comp:
        yield (
            f"{where}: no probe_set — a version change cannot be detected without a "
            f"frozen set of inputs to replay against both versions"
        )

    # 3. Upgrade policy — a release must not reach users unmeasured.
    upgrade = comp.get("upgrade")
    if upgrade not in SAFE_UPGRADE:
        got = upgrade if upgrade is not None else "not declared"
        yield (
            f"{where}: upgrade policy is {got} — must be 'shadow' (run the new version "
            f"beside the old on the probe set) or 'manual'; anything else ships an "
            f"unmeasured model to users"
        )

    # 4. The runtime is part of the pin. Swapping a model can force a toolchain
    #    upgrade — an older CLI/SDK can reject a newer model outright.
    if "runtime" not in comp:
        yield (
            f"{where}: runtime not declared — write the client/CLI/SDK version that was "
            f"verified with this model, or an explicit null if there genuinely is none. "
            f"A model swap can be blocked by a toolchain that predates it"
        )
    elif comp["runtime"] is not None:
        version = comp["runtime"].get("version")
        marker = floating_marker(version) if version else None
        if version is None:
            yield (
                f"{where}: runtime has no version — a runtime without an exact version is not "
                f"pinned; write the version that was verified, or null if there is no runtime"
            )
        elif marker or not any(ch.isdigit() for ch in version):
            yield (
                f"{where}: runtime version '{version}' is not an exact version"
                + (f" (floating marker '{marker}')" if marker else " (it holds no number)")
                + " — it can change with no commit"
            )

    # 5. (--strict) How versions get compared.
    if strict:
        compare = comp.get("compare")
        if compare not in TRAJECTORY_COMPARE:
            got = compare if compare is not None else "not declared"
            yield (
                f"{where}: compare is {got} — score-only comparison misses behaviour "
                f"change; declare 'trajectory' and diff what the agent actually did"
            )


def main():
    parser = argparse.ArgumentParser(
        description="Check the declarations in a model manifest: pin, probe set named, upgrade policy, runtime key."
    )
    parser.add_argument("--manifest", required=True, help="path to the model manifest JSON")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="also require compare: trajectory or trajectory+score",
    )
    parser.add_argument("--quiet", action="store_true", help="print the summary line only")
    args = parser.parse_args()

    components = S.json_file(args.manifest, MANIFEST)["components"]

    violations = []
    seen = set()

    for index, comp in enumerate(components):
        if comp["id"] in seen:
            raise S.Damaged(f"{args.manifest}: components[{index}].id: the id {comp['id']!r} is used twice")
        seen.add(comp["id"])

        violations.extend(check_component(comp, index, args.strict))

    if violations and not args.quiet:
        for violation in violations:
            print(f"  ✗ {violation}")

    count = len(violations)
    if count:
        print(f"pin_check: {count} violation{'s' if count != 1 else ''} "
              f"across {len(components)} component(s)")
        return 1

    compared = "compare is trajectory-based" if args.strict else "compare not checked (--strict does)"
    print(f"pin_check: no violations in {len(components)} declared component(s): model equals resolved and holds no "
          f"known floating marker, probe set named, upgrade shadow or manual, runtime null or with a version "
          f"that holds a number and no known floating marker, {compared}. "
          f"Not checked: that the probe file exists, that the runtime version is the one installed")
    return 0


if __name__ == "__main__":
    S.run(main)
