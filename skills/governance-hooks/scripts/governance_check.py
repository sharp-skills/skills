#!/usr/bin/env python3
"""Harness-enforced governance checks for multi-agent systems.

Three checks over one JSON config (zones.json):

  no-touch        block writes/edits to protected globs
  secret-read /   block reads of secret-shaped paths and shell commands
  secret-cmd      that would dump them
  drift-snapshot/ detect governed config changing vs a reviewed snapshot
  drift-check

Plus `hook`: a ready pre-tool-use adapter that reads a tool-call JSON
({"tool_name": ..., "tool_input": {...}}) from stdin and applies the checks.

Exit convention (hook-native, deliberate — see SKILL.md design decision 1):
  0 = allow (for `hook`: including fail-open on its own failure — unparseable
      stdin, a damaged rule in the config, a bug in a check — with a WARNING on
      stderr, because a hook that blocks on its own failure wedges the session.
      Only the damaged part is skipped: a block a healthy rule calls for stands)
  2 = block, with an explanation for the model on stderr. Also, for every command
      including `hook`: the config is missing or cannot be read as a JSON object.
      Without rules nothing is guarded, so that is loud and blocking, not silent.
      Also, for every command but `hook`: anything in the config that does not
      match its declared shape (CONFIG below), named as `file: place: what`.

Stdlib only. Rules are data: edit zones.json, not this file.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import strict_read as S

# What this script reads. The config is this skill's own: closed, every rule of a declared kind.
RULES = {
    "no_touch": S.record({"path": S.path_glob}, {"reason": S.document}),
    "secret_globs": S.path_glob, "secret_cmd_patterns": S.pattern, "drift_files": S.relative_glob,
    "write_tools": S.line, "read_tools": S.line, "shell_tools": S.line,
}
SETTINGS = {"override_env": S.line}
CONFIG = S.record(optional=dict(SETTINGS, **{key: S.list_of(rule) for key, rule in RULES.items()}))
# The lock written by drift-snapshot: governed path -> digest.
LOCK = S.mapping(S.line, S.relative_glob)
# A tool call comes from the harness and carries more than the hook uses; what it uses is checked.
CALL_INPUT = {"file_path": S.path_glob, "notebook_path": S.path_glob, "command": S.document}
CALL = S.record(optional={"tool_name": S.line, "tool_input": S.record(optional=CALL_INPUT, open=True)}, open=True)

DEFAULT_CONFIG = {
    "override_env": "GOVERNANCE_OVERRIDE",
    "no_touch": [
        {"path": "config/registry.json", "reason": "single source of truth"},
        {"path": ".env*", "reason": "secrets"},
    ],
    "secret_globs": [
        ".env", ".env.*", "*.pem", "*.key", "*credentials*", "*secret*",
        "*apikey*", "*token*", "*.kdbx", "id_rsa*", "*.p12",
    ],
    "secret_cmd_patterns": [
        r"\bcat\b[^|;&]*\.env\b", r"\bcat\b[^|;&]*(secret|credential|apikey|token)",
        r"\benv\b\s*($|\|)", r"printenv", r"\bcat\b[^|;&]*id_rsa",
    ],
    "drift_files": [],
    "write_tools": ["Edit", "Write", "MultiEdit", "NotebookEdit"],
    "read_tools": ["Read"],
    "shell_tools": ["Bash"],
}


def read_rules(path: str | None, tolerant: bool) -> tuple[dict, list[str]]:
    """The rules to apply, and what is wrong with the config. A direct command is not `tolerant`: anything
    that does not match CONFIG ends it (exit 2). The hook is: it keeps every rule that matches its shape,
    and gets each damaged part named in the list. A damaged rule is never read as a rule that matches
    nothing without a word, and a list that is damaged as a whole guards nothing, not its default."""
    rules, errors = dict(DEFAULT_CONFIG), []
    if not path:
        return rules, errors
    if not tolerant:
        rules.update(S.json_file(path, CONFIG))
        return rules, errors
    for key, value in S.json_file(path, S.record(open=True)).items():       # not readable at all: exit 2
        try:
            if key in SETTINGS:
                rules[key] = None
                rules[key] = SETTINGS[key](value, key)
            elif key in RULES:
                rules[key] = []
                for number, rule in enumerate(S.list_of(S.anything)(value, key)):
                    try:
                        rules[key].append(RULES[key](rule, "%s[%d]" % (key, number)))
                    except S.Damaged as exc:
                        errors.append(str(exc))
            else:
                errors.append("%s: is not a known key" % key)
        except S.Damaged as exc:
            errors.append(str(exc))
    return rules, errors


def override_active(rules: dict) -> bool:
    return rules["override_env"] is not None and os.environ.get(rules["override_env"]) == "1"


def norm(path: str, root: Path) -> str:
    """Repo-relative, forward-slash form of a path for glob matching."""
    p = Path(path)
    try:
        p = p.resolve()
        p = p.relative_to(root.resolve())
    except (ValueError, OSError):
        pass
    return str(p).replace(os.sep, "/")


def check_no_touch(path: str, zone: dict, root: Path) -> str | None:
    rel = norm(path, root)
    base = rel.rsplit("/", 1)[-1]
    pattern = zone["path"]
    if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(base, pattern) \
            or fnmatch.fnmatch(rel, pattern.rstrip("/") + "/*"):
        return (f"BLOCKED no-touch zone: '{pattern}' ({zone.get('reason', 'protected')}). "
                f"Do not modify it directly — request a review/change through "
                f"the owner instead of retrying.")
    return None


def check_secret_read(path: str, pattern: str, root: Path) -> str | None:
    rel = norm(path, root)
    base = rel.rsplit("/", 1)[-1].lower()
    if fnmatch.fnmatch(rel.lower(), pattern.lower()) or fnmatch.fnmatch(base, pattern.lower()):
        return (f"BLOCKED secret read: '{rel}' matches '{pattern}'. "
                f"Secrets must not enter the conversation/log. If you need "
                f"a config key's NAME, grep for the key name instead of "
                f"reading the file.")
    return None


def check_secret_cmd(cmd: str, pattern: str) -> str | None:
    if re.search(pattern, cmd):
        return (f"BLOCKED secret-exposing command (matches /{pattern}/). "
                f"Command output would put secret values into the log.")
    return None


def judge(rules: dict, key: str, check, errors: list[str]) -> str | None:
    """Try every rule under `key`, each on its own, and return the first reason to block. A rule that
    fails while it is applied is added to `errors`; it never cancels a block another rule calls for,
    and the rules after a match are still tried, so a failure among them is reported too."""
    verdict = None
    for rule in rules[key]:
        try:
            reason = check(rule)
        except Exception as exc:
            errors.append(f"{key}: a rule failed on this input ({type(exc).__name__})")
            continue
        verdict = verdict or reason
    return verdict


def file_digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def drift_snapshot(rules: dict, root: Path, lock_path: str) -> int:
    files = rules["drift_files"]
    if not files:
        print("ERROR: config has no drift_files to snapshot", file=sys.stderr)
        return 2
    lock: dict = {}
    for pattern in files:
        try:
            matched = sorted(root.glob(pattern))
        except (ValueError, NotImplementedError) as exc:        # pathlib refuses some patterns outright
            raise S.Damaged(f"drift_files: the pattern {pattern!r} cannot be used: {exc}") from None
        for p in matched:
            if p.is_file():
                lock[norm(str(p), root)] = file_digest(p)
    if not lock:
        print("ERROR: drift_files matched nothing — refusing an empty snapshot "
              "(a guard over nothing is fail-open)", file=sys.stderr)
        return 2
    Path(lock_path).write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
    print(f"snapshot: {len(lock)} governed file(s) -> {lock_path}")
    return 0


def drift_check(root: Path, lock_path: str) -> int:
    lock = S.json_file(lock_path, LOCK)
    if not lock or any(not digest.startswith("sha256:") for digest in lock.values()):
        raise S.Damaged(f"{lock_path}: not a lock written by drift-snapshot (a non-empty object of path -> sha256 digest)")
    drifted: list[str] = []
    for rel, digest in sorted(lock.items()):
        p = root / rel
        if not p.is_file():
            drifted.append(f"{rel} (deleted)")
        elif file_digest(p) != digest:
            drifted.append(f"{rel} (modified)")
    if drifted:
        print("DRIFT in governed config (review or re-snapshot deliberately):",
              file=sys.stderr)
        for item in drifted:
            print(f"  ✗ {item}", file=sys.stderr)
        return 2
    print(f"no drift: {len(lock)} governed file(s) match the snapshot")
    return 0


def hook_decision(text: str, rules: dict, errors: list[str], root: Path) -> list[str]:
    """Reasons to block one tool call. A part of the call that does not match CALL is added to `errors`
    and treated as absent; it cannot cancel a block that the rest of the call earns."""
    if override_active(rules):
        return []
    try:
        data = S.json_text(text, S.record(open=True), "tool-call input")
    except S.Damaged as exc:
        errors.append(str(exc))
        return []

    def field(holder: dict, key: str, shape, place: str, absent):
        if key not in holder:
            return absent
        try:
            return shape(holder[key], place)
        except S.Damaged as exc:
            errors.append(f"tool-call input: {exc}")
            return absent

    tool = field(data, "tool_name", S.line, "tool_name", "")
    ti = field(data, "tool_input", S.record(open=True), "tool_input", {})
    target, command = "", ""
    for key in ("notebook_path", "file_path"):
        target = field(ti, key, CALL_INPUT[key], f"tool_input.{key}", target)
    writes, reads, shells = (tool in rules[k] for k in ("write_tools", "read_tools", "shell_tools"))
    blocks: list[str | None] = []
    if writes and target:
        blocks.append(judge(rules, "no_touch", lambda zone: check_no_touch(target, zone, root), errors))
    if (writes or reads) and target:
        blocks.append(judge(rules, "secret_globs", lambda glob: check_secret_read(target, glob, root), errors))
    if shells:
        command = field(ti, "command", CALL_INPUT["command"], "tool_input.command", "")
        blocks.append(judge(rules, "secret_cmd_patterns", lambda pat: check_secret_cmd(command, pat), errors))
    return [b for b in blocks if b]


def run_hook(rules: dict, errors: list[str], root: Path) -> int:
    """Pre-tool-use adapter: tool-call JSON on stdin -> 0 (allow) or 2 (block). Fail-open by design (see
    SKILL.md): when the hook itself fails and no rule called for a block, the operation is allowed, loudly."""
    errors = list(errors)
    try:
        blocks = hook_decision(S.text_file("-", "tool-call input"), rules, errors, root)
    except Exception as exc:
        blocks = []
        errors.append(f"tool-call input: {type(exc).__name__}: {str(exc)[:200]}")
    if errors:
        print(f"WARNING: governance hook: skipped a damaged part ({'; '.join(errors)}); fix the hook input or its config",
              file=sys.stderr)
    if blocks:
        print("\n".join(blocks), file=sys.stderr)
        return 2
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["no-touch", "secret-read", "secret-cmd",
                                        "drift-snapshot", "drift-check", "hook"])
    ap.add_argument("target", nargs="?", help="path (no-touch/secret-read) or command string (secret-cmd)")
    ap.add_argument("--config", help="zones.json (defaults are illustrative only)")
    ap.add_argument("--root", default=".", help="repo root for relative matching")
    ap.add_argument("--lock", default="governance.lock.json", help="drift lock file")
    args = ap.parse_args()

    rules, errors = read_rules(args.config, tolerant=args.command == "hook")
    root = Path(args.root)
    if args.command == "hook":
        return run_hook(rules, errors, root)
    if args.command == "drift-snapshot":
        return drift_snapshot(rules, root, args.lock)
    if args.command == "drift-check":
        return drift_check(root, args.lock)

    if not args.target:
        print("ERROR: this command needs a target argument", file=sys.stderr)
        return 2
    if override_active(rules):
        print("override active: allowed")
        return 0
    if args.command == "no-touch":
        msg = judge(rules, "no_touch", lambda zone: check_no_touch(args.target, zone, root), errors)
    elif args.command == "secret-read":
        msg = judge(rules, "secret_globs", lambda glob: check_secret_read(args.target, glob, root), errors)
    else:
        msg = judge(rules, "secret_cmd_patterns", lambda pat: check_secret_cmd(args.target, pat), errors)
    if msg:
        print(msg, file=sys.stderr)
    if errors:
        print(f"ERROR: {'; '.join(errors)}", file=sys.stderr)
    if msg or errors:
        return 2
    print("allowed")
    return 0


if __name__ == "__main__":
    # A guard that dies with a traceback exits 1, which a harness reads as "not blocked": run() ends
    # every failure of a direct command with exit 2. `hook` turns its own failures into exit 0 itself.
    S.run(main)
