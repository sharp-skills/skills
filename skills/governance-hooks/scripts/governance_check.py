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
  0 = allow (for `hook`: including fail-open on an internal error — unparseable
      stdin, a damaged rule in the config, a bug in a check — with a warning on
      stderr, because a hook that blocks on its own failure wedges the session.
      Only the damaged part is skipped: a block another rule calls for stands)
  2 = block, with an explanation for the model on stderr. Also, for every command
      including `hook`: the config is missing or is not a JSON object. Without
      rules nothing is guarded, so that is loud and blocking, not silent.
      Also, for every command but `hook`: any rule or setting of the wrong type.
      Each is checked before use and named, whichever list it is in.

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


def load_config(path: str | None) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if path:
        try:
            user = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError) as exc:
            print(f"ERROR: cannot read config {path}: {exc}", file=sys.stderr)
            sys.exit(2)
        if not isinstance(user, dict):
            print(f"ERROR: config must be a JSON object: {path}", file=sys.stderr)
            sys.exit(2)
        cfg.update(user)
    return cfg


def _text(rule) -> str | None:
    return None if isinstance(rule, str) and rule else "must be a non-empty string"


def _zone(rule) -> str | None:
    if not isinstance(rule, dict):
        return "must be an object with a 'path'"
    if not isinstance(rule.get("path"), str) or not rule["path"]:
        return "'path' must be a non-empty string"
    if not isinstance(rule.get("reason", ""), str):
        return "'reason' must be a string"
    return None


def _pattern(rule) -> str | None:
    if not isinstance(rule, str) or not rule:
        return "must be a non-empty string"
    try:
        re.compile(rule)
    except Exception as exc:        # not a pattern, or one too big to build
        return f"not a usable pattern ({type(exc).__name__})"
    return None


def _drift(rule) -> str | None:
    if not isinstance(rule, str) or not rule:
        return "must be a non-empty string"
    if os.path.isabs(rule) or rule.startswith(("/", "\\")):
        return "must be a pattern relative to --root"
    return None


def _env_name(name) -> str | None:
    if not isinstance(name, str) or not name:
        return "must be a non-empty string"
    try:
        os.environ.get(name)
    except Exception as exc:        # a name the environment cannot hold
        return f"not a usable variable name ({type(exc).__name__})"
    return None


# Every list of rules in the config, with the test each of its rules has to pass.
RULE_LISTS = {
    "no_touch": _zone, "secret_globs": _text, "secret_cmd_patterns": _pattern, "drift_files": _drift,
    "write_tools": _text, "read_tools": _text, "shell_tools": _text,
}


def read_rules(cfg: dict) -> tuple[dict, list[str]]:
    """Check the type of every rule and setting before any of them is used. Returns (rules, errors):
    `rules` holds only what passed, `errors` names each damaged part. Every rule of every list is
    examined, so one damaged rule neither hides another nor is ever read as a rule that matches nothing."""
    rules: dict = {}
    errors: list[str] = []
    for key, test in RULE_LISTS.items():
        rules[key] = []
        found = cfg.get(key)
        if not isinstance(found, list):
            errors.append(f"{key} is not a list")
            continue
        for number, rule in enumerate(found, 1):
            problem = test(rule)
            if problem:
                errors.append(f"{key} rule {number}: {problem}")
            else:
                rules[key].append(rule)
    name = cfg.get("override_env", "GOVERNANCE_OVERRIDE")
    problem = _env_name(name)
    if problem:
        errors.append(f"override_env: {problem}")
    rules["override_env"] = None if problem else name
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
        except Exception as exc:        # pathlib refuses some patterns outright
            print(f"ERROR: drift_files pattern {pattern[:100]!r} cannot be used ({type(exc).__name__})", file=sys.stderr)
            return 2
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
    try:
        lock = json.loads(Path(lock_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        print(f"ERROR: cannot read lock {lock_path}: {str(exc)[:200]}", file=sys.stderr)
        return 2
    if not isinstance(lock, dict) or not lock or \
            any(not isinstance(digest, str) or not digest.startswith("sha256:") for digest in lock.values()):
        print(f"ERROR: {lock_path} is not a lock written by drift-snapshot "
              f"(a non-empty object of path -> sha256 digest)", file=sys.stderr)
        return 2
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


def hook_decision(data, rules: dict, errors: list[str], root: Path) -> list[str]:
    """Reasons to block one tool call. A part of the call that has the wrong type is added to `errors`
    and treated as absent; it cannot cancel a block that the rest of the call earns."""
    if override_active(rules):
        return []
    if not isinstance(data, dict):
        errors.append("tool-call input: not a JSON object")
        return []

    def field(holder: dict, key: str) -> str:
        value = holder.get(key)
        if value is None or isinstance(value, str):
            return value or ""
        errors.append(f"tool-call input: {key} is not a string")
        return ""

    tool = field(data, "tool_name")
    ti = data.get("tool_input")
    if ti is None:
        ti = {}
    if not isinstance(ti, dict):
        errors.append("tool-call input: tool_input is not an object")
        ti = {}
    target = field(ti, "file_path") or field(ti, "notebook_path")
    writes, reads, shells = (tool in rules[k] for k in ("write_tools", "read_tools", "shell_tools"))
    blocks: list[str | None] = []
    if writes and target:
        blocks.append(judge(rules, "no_touch", lambda zone: check_no_touch(target, zone, root), errors))
    if (writes or reads) and target:
        blocks.append(judge(rules, "secret_globs", lambda glob: check_secret_read(target, glob, root), errors))
    if shells:
        command = field(ti, "command")
        blocks.append(judge(rules, "secret_cmd_patterns", lambda pat: check_secret_cmd(command, pat), errors))
    return [b for b in blocks if b]


def run_hook(rules: dict, errors: list[str], root: Path) -> int:
    """Pre-tool-use adapter: tool-call JSON on stdin -> 0 (allow) or 2 (block). Fail-open by design (see
    SKILL.md): when the hook itself fails and no rule called for a block, the operation is allowed, loudly."""
    errors = list(errors)
    try:
        blocks = hook_decision(json.load(sys.stdin), rules, errors, root)
    except Exception as exc:
        blocks = []
        errors.append(f"tool-call input: {type(exc).__name__}")
    if errors:
        print(f"governance hook: skipped a damaged part ({'; '.join(errors)}); fix the hook input or its config",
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

    rules, errors = read_rules(load_config(args.config))
    root = Path(args.root)
    if args.command == "hook":
        return run_hook(rules, errors, root)

    # Unlike `hook`, a direct command never answers on rules it could not read: exit 2, and it says which.
    damaged = f"ERROR: damaged rules in the config: {'; '.join(errors)}"
    if args.command in ("drift-snapshot", "drift-check"):
        if errors:
            print(damaged, file=sys.stderr)
            return 2
        return drift_snapshot(rules, root, args.lock) if args.command == "drift-snapshot" else drift_check(root, args.lock)

    if not args.target:
        print("ERROR: this command needs a target argument", file=sys.stderr)
        return 2
    if override_active(rules) and not errors:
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
        print(damaged, file=sys.stderr)
    if msg or errors:
        return 2
    print("allowed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        # A guard that dies with a traceback exits 1, which a harness reads as "not blocked". Whatever goes
        # wrong in a direct command ends like an unreadable config: exit 2, loud.
        # `hook` never gets here: load_config exits 2 by itself, run_hook turns later errors into exit 0.
        print(f"ERROR: bad config or input: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        sys.exit(2)
