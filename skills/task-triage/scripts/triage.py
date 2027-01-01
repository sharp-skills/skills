#!/usr/bin/env python3
"""Task triage / crew scoping for multi-agent pipelines.

Given a goal, produce a *scope*: the set of agents the dispatcher may offer
for this task, chosen by task type. Hybrid by design:

  * an optional external classifier (any CLI printing JSON) proposes a
    template and extra groups; it fails SOFT to keyword rules, with a note
    saying why;
  * a keyword rule counts only where its pattern matches whole words
    ("post" does not match "postgres"). A goal that matches the rules of
    exactly one template takes it; one that matches several, or none, takes
    the default template, and a note says so;
  * deterministic FORCE rules add groups last, on every route (short routes
    included), regardless of what the classifier said. They match the words
    you list in the config, anywhere in the goal, and nothing else;
  * every route keeps the spine the config gives it;
  * `--check-registry` walks the scoped event graph, counting one subscribed
    event as enough to start an agent: it fails when no terminal event can be
    reached or an agent in the scope subscribes only to events nobody in the
    scope publishes, and lists under `not_decided` what the registry does not
    let it decide (an agent that subscribes to nothing; an agent one of whose
    events is never published in the scope). Agents that wait for each other
    in a circle are not found.

Config is data (triage-config.json): spines, groups, templates, keyword and
force rules. Stdlib only.

Exit codes: 0 = scope printed (and, if checked, nothing found that stalls it);
            2 = config/registry error, no terminal event reachable, or an
                agent in the scope that no event in the scope can start.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import warnings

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
# The registry belongs to the pipeline and may carry more; what the reachability check uses is checked.
AGENT = S.record(optional={"publishes": NAMES, "subscribes_to": NAMES}, open=True)
REGISTRY = S.record(optional={"entry_events": NAMES, "terminal_events": NAMES}, open=True)
# The classifier's answer. At run time the names are narrowed to the ones the config defines.
ANSWER = S.record({"template": S.line}, {"extra_groups": NAMES})
WILDCARDS = {"ALL", "*"}      # a subscription to everything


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
    for n, (template, pattern) in enumerate(cfg.get("template_keywords", [])):
        known(template, templates, f"template_keywords[{n}]", "template")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error")      # Python 3.9 only warns about a flag that is not at the start
                re.compile(whole_words(pattern))
        except (re.error, RecursionError, OverflowError, Warning):
            raise S.Damaged(f"{name}: template_keywords[{n}][1]: cannot be matched as whole words "
                            "(a flag such as (?i) at its start? matching already ignores case)") from None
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


def whole_words(pattern: str) -> str:
    """The pattern, allowed to match only from the start of a word to the end of a word.
    A rule that narrows the crew must not fire on a part of a word."""
    return r"(?<!\w)(?:%s)(?!\w)" % pattern


def keyword_template(goal: str, cfg: dict) -> tuple:
    """(template, why): the one template whose keyword rules match the goal; else the default
    template and the reason. Several matches are not settled by the order of the rules."""
    matched = []
    for template, pattern in cfg.get("template_keywords", []):
        # The goal in lower case, as before: a rule never matches where the earlier, looser search did not.
        if template not in matched and re.search(whole_words(pattern), goal.lower(), re.IGNORECASE):
            matched.append(template)
    if len(matched) == 1:
        return matched[0], None
    default = cfg["default_template"]
    if matched:
        return default, f"the goal matches the keyword rules of several templates ({', '.join(matched)}); default template {default!r} used"
    return default, f"the goal matches no keyword rule; default template {default!r} used"


def resolve(goal: str, cfg: dict, llm_cmd: str | None = None) -> dict:
    templates, groups = cfg["templates"], cfg.get("groups", {})
    llm, why = classify_external(goal, llm_cmd, cfg) if llm_cmd else (None, None)
    notes = [f"classifier answer not used ({why}); routed by the keyword rules"] if why else []
    if llm:
        template = llm["template"]
    else:
        template, unsure = keyword_template(goal, cfg)
        if unsure:
            notes.append(unsure)

    # Short routes replace the spine entirely (e.g. pure content needs no
    # engineering chain) — they carry their own core.
    short = cfg.get("short_routes", {}).get(template)
    if short:
        scope = set(short["core"])
        selected = {name for name, pattern in short.get("extras", {}).items() if re.search(pattern, goal, re.IGNORECASE)}
    else:
        scope = set(cfg["core"])
        selected = set(templates[template])
    # The classifier may add groups on every route, a short one included: it can only add here.
    selected |= set((llm or {}).get("extra_groups", []))
    # Rule guards come last and apply to every route: a group whose listed words are in the goal
    # cannot be left out by a cheap model's optimism, nor by a route that carries its own core.
    # They match anywhere, also inside a word: a force rule only adds agents.
    forced = []
    for grp, pattern in cfg.get("force_rules", []):
        if re.search(pattern, goal, re.IGNORECASE) and grp not in selected:
            forced.append(grp)
            selected.add(grp)
    for grp in selected:
        scope |= set(groups[grp])

    result = {"scope": sorted(scope), "template": template, "forced": forced,
              "source": "llm" if llm else "rules", "n_agents": len(scope)}
    if notes:
        result["note"] = "; ".join(notes)
    return result


def check_reachable(scope: set[str], registry: dict, cfg: dict, name: str) -> tuple:
    """(problems, not_decided). Within the scope, walk entry events through the pub/sub graph.
    Problems (exit 2): no terminal event is reachable, or an agent in the scope subscribes only to
    events that nobody in the scope publishes, so it never starts. The walk counts ONE subscribed
    event as enough to start an agent: the registry does not say whether an agent needs one of its
    events or all of them. So an agent that starts on one event while another of its events is
    never published in the scope is listed as not decided, not passed."""
    agents_path = cfg.get("registry_agents_path", "agents")
    agents = registry.get(agents_path, registry) if agents_path else registry
    if not isinstance(agents, dict):
        raise S.Damaged(f"{name}: {agents_path}: must be an object of agents")
    unknown = [a for a in scope if a not in agents]
    problems = [f"scope agent {a!r} is not in the registry" for a in sorted(unknown)]
    agents = {a: AGENT(agents[a], f"{name}: agent {a}") for a in sorted(scope) if a in agents}

    entry = set(registry.get("entry_events", []))
    terminal = set(registry.get("terminal_events", []))
    if not entry or not terminal:
        problems.append("registry needs entry_events and terminal_events for the reachability check")
        return problems, []

    available, started = set(entry), set()
    fired = True
    while fired:
        fired = False
        for a, spec in agents.items():
            subs = set(spec.get("subscribes_to", []))
            if a not in started and (subs & available or subs & WILDCARDS):
                started.add(a)
                available |= set(spec.get("publishes", []))
                fired = True
    if not (available & terminal):
        problems.append(
            f"scope stalls: no terminal event reachable from {sorted(entry)} "
            f"within the scoped graph (an agent on the way is outside the scope, or nobody publishes its trigger)")
    not_decided = []
    for a, spec in agents.items():
        subs = set(spec.get("subscribes_to", []))
        missing = sorted(subs - available - WILDCARDS)
        if not subs:
            not_decided.append(f"{a} subscribes to no event: the registry does not say what starts it")
        elif a not in started:
            problems.append(f"scope agent {a!r} can never start: nobody in the scope publishes {', '.join(missing)}")
        elif missing:
            not_decided.append(f"{a} also subscribes to {', '.join(missing)}, which nobody in the scope publishes: "
                               "if it needs every subscribed event, it never starts")
    return problems, not_decided


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("goal", help="the task/goal text to triage")
    ap.add_argument("--config", required=True, help="triage-config.json")
    ap.add_argument("--llm-cmd", help="external classifier CLI (gets the prompt as last arg; fails soft)")
    ap.add_argument("--check-registry", help="registry JSON; fail if the scope cannot reach a terminal event or an agent in it can never start")
    args = ap.parse_args()

    cfg = S.json_file(args.config, CONFIG)
    check_config(cfg, args.config)
    registry = S.json_file(args.check_registry, REGISTRY) if args.check_registry else None
    result = resolve(args.goal, cfg, args.llm_cmd)
    if "note" in result:
        print(f"NOTE: {result['note']}", file=sys.stderr)

    if registry is not None:
        problems, not_decided = check_reachable(set(result["scope"]), registry, cfg, args.check_registry)
        if problems:
            for p in problems:
                print(f"  ✗ {p}", file=sys.stderr)
            return 2
        # The sentence claims only what the walk showed; what it left open is counted in it.
        result["reachability"] = (
            "a terminal event is reachable, counting one subscribed event as enough to start an agent; "
            + (f"not decided: {len(not_decided)} point(s), listed under not_decided" if not_decided else
               "on that count every agent in the scope starts, and every event they subscribe to is an "
               "entry event or published in the scope"))
        result["not_decided"] = not_decided

    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    S.run(main)
