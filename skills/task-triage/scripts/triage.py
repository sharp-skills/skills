#!/usr/bin/env python3
"""Task triage / crew scoping for multi-agent pipelines.

Given a goal, produce a *scope*: the smallest set of agents the dispatcher
may offer for this task. Hybrid by design:

  * an optional external classifier (any CLI printing JSON) proposes a
    template — and fails SOFT to keyword rules;
  * deterministic FORCE rules add compliance-critical groups regardless of
    what the classifier said;
  * every route keeps a mandatory spine; unknown tasks get the full crew;
  * `--check-registry` proves the scoped event chain can still reach a
    terminal event (anti-stall).

Config is data (triage-config.json): spines, groups, templates, keyword and
force rules. Stdlib only.

Exit codes: 0 = scope printed (and reachable, if checked);
            2 = config/registry error or the scope cannot reach a terminal.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path


def die(msg: str) -> "NoReturn":
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(2)


def load_json(path: str, what: str) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        die(f"cannot read {what} {path}: {exc}")


def answer_object(text: str) -> dict | None:
    """The one JSON object in a model's answer, or None. Prose and a code fence around it are fine.
    The text is read from the left; at every "{" or "[" one whole JSON value is read and stepped over, so
    an object inside a list is never taken for the answer. Exactly one object must be found this way, and
    no bracket or brace may be left outside the values read: an answer that is cut off, that sits inside
    a damaged list or that holds two objects is no answer. Nor is an object that gives a key twice."""
    def once(pairs):
        if len({key for key, _ in pairs}) != len(pairs):
            raise ValueError("a key is given twice")
        return dict(pairs)

    decoder, found, at = json.JSONDecoder(object_pairs_hook=once), [], 0
    while at < len(text):
        if text[at] in "{[":
            try:
                value, at = decoder.raw_decode(text, at)
            except (ValueError, RecursionError):
                return None
            if isinstance(value, dict):
                found.append(value)
        elif text[at] in "}]":
            return None
        else:
            at += 1
    return found[0] if len(found) == 1 else None


def classify_external(goal: str, cmd: str, templates: dict) -> dict | None:
    """Ask an external classifier CLI; fail SOFT (None) on any problem."""
    prompt = (
        "Classify this task for crew routing. Respond with ONLY a JSON object "
        f'{{"template": one of {sorted(templates)}, "extra_groups": []}}. '
        "Pick the SMALLEST crew that can deliver it. Task:\n" + goal[:1500]
    )
    try:
        r = subprocess.run(shlex.split(cmd) + [prompt],
                           capture_output=True, text=True, timeout=60)
        d = answer_object(r.stdout)
        if d is None or not isinstance(d.get("template"), str) or d["template"] not in templates:
            return None
        extra = d.get("extra_groups", [])
        if not isinstance(extra, list) or any(not isinstance(g, str) for g in extra):
            return None
        return {"template": d["template"], "extra_groups": extra}
    except Exception:
        return None


def check_config(cfg) -> None:
    """Every part of the config is checked for type before any of it is used, and all of it whichever
    route the goal takes: a rule that is skipped in silence, or read as something it is not, leaves a
    compliance group out of the crew. A rule is a JSON list [name, pattern], never an object."""
    if not isinstance(cfg, dict):
        die("config must be a JSON object")

    def names(value, where: str, known=None) -> None:
        if not isinstance(value, list) or any(not isinstance(v, str) or not v for v in value):
            die(f"{where} must be a list of names")
        for v in value if known is not None else []:
            if v not in known:
                die(f"{where} names {v!r}, which is not defined")

    def table(key: str) -> dict:
        value = cfg.get(key, {})
        if not isinstance(value, dict):
            die(f"{key} must be an object")
        return value

    def pattern(value, where: str) -> None:
        if not isinstance(value, str) or not value:
            die(f"{where}: the pattern must be a non-empty string")
        try:
            re.compile(value)
        except Exception as exc:        # not a pattern, or one too big to build
            die(f"{where}: bad pattern {value[:100]!r}: {type(exc).__name__}")

    if "core" in cfg:
        names(cfg["core"], "core")
    groups, templates, short_routes = table("groups"), table("templates"), table("short_routes")
    for name, members in groups.items():
        names(members, f"groups.{name}")
    for name, wanted in templates.items():
        names(wanted, f"templates.{name}", groups)
    if templates and cfg.get("default_template") not in templates:
        die(f"default_template {cfg.get('default_template')!r} is not in templates")
    for key, known in (("template_keywords", templates), ("force_rules", groups)):
        rules = cfg.get(key, [])
        if not isinstance(rules, list):
            die(f"{key} must be a list of [name, pattern] pairs")
        for number, rule in enumerate(rules, 1):
            where = f"{key} rule {number}"
            if not isinstance(rule, list) or len(rule) != 2:
                die(f"{where}: bad rule {str(rule)[:100]}: must be a [name, pattern] pair")
            names(rule[:1], where, known)
            pattern(rule[1], where)
    for route, short in short_routes.items():
        where = f"short_routes.{route}"
        names([route], where, templates)
        if not isinstance(short, dict):
            die(f"{where} must be an object")
        names(short.get("core"), f"{where}.core")
        if not short["core"]:           # a short route replaces the spine: with no core it routes to nobody
            die(f"{where}.core must name at least one agent")
        extras = short.get("extras", {})
        if not isinstance(extras, dict):
            die(f"{where}.extras must be an object of group: pattern")
        for group, value in extras.items():
            names([group], f"{where}.extras", groups)
            pattern(value, f"{where}.extras.{group}")
    if not isinstance(cfg.get("registry_agents_path", ""), str):
        die("registry_agents_path must be a string")


def keyword_template(goal: str, cfg: dict) -> str:
    g = goal.lower()
    for template, pattern in cfg.get("template_keywords") or []:
        if re.search(pattern, g, re.IGNORECASE):
            return template
    return str(cfg.get("default_template", ""))


def resolve(goal: str, cfg: dict, llm_cmd: str | None = None) -> dict:
    check_config(cfg)
    templates: dict = cfg.get("templates") or {}
    groups: dict = cfg.get("groups") or {}
    if not templates or "core" not in cfg:
        die("config needs 'core' (mandatory spine) and 'templates'")

    llm = classify_external(goal, llm_cmd, templates) if llm_cmd else None
    template = (llm or {}).get("template") or keyword_template(goal, cfg)
    if template not in templates:
        die(f"default_template {template!r} is not in templates")
    source = "llm" if llm else "rules"

    # Short routes replace the spine entirely (e.g. pure content needs no
    # engineering chain) — they carry their own core.
    short = (cfg.get("short_routes") or {}).get(template)
    if short:
        scope = set(short.get("core") or [])
        for name, pattern in (short.get("extras") or {}).items():
            if re.search(pattern, goal, re.IGNORECASE):
                scope |= set((groups.get(name) or []))
        forced: list[str] = []
    else:
        selected = set(templates.get(template) or [])
        selected |= set((llm or {}).get("extra_groups") or []) & set(groups)
        forced = []
        # Rule guards TRUMP the classifier: compliance groups cannot be
        # under-scoped by a cheap model's optimism.
        for grp, pattern in cfg.get("force_rules") or []:
            if re.search(pattern, goal, re.IGNORECASE):
                if grp not in selected:
                    forced.append(grp)
                selected.add(grp)
        scope = set(cfg["core"])
        for grp in selected:
            scope |= set(groups.get(grp) or [])

    return {"scope": sorted(scope), "template": template, "forced": forced,
            "source": source, "n_agents": len(scope)}


def check_reachable(scope: set[str], registry: dict, cfg: dict) -> list[str]:
    """Anti-stall proof: within the scope, walk entry events through the
    pub/sub graph and require a terminal event to be reachable. Every stall
    observed in testing was exactly a missing spine agent — this check turns
    that failure class from a silent hang into a CI error."""
    agents_path = str(cfg.get("registry_agents_path", "agents"))
    agents = registry.get(agents_path, registry) if agents_path else registry
    if not isinstance(agents, dict):
        die("registry agents did not resolve to an object")
    unknown = [a for a in scope if a not in agents]
    problems = [f"scope agent {a!r} is not in the registry" for a in unknown]

    entry = set(registry.get("entry_events") or [])
    terminal = set(registry.get("terminal_events") or [])
    if not entry or not terminal:
        problems.append("registry needs entry_events and terminal_events for the reachability proof")
        return problems

    available = set(entry)
    fired = True
    while fired:
        fired = False
        for aid in scope:
            a = agents.get(aid) or {}
            subs = set(a.get("subscribes_to") or [])
            if (subs & available or "ALL" in subs or "*" in subs):
                pubs = set(a.get("publishes") or [])
                if not pubs <= available:
                    available |= pubs
                    fired = True
    if not (available & terminal):
        problems.append(
            f"scope stalls: no terminal event reachable from {sorted(entry)} "
            f"within the scoped graph — a spine agent is missing")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("goal", help="the task/goal text to triage")
    ap.add_argument("--config", required=True, help="triage-config.json")
    ap.add_argument("--llm-cmd", help="external classifier CLI (gets the prompt as last arg; fails soft)")
    ap.add_argument("--check-registry", help="registry JSON; prove the scope reaches a terminal event")
    args = ap.parse_args()

    cfg = load_json(args.config, "config")
    result = resolve(args.goal, cfg, args.llm_cmd)

    if args.check_registry:
        registry = load_json(args.check_registry, "registry")
        problems = check_reachable(set(result["scope"]), registry, cfg)
        if problems:
            for p in problems:
                print(f"  ✗ {p}", file=sys.stderr)
            return 2
        result["reachability"] = "terminal reachable"

    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, RecursionError, OSError) as exc:
        # Damaged input must not look like a verdict: Python would exit 1 here, which means "violation".
        print(f"ERROR: bad input: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        sys.exit(2)
