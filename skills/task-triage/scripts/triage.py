#!/usr/bin/env python3
"""Task triage / crew scoping for multi-agent pipelines.

Given a goal, produce a *scope*: the smallest set of agents the dispatcher
may offer for this task. Hybrid by design:

  * an optional external classifier (any CLI printing JSON) proposes a
    template — and fails SOFT to keyword rules, with a note saying why;
  * deterministic FORCE rules add compliance-critical groups last, on every
    route (short routes included), regardless of what the classifier said;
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
import sys

import ask_helper
import strict_read as S

# What this script reads. The config is this skill's own: closed, every rule a [name, pattern] pair.
NAMES = S.list_of(S.line)
RULES = S.list_of(S.pair(S.line, S.pattern))
CONFIG = S.record(
    {"core": NAMES, "templates": S.mapping(NAMES)},
    {"groups": S.mapping(NAMES), "default_template": S.line, "template_keywords": RULES, "force_rules": RULES,
     "short_routes": S.mapping(S.record({"core": S.list_of(S.line, 1)}, {"extras": S.mapping(S.pattern)})),
     "registry_agents_path": S.document})
# The registry belongs to the pipeline and may carry more; what the reachability proof uses is checked.
AGENT = S.record(optional={"publishes": NAMES, "subscribes_to": NAMES}, open=True)
REGISTRY = S.record(optional={"entry_events": NAMES, "terminal_events": NAMES}, open=True)
# The classifier's answer. At run time the names are narrowed to the ones the config defines.
ANSWER = S.record({"template": S.line}, {"extra_groups": NAMES})


def check_config(cfg: dict, name: str) -> None:
    """What the shape cannot say: every name a rule, a template or a short route uses is defined.
    Checked whichever route the goal takes: a rule for a group nobody defined would force nothing in."""
    groups, templates = cfg.get("groups", {}), cfg["templates"]

    def known(value: str, table: dict, place: str, what: str) -> None:
        if value not in table:
            raise S.Damaged(f"{name}: {place}: names the {what} {value!r}, which is not defined")

    if not templates:
        raise S.Damaged(f"{name}: templates: must define at least one template")
    known(cfg.get("default_template", ""), templates, "default_template", "template")
    for template, wanted in templates.items():
        for group in wanted:
            known(group, groups, f"templates.{template}", "group")
    for n, (template, _) in enumerate(cfg.get("template_keywords", [])):
        known(template, templates, f"template_keywords[{n}]", "template")
    for n, (group, _) in enumerate(cfg.get("force_rules", [])):
        known(group, groups, f"force_rules[{n}]", "group")
    for route, short in cfg.get("short_routes", {}).items():
        known(route, templates, f"short_routes.{route}", "template")
        for group in short.get("extras", {}):
            known(group, groups, f"short_routes.{route}.extras", "group")


def classify_external(goal: str, cmd: str, cfg: dict) -> tuple:
    """Ask an external classifier CLI: (answer, None), or (None, why its answer does not count)."""
    prompt = (
        "Classify this task for crew routing. Respond with ONLY a JSON object "
        f'{{"template": one of {sorted(cfg["templates"])}, "extra_groups": []}}. '
        "Pick the SMALLEST crew that can deliver it. Task:\n" + goal[:1500]
    )
    known = S.record({"template": S.choice(*cfg["templates"])},
                     {"extra_groups": S.list_of(S.choice(*cfg.get("groups", {})))})
    return ask_helper.ask(cmd, prompt, known, 60)


def keyword_template(goal: str, cfg: dict) -> str:
    for template, pattern in cfg.get("template_keywords", []):
        if re.search(pattern, goal.lower(), re.IGNORECASE):
            return template
    return cfg["default_template"]


def resolve(goal: str, cfg: dict, llm_cmd: str | None = None) -> dict:
    templates, groups = cfg["templates"], cfg.get("groups", {})
    llm, why = classify_external(goal, llm_cmd, cfg) if llm_cmd else (None, None)
    template = llm["template"] if llm else keyword_template(goal, cfg)

    # Short routes replace the spine entirely (e.g. pure content needs no
    # engineering chain) — they carry their own core.
    short = cfg.get("short_routes", {}).get(template)
    if short:
        scope = set(short["core"])
        selected = {name for name, pattern in short.get("extras", {}).items() if re.search(pattern, goal, re.IGNORECASE)}
    else:
        scope = set(cfg["core"])
        selected = set(templates[template]) | set((llm or {}).get("extra_groups", []))
    # Rule guards come last and apply to every route: compliance groups cannot be under-scoped by a
    # cheap model's optimism, nor by a route that carries its own core.
    forced = []
    for grp, pattern in cfg.get("force_rules", []):
        if re.search(pattern, goal, re.IGNORECASE) and grp not in selected:
            forced.append(grp)
            selected.add(grp)
    for grp in selected:
        scope |= set(groups[grp])

    result = {"scope": sorted(scope), "template": template, "forced": forced,
              "source": "llm" if llm else "rules", "n_agents": len(scope)}
    if why:
        result["note"] = f"classifier answer not used ({why}); routed by the keyword rules"
    return result


def check_reachable(scope: set[str], registry: dict, cfg: dict, name: str) -> list[str]:
    """Anti-stall proof: within the scope, walk entry events through the
    pub/sub graph and require a terminal event to be reachable. Every stall
    observed in testing was exactly a missing spine agent — this check turns
    that failure class from a silent hang into a CI error."""
    agents_path = cfg.get("registry_agents_path", "agents")
    agents = registry.get(agents_path, registry) if agents_path else registry
    if not isinstance(agents, dict):
        raise S.Damaged(f"{name}: {agents_path}: must be an object of agents")
    unknown = [a for a in scope if a not in agents]
    problems = [f"scope agent {a!r} is not in the registry" for a in unknown]
    agents = {a: AGENT(agents[a], f"{name}: agent {a}") for a in scope if a in agents}

    entry = set(registry.get("entry_events", []))
    terminal = set(registry.get("terminal_events", []))
    if not entry or not terminal:
        problems.append("registry needs entry_events and terminal_events for the reachability proof")
        return problems

    available = set(entry)
    fired = True
    while fired:
        fired = False
        for a in agents.values():
            subs = set(a.get("subscribes_to", []))
            if (subs & available or "ALL" in subs or "*" in subs):
                pubs = set(a.get("publishes", []))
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

    cfg = S.json_file(args.config, CONFIG)
    check_config(cfg, args.config)
    registry = S.json_file(args.check_registry, REGISTRY) if args.check_registry else None
    result = resolve(args.goal, cfg, args.llm_cmd)
    if "note" in result:
        print(f"NOTE: {result['note']}", file=sys.stderr)

    if registry is not None:
        problems = check_reachable(set(result["scope"]), registry, cfg, args.check_registry)
        if problems:
            for p in problems:
                print(f"  ✗ {p}", file=sys.stderr)
            return 2
        result["reachability"] = "terminal reachable"

    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    S.run(main)
