#!/usr/bin/env python3
"""Governance checks for an agent harness: no-touch zones, secret-shaped files, config drift.

Checks over one JSON config (zones.json):

  no-touch        is this path inside a protected zone?
  secret-read     is this path secret-shaped?
  secret-cmd      does this command text name a secret-shaped file or match a listed pattern?
  drift-snapshot/ were the governed files changed, deleted or (with --config) added since the
  drift-check     reviewed snapshot?

Plus `hook`: a pre-tool-use adapter that reads one tool call as JSON
({"tool_name": ..., "tool_input": {...}}) from stdin and answers block, ask or allow.

What the hook reads of a call, and nothing else:
  a tool in write_tools   its path field (file_path, notebook_path or path): a no-touch zone or a
                          secret-shaped path blocks. No such field: not checked, so it asks.
  a tool in read_tools    its path field: a secret-shaped path blocks.
  a tool in shell_tools   the words of its command text. A word that is a secret-shaped path, or a
                          listed pattern, blocks. A word inside a no-touch zone asks: the text does
                          not say whether the command reads or changes the file. A command that
                          names only a folder above a zone (`rm -rf config`) is not seen.
  any other tool          its path field as for write_tools; without one, every text in its input as
                          for a command.
A relative path is tried from the call's `cwd`, from --root and from the hook's own folder.
Reading command text stops accidents, not a command written to get around it (a variable, a script,
`cd` first, a name built from parts). The wall is the harness's own: an operating-system sandbox for
shell commands and permission rules for file tools. See references/wiring.md.

Exit codes (those of a pre-tool-use hook):
  0 = allow. For `hook` also: "ask", as JSON on stdout (Claude Code's permissionDecision); and its
      own failure (input that is not JSON, a damaged rule, a fault in a check) with a WARNING on
      stderr and as `systemMessage` in that JSON. Only the damaged part is skipped: a block a
      healthy rule calls for stands.
  2 = block, with the reason on stderr. Also, for every command including `hook`: the config is
      missing or is not a JSON object. Without rules nothing is guarded, so that blocks.
      Also, for every command but `hook`: anything in the config that does not match its declared
      shape (CONFIG below), named as `file: place: what`.

Stdlib only. Rules are data: edit zones.json, not this file.
"""

from __future__ import annotations

import argparse
import fnmatch
import functools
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
SETTINGS = {"override_env": S.line, "when_unsure": S.choice("ask", "block")}
CONFIG = S.record(optional=dict(SETTINGS, **{key: S.list_of(rule) for key, rule in RULES.items()}))
# The lock written by drift-snapshot: governed path -> digest.
LOCK = S.mapping(S.line, S.relative_glob)
# A tool call comes from the harness and carries more than the hook uses; what it uses is checked.
CALL_INPUT = {"file_path": S.path_glob, "notebook_path": S.path_glob, "path": S.path_glob, "command": S.document}
PATH_FIELDS = ("notebook_path", "file_path", "path")
# Where a command text is cut into words. Not a shell parser: it only finds the paths a command names.
WORD_BREAKS = re.compile(r"""[\s;|&<>()'"`=,:@{}$]+""")
ACCIDENTS = ("The hook reads the words of the text, not what it does: it stops accidents, not a command "
             "written to get around it, and it does not see a command that names only a folder above a zone.")
# Folders a relative path may be meant from, besides --root and the hook's own: the call's `cwd`.
BASES: list = []
CALL = S.record(optional={"tool_name": S.line, "cwd": S.path_glob, "tool_input": S.record(optional=CALL_INPUT, open=True)}, open=True)

DEFAULT_CONFIG = {
    "override_env": "GOVERNANCE_OVERRIDE",
    "when_unsure": "ask",
    "no_touch": [
        {"path": "config/registry.json", "reason": "single source of truth"},
        {"path": ".env*", "reason": "secrets"},
    ],
    "secret_globs": [
        ".env", ".env.*", "*.pem", "*.key", "*credentials*", "*secret*",
        "*apikey*", "*.token", "*.kdbx", "id_rsa*", "*.p12",
    ],
    "secret_cmd_patterns": [
        r"\bcat\b[^|;&]*\.env\b", r"\bcat\b[^|;&]*(secret|credential|apikey|token)",
        r"\benv\b\s*($|\|)", r"printenv", r"\bcat\b[^|;&]*id_rsa",
    ],
    "drift_files": [],
    "write_tools": ["Edit", "Write", "MultiEdit", "NotebookEdit"],
    "read_tools": ["Read", "Grep"],
    "shell_tools": ["Bash", "PowerShell"],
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


@functools.lru_cache(maxsize=None)
def norm(path: str, root: Path) -> str:
    """Repo-relative, forward-slash form of a path for glob matching."""
    p = Path(path)
    try:
        p = p.resolve()
        p = p.relative_to(root.resolve())
    except (ValueError, OSError):
        pass
    return str(p).replace(os.sep, "/")


@functools.lru_cache(maxsize=None)
def _places(path: str, root: Path, bases: tuple) -> tuple:
    p, found = Path(path), []
    for start in ([p] if p.is_absolute() else [base / p for base in (*bases, root, Path("."))]):
        try:
            start = start.resolve()
            start = start.relative_to(root.resolve())
        except (ValueError, OSError):
            pass
        found.append(str(start).replace(os.sep, "/").lower())
    return tuple(dict.fromkeys(found))


def places(path: str, root: Path) -> tuple:
    """Every root-relative place a path may mean, in lower case. An absolute path means one. A relative
    one is tried from each folder it can be meant from: the call's `cwd`, --root and the hook's own
    folder. The hook cannot know which is right, so a hit in any of them counts."""
    return _places(path, root, tuple(BASES))


def forms(pattern: str) -> list[str]:
    """The pattern as written and, since `**/` may stand for no folder at all, without it:
    `**/auth/**` covers `auth/login.py` as well as `src/auth/login.py`. Letter case is ignored."""
    pattern = pattern.lower()
    return [pattern] + ([pattern.replace("**/", "")] if "**/" in pattern else [])


def check_no_touch(path: str, zone: dict, root: Path) -> str | None:
    for pattern in forms(zone["path"]):
        folder = re.sub(r"/\*+$", "", pattern)          # `migrations/*` also protects `migrations` itself
        for rel in places(path, root):
            if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(rel.rsplit("/", 1)[-1], pattern) \
                    or fnmatch.fnmatch(rel, folder) or fnmatch.fnmatch(rel, pattern.rstrip("/") + "/*"):
                return (f"no-touch zone: '{path}' is inside '{zone['path']}' ({zone.get('reason', 'protected')}). "
                        f"Do not change it directly: ask the owner for a review or a change instead of retrying.")
    return None


def above_zone(path: str, zone: dict, root: Path) -> bool:
    """Is this a folder above the zone (by the part of the zone's path before its first wildcard)?"""
    heads = [re.split(r"[*?\[]", pattern)[0] for pattern in forms(zone["path"])]
    return any(head.startswith(rel + "/") for head in heads for rel in places(path, root) if rel != ".")


def check_secret_read(path: str, pattern: str, root: Path) -> str | None:
    for rel in places(path, root):
        if any(fnmatch.fnmatch(rel, form) or fnmatch.fnmatch(rel.rsplit("/", 1)[-1], form) for form in forms(pattern)):
            return (f"BLOCKED secret read: '{path}' matches '{pattern}'. "
                    f"Secrets must not enter the conversation or the log. If you need "
                    f"a config key's NAME, search for the key name instead of reading the file.")
    return None


def check_secret_cmd(cmd: str, pattern: str) -> str | None:
    if re.search(pattern, cmd):
        return (f"BLOCKED secret-exposing command (matches /{pattern}/). "
                f"Command output would put secret values into the log.")
    return None


def words(text: str) -> list[str]:
    """The words of a command text that could be paths, each once."""
    return sorted({w for w in WORD_BREAKS.split(text) if w.strip("./-")})


def first(check, candidates):
    return next((found for found in map(check, candidates) if found), None)


def texts(value) -> list[str]:
    """Every text inside a tool input, however it is nested."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    return [text for item in value for text in texts(item)] if isinstance(value, list) else []


def judge_text(text: str, rules: dict, root: Path, errors: list[str]) -> tuple[list, list]:
    """(blocks, asks) for a command text: listed patterns, then every word tried as a path."""
    named = words(text)
    secret = judge(rules, "secret_globs", lambda glob: first(lambda w: check_secret_read(w, glob, root), named), errors)
    blocks = [judge(rules, "secret_cmd_patterns", lambda pat: check_secret_cmd(text, pat), errors),
              secret and f"{secret} {ACCIDENTS}"]
    def in_zone(zone):
        # A folder above the zone named next to a name inside it (`cd config && echo x > registry.json`):
        # the two are also tried joined. The folder alone is not a hit: `ls config` would ask every time.
        joined = [f"{w}/{other}" for w in named if above_zone(w, zone, root)
                  for other in named if other != w and not other.startswith(("/", "~"))]
        return first(lambda w: check_no_touch(w, zone, root), named + joined)
    zone = judge(rules, "no_touch", in_zone, errors)
    asks = [f"This call names a {zone} The hook cannot tell a read from a change: approve it only "
            f"if nothing in the zone is changed. {ACCIDENTS}"] if zone else []
    return [b for b in blocks if b], asks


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


def governed(rules: dict, root: Path) -> dict:
    """Every file the drift_files patterns match now: path -> digest."""
    found: dict = {}
    for pattern in rules["drift_files"]:
        try:
            matched = sorted(root.glob(pattern))
        except (ValueError, NotImplementedError) as exc:        # pathlib refuses some patterns outright
            raise S.Damaged(f"drift_files: the pattern {pattern!r} cannot be used: {exc}") from None
        for p in matched:
            if p.is_file():
                found[norm(str(p), root)] = file_digest(p)
    return found


def drift_snapshot(rules: dict, root: Path, lock_path: str) -> int:
    if not rules["drift_files"]:
        print("ERROR: config has no drift_files to snapshot", file=sys.stderr)
        return 2
    lock = governed(rules, root)
    if not lock:
        print("ERROR: drift_files matched nothing: an empty snapshot would guard nothing", file=sys.stderr)
        return 2
    Path(lock_path).write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
    print(f"snapshot: {len(lock)} governed file(s) -> {lock_path}")
    return 0


def drift_check(rules: dict, root: Path, lock_path: str) -> int:
    """Files of the snapshot changed or deleted; and, when the config names drift_files, files that
    match them now and are not in the snapshot (the lock file itself is left out)."""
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
    # A file that the patterns match now and the snapshot does not hold was added after the review.
    drifted += [f"{rel} (added)" for rel in sorted(governed(rules, root))
                if rel not in lock and rel != norm(lock_path, root)]
    if drifted:
        print("DRIFT in governed config (review or re-snapshot deliberately):",
              file=sys.stderr)
        for item in drifted:
            print(f"  ✗ {item}", file=sys.stderr)
        return 2
    added = "no file matching drift_files was added" if rules["drift_files"] \
        else "added files were not looked for (no drift_files: give --config)"
    print(f"no drift: {len(lock)} file(s) of the snapshot are unchanged; {added}")
    return 0


def hook_decision(text: str, rules: dict, errors: list[str], root: Path) -> tuple[list, list]:
    """Reasons to block one tool call, and reasons to ask a person about it. A part of the call that does not match CALL is added to `errors`
    and treated as absent; it cannot cancel a block that the rest of the call earns."""
    if override_active(rules):
        return [], []
    try:
        data = S.json_text(text, S.record(open=True), "tool-call input")
    except S.Damaged as exc:
        errors.append(str(exc))
        return [], []

    def field(holder: dict, key: str, shape, place: str, absent):
        if key not in holder:
            return absent
        try:
            return shape(holder[key], place)
        except S.Damaged as exc:
            errors.append(f"tool-call input: {exc}")
            return absent

    cwd = field(data, "cwd", S.path_glob, "cwd", "")
    BASES[:] = [Path(cwd)] if cwd else []
    tool = field(data, "tool_name", S.line, "tool_name", "")
    ti = field(data, "tool_input", S.record(open=True), "tool_input", {})
    targets = [t for t in (field(ti, key, CALL_INPUT[key], f"tool_input.{key}", "") for key in PATH_FIELDS) if t]
    writes, reads, shells = (tool in rules[k] for k in ("write_tools", "read_tools", "shell_tools"))
    blocks, asks = [], []
    if writes or not reads:                                 # a write tool, or a tool no list names
        zone = judge(rules, "no_touch", lambda zone: first(lambda t: check_no_touch(t, zone, root), targets), errors)
        blocks.append(zone and "BLOCKED " + zone)
    blocks.append(judge(rules, "secret_globs", lambda glob: first(lambda t: check_secret_read(t, glob, root), targets), errors))
    if writes and not targets:
        asks.append(f"NOT CHECKED: '{tool}' is in write_tools, but its input has no path field this hook reads "
                    f"({', '.join(PATH_FIELDS)}), so the hook cannot tell which file it changes.")
    if shells:
        if "command" not in ti:
            asks.append(f"NOT CHECKED: '{tool}' is in shell_tools, but its input has no 'command' text to read.")
        command = field(ti, "command", CALL_INPUT["command"], "tool_input.command", "")
        found = judge_text(command, rules, root, errors)
    elif not (writes or reads or targets):                   # an unknown tool with no path field: read it all
        found = judge_text(" ".join(texts(ti)), rules, root, errors)
    else:
        found = ([], [])
    return [b for b in blocks + found[0] if b], asks + found[1]


def run_hook(rules: dict, errors: list[str], root: Path) -> int:
    """Pre-tool-use adapter: tool-call JSON on stdin -> 2 (block), 0 with an "ask" on stdout, or 0 (allow).
    When the hook itself fails and no rule called for a block, the call is allowed, with a WARNING on
    stderr (see SKILL.md, design decision 1)."""
    errors = list(errors)
    try:
        blocks, asks = hook_decision(S.text_file("-", "tool-call input"), rules, errors, root)
    except Exception as exc:
        blocks, asks = [], []
        errors.append(f"tool-call input: {type(exc).__name__}: {str(exc)[:200]}")
    answer = {}
    if errors:
        warning = f"WARNING: governance hook: skipped a damaged part ({'; '.join(errors)}); fix the hook input or its config"
        print(warning, file=sys.stderr)
        answer["systemMessage"] = warning           # Claude Code shows this to the user; stderr of exit 0 it does not
    if asks and rules.get("when_unsure") == "block":
        blocks += ["BLOCKED (when_unsure is \"block\"): " + ask for ask in asks]
    if blocks:
        print("\n".join(blocks), file=sys.stderr)
        return 2
    if asks:        # the hook cannot decide, so a person does: Claude Code's "ask" answer of a PreToolUse hook
        answer["hookSpecificOutput"] = {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                        "permissionDecisionReason": "governance hook: " + " ".join(asks)}
    if answer:
        print(json.dumps(answer))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["no-touch", "secret-read", "secret-cmd",
                                        "drift-snapshot", "drift-check", "hook"])
    ap.add_argument("target", nargs="?", help="path (no-touch/secret-read) or command text (secret-cmd)")
    ap.add_argument("--config", help="zones.json (without it: built-in example rules, not yours)")
    ap.add_argument("--root", help="project root that zones are relative to (default: the current folder; "
                                  "for `hook`, $CLAUDE_PROJECT_DIR when the harness sets it)")
    ap.add_argument("--lock", default="governance.lock.json", help="drift lock file")
    args = ap.parse_args()

    rules, errors = read_rules(args.config, tolerant=args.command == "hook")
    root = Path(args.root or (args.command == "hook" and os.environ.get("CLAUDE_PROJECT_DIR")) or ".")
    if args.command == "hook":
        return run_hook(rules, errors, root)
    if args.command == "drift-snapshot":
        return drift_snapshot(rules, root, args.lock)
    if args.command == "drift-check":
        return drift_check(rules, root, args.lock)

    if not args.target:
        print("ERROR: this command needs a target argument", file=sys.stderr)
        return 2
    if override_active(rules):
        print("override active: allowed")
        return 0
    if args.command == "no-touch":
        msg = judge(rules, "no_touch", lambda zone: check_no_touch(args.target, zone, root), errors)
        msg = msg and "BLOCKED " + msg
    elif args.command == "secret-read":
        msg = judge(rules, "secret_globs", lambda glob: check_secret_read(args.target, glob, root), errors)
    else:
        msg = "\n".join(judge_text(args.target, dict(rules, no_touch=[]), root, errors)[0])
    if msg:
        print(msg, file=sys.stderr)
    if errors:
        print(f"ERROR: {'; '.join(errors)}", file=sys.stderr)
    if msg or errors:
        return 2
    print(f"allowed: no {args.command} rule of the config matched")
    return 0


if __name__ == "__main__":
    # A guard that dies with a traceback exits 1, which a harness reads as "not blocked": run() ends
    # every failure of a direct command with exit 2. `hook` turns its own failures into exit 0 itself.
    S.run(main)
