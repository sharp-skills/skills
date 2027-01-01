#!/usr/bin/env python3
"""Check that prompts are versioned artifacts, not files edited in place.

A prompt is production behavior. Change it silently and you've shipped a
behavior change with no version, no changelog, and no way back — and when a
run regresses, nothing tells you the prompt moved. This check treats prompts
like any other release artifact: each is pinned by a content hash, every
version carries a changelog, and a rollback target, if named, is a recorded
version.

Checks per prompt:

  1. PINNED     — the on-disk prompt's content hash equals the hash recorded for
     its active version. A mismatch means the file was edited without a version
     bump: the headline drift this skill prevents.
  2. ACTIVE     — the active version actually exists in the version history.
  3. CHANGELOG  — every version records a non-empty changelog line, so the
     history says *what changed and why*, not just *that* it changed.
  4. ROLLBACK   — rollback_to, if given, names a version in the history.

Not checked: the manifest holds hashes and one file per prompt, not the old
texts. Moving `active` back to an older version passes only once that version's
text is back in the file (from git, say); this check cannot tell whether that
text can still be found, nor whether a recorded hash was quietly replaced, nor
whether rollback_to differs from the active version.

Manifest (prompts.json):
  {"prompts": {
     "planner": {"active": "v3", "file": "planner.txt", "rollback_to": "v2",
                 "versions": {"v1": {"hash": "...", "changelog": "initial"},
                              "v2": {"hash": "...", "changelog": "edge case"},
                              "v3": {"hash": "<sha256 of planner.txt>",
                                     "changelog": "tighten constraints"}}}}}

Hashes are sha256 of the prompt file's bytes, hex. Paths resolve relative to the
manifest's directory. Exit codes: 0 = no violation in the four checks above,
1 = violations, 2 = bad input. Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import strict_read as S

# The manifest is this skill's own file: closed. What may be missing or empty is left to the checks
# below (a violation, exit 1); a value of the wrong kind is bad input (exit 2).
MANIFEST = S.record({"prompts": S.mapping(S.record(optional={
    "active": S.line, "file": S.path_glob, "rollback_to": S.line,
    "versions": S.mapping(S.record(optional={"hash": S.line, "changelog": S.document}))}))})


def sha256_file(path: Path) -> "str | None":
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", required=True, help="prompt version manifest JSON")
    args = ap.parse_args()

    mpath = Path(args.manifest)
    prompts = S.json_file(mpath, MANIFEST)["prompts"]
    if not prompts:
        raise S.Damaged(f"{mpath}: prompts: is empty")
    base = mpath.resolve().parent

    violations: list[str] = []

    for name, p in sorted(prompts.items()):
        versions = p.get("versions")
        if not versions:
            violations.append(f"{name}: no 'versions' history")
            continue
        active = p.get("active")

        # 2. active resolvable
        if active not in versions:
            violations.append(
                f"{name}: active version {active!r} is not in the version "
                f"history {sorted(versions)}")
        else:
            # 1. pin holds
            rec = versions[active].get("hash")
            fname = p.get("file")
            if fname is None:
                violations.append(f"{name}: no 'file' to hash")
            else:
                actual = sha256_file(base / fname)
                if actual is None:
                    violations.append(f"{name}: prompt file {fname!r} not readable")
                elif rec != actual:
                    violations.append(
                        f"{name}: file {fname!r} hash {actual[:12]}… != recorded "
                        f"{str(rec)[:12]}… for active {active!r} — the prompt was "
                        f"edited without a version bump")

        # 3. changelog on every version
        for ver, meta in sorted(versions.items()):
            if not meta.get("changelog", "").strip():
                violations.append(f"{name}:{ver}: empty changelog — record what changed and why")

        # 4. rollback target exists
        rb = p.get("rollback_to")
        if rb is not None and rb not in versions:
            violations.append(
                f"{name}: rollback_to {rb!r} is not a known version — a revert "
                f"would point at nothing")

    print(f"Checked {len(prompts)} prompt(s).")
    if violations:
        print(f"\n{len(violations)} violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    print("✅ No violation found: each prompt file's hash equals the hash recorded for its active version, "
          "every version has a changelog, each rollback_to given names a recorded version. "
          "Not checked: that an older version's text can still be found.")
    return 0


if __name__ == "__main__":
    S.run(main)
