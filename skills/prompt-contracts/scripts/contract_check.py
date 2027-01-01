#!/usr/bin/env python3
"""Static contract check for multi-agent pipelines.

Verifies that three layers of a multi-agent system agree on output statuses:

  1. registry  — which events each agent may publish (the source of truth)
  2. schemas   — which `status` values each agent's output schema accepts
  3. prompts   — which status literals each agent's prompt teaches (incl. examples)

Rule: for every non-exempt agent, every status a schema or prompt offers must be
a registry-published event of that agent, an allowed suffix form (e.g. *_SKIPPED),
or a globally allowed value (e.g. PIPELINE_FAILED).

Stdlib only. Exit codes: 0 = contract holds, 1 = violations, 2 = bad input.

Usage:
  contract_check.py --config contract-config.json
  contract_check.py --config contract-config.json --agent BA   # check one agent

Config shape: see references/config.md next to this skill.
"""

from __future__ import annotations

import argparse
import glob
import re
import sys
from pathlib import Path

import strict_read as S

# The config is this skill's own file: closed. A path may be one pattern or a list of them.
PATHS = S.one_of(S.path_glob, S.list_of(S.path_glob))
CONFIG = S.record(
    {"registry": S.record({"file": S.path_glob}, {"agents_path": S.document, "publishes_key": S.line}),
     "agents": S.mapping(S.record(optional={"registry_id": S.line, "schema": PATHS, "prompts": PATHS}))},
    {"root": S.path_glob, "extra_allowed": S.list_of(S.line), "allowed_suffixes": S.list_of(S.line),
     "exempt": S.list_of(S.line)})
# An output schema is the project's JSON Schema: an object that may hold anything; the parts this
# check walks (properties.status, oneOf/anyOf/allOf, definitions) are checked as they are walked.
SCHEMA = S.record(open=True)


def registry_shape(agents_path: str, publishes_key: str) -> S.Shape:
    """The registry belongs to the pipeline and may carry anything else; the map of agents at
    `agents_path` ("" = the document itself) and each agent's list of events are checked."""
    shape = S.mapping(S.record(optional={publishes_key: S.list_of(S.line)}, open=True))
    for key in reversed([k for k in agents_path.split(".") if k]):
        shape = S.record({key: shape}, open=True)
    return shape


REGISTRY = registry_shape("agents", "publishes")      # as the shipped examples are wired

# Status literals a prompt "teaches":  "status": "X"  |  status: X  |  status = "X"
# Only UPPER_SNAKE tokens count — prose like `status: pending review` is ignored.
PROMPT_STATUS_RE = re.compile(
    r"""["']?status["']?\s*[:=]\s*["']?([A-Z][A-Z0-9_]{2,})["']?"""
)


def collect_status_enums(node: object, acc: list[str], name: str, place: str = "") -> list[str]:
    """Collect every status enum/const, recursing through oneOf/anyOf/allOf.

    Recursion is mandatory: composed variants are exactly where forbidden
    statuses hide from top-level-only checks (see references/failure-catalog.md).
    A part of the wrong kind is bad input: skipped, it would hide the statuses under it.
    """
    def part(holder: dict, key: str, kind: type, where: str):
        value = holder.get(key, kind())
        if not isinstance(value, kind):
            raise S.Damaged(f"{name}: {where}{key}: must be {'an object' if kind is dict else 'a list'}")
        return value

    if not isinstance(node, dict):
        raise S.Damaged(f"{name}: {place or 'the schema'}: must be an object")
    status = part(part(node, "properties", dict, place), "status", dict, place + "properties.")
    values = part(status, "enum", list, place + "properties.status.") + ([status["const"]] if "const" in status else [])
    acc.extend(v for v in values if isinstance(v, str))
    for key in ("oneOf", "anyOf", "allOf"):
        for i, sub in enumerate(part(node, key, list, place)):
            collect_status_enums(sub, acc, name, f"{place}{key}[{i}].")
    # `definitions`/`$defs` referenced variants
    for key in ("definitions", "$defs"):
        for sub_name, sub in part(node, key, dict, place).items():
            collect_status_enums(sub, acc, name, f"{place}{key}.{sub_name}.")
    return acc


def allowed_for(agent: str, publishes: list[str], cfg: dict) -> set[str]:
    return set(publishes) | set(cfg.get("extra_allowed", []))


def is_allowed(value: str, allowed: set[str], cfg: dict) -> bool:
    if value in allowed:
        return True
    return any(value.endswith(sfx) for sfx in cfg.get("allowed_suffixes", []))


def expand_files(base: Path, patterns: list[str] | str, what: str,
                 agent: str, errors: list[str]) -> list[Path]:
    if isinstance(patterns, str):
        patterns = [patterns]
    out: list[Path] = []
    for pat in patterns:
        hits = sorted(glob.glob(str(base / pat)))
        if not hits:
            errors.append(f"{agent}: {what} pattern matched nothing: {pat}")
        out.extend(Path(h) for h in hits)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True, help="path to contract-config.json")
    ap.add_argument("--agent", help="check a single agent id from the config map")
    args = ap.parse_args()

    cfg_path = Path(args.config)
    cfg = S.json_file(cfg_path, CONFIG)
    root = cfg_path.parent / cfg.get("root", ".")

    agents_path = cfg["registry"].get("agents_path", "")
    publishes_key = cfg["registry"].get("publishes_key", "publishes")
    agents_node = S.json_file(root / cfg["registry"]["file"], registry_shape(agents_path, publishes_key))
    for key in filter(None, agents_path.split(".")):
        agents_node = agents_node[key]

    agent_map: dict = cfg["agents"]
    if not agent_map:
        raise S.Damaged(f"{cfg_path}: agents: is empty — wiring must be explicit "
                        "(implicit derivation is a fail-open hole; see failure catalog)")
    if args.agent:
        if args.agent not in agent_map:
            raise S.Damaged(f"--agent {args.agent}: not in config agents map")
        agent_map = {args.agent: agent_map[args.agent]}

    exempt = set(cfg.get("exempt", []))
    violations: list[str] = []
    errors: list[str] = []
    checked_schemas = checked_prompts = 0

    for agent, wiring in sorted(agent_map.items()):
        if agent in exempt:
            print(f"  {agent}: exempt (named observer/ack agent)")
            continue
        entry = agents_node.get(wiring.get("registry_id", agent))
        if entry is None:
            errors.append(f"{agent}: registry has no entry "
                          f"{wiring.get('registry_id', agent)!r} — explicit wiring "
                          f"must fail loudly, fix the config")
            continue
        allowed = allowed_for(agent, entry.get(publishes_key, []), cfg)

        # 1. schema enums (recursive)
        for sp in expand_files(root, wiring.get("schema", []), "schema",
                               agent, errors):
            enum = collect_status_enums(S.json_file(sp, SCHEMA), [], str(sp))
            checked_schemas += 1
            for v in sorted(set(enum)):
                if not is_allowed(v, allowed, cfg):
                    violations.append(
                        f"{agent}: schema {sp.name} offers status {v!r} the "
                        f"registry never publishes — the status IS the routing "
                        f"event, the dispatcher would reject it every time. "
                        f"Align the enum to {sorted(allowed)} or drop it.")

        # 2. prompt exemplars
        for pp in expand_files(root, wiring.get("prompts", []), "prompt",
                               agent, errors):
            text = S.text_file(pp)
            checked_prompts += 1
            taught = {m.group(1) for m in PROMPT_STATUS_RE.finditer(text)}
            for v in sorted(taught):
                if not is_allowed(v, allowed, cfg):
                    violations.append(
                        f"{agent}: prompt {pp.name} teaches status {v!r} "
                        f"(likely inside a worked example) that the registry "
                        f"forbids — the model imitates examples over rules.")

    print(f"\nChecked {checked_schemas} schema(s), {checked_prompts} prompt "
          f"file(s) across {len(agent_map)} agent(s); {len(exempt)} exempt.")

    if errors:
        print(f"\n{len(errors)} wiring error(s):", file=sys.stderr)
        for e in errors:
            print(f"  ✗ {e}", file=sys.stderr)
        return 2
    if violations:
        print(f"\n{len(violations)} contract violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    print("✅ Contract holds: registry, schemas, and prompts agree.")
    return 0


if __name__ == "__main__":
    S.run(main)
