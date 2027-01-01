#!/usr/bin/env python3
"""Runtime status gate for event-routed multi-agent pipelines.

An agent's emitted `status` IS its routing event: a value outside the agent's
registry `publishes` routes nowhere and silently stops the pipeline. This
gate checks one emitted status against the registry and — on rejection —
prints a message that TEACHES the allowed vocabulary, so a retrying model can
converge instead of repeating the invention.

Usable two ways:
  * library:  from status_gate import gate; verdict = gate(...)
  * CLI:      status_gate.py --registry reg.json --agent X --status Y

Exit codes: 0 = status routes (or gate not applicable: exempt observer,
unknown agent, no status), 2 = status would never route (reject).

Config (optional, shares vocabulary with prompt-contracts):
  {"extra_allowed": ["PIPELINE_FAILED"], "allowed_suffixes": ["_SKIPPED"],
   "exempt": ["event_bus"], "registry": {"agents_path": "agents",
   "publishes_key": "publishes"}}

Stdlib only.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field

import strict_read as S

# What this script reads. The config is this skill's own, so it is closed; the registry belongs to the
# pipeline and may carry anything else, but what the gate uses in it is checked.
CONFIG = S.record(optional={
    "extra_allowed": S.list_of(S.line), "allowed_suffixes": S.list_of(S.line), "exempt": S.list_of(S.line),
    "registry": S.record(optional={"agents_path": S.line, "publishes_key": S.line, "id_key": S.line})})
DEFAULT_CONFIG = {
    "extra_allowed": ["PIPELINE_FAILED"],
    "allowed_suffixes": ["_SKIPPED"],
    "exempt": [],
    "registry": {"agents_path": "agents", "publishes_key": "publishes", "id_key": "id"},
}


def registry_shape(cfg: dict) -> S.Shape:
    """The registry as the config says to read it. Agents come in two documented forms:
    {agent_id: {publishes: [...]}} (native) or [{id: agent_id, publishes: [...]}, ...] (registry-ssot)."""
    reg = {**DEFAULT_CONFIG["registry"], **cfg.get("registry", {})}
    publishes = {reg["publishes_key"]: S.list_of(S.line)}
    shape = S.one_of(S.mapping(S.record(optional=publishes, open=True)),
                     S.list_of(S.record({reg["id_key"]: S.line}, publishes, open=True)))
    for key in reversed([k for k in reg["agents_path"].split(".") if k]):
        shape = S.record({key: shape}, open=True)
    return shape


REGISTRY = registry_shape({})
STATUS = S.line


@dataclass
class Verdict:
    ok: bool
    reason: str                     # ALLOWED | EXEMPT_OBSERVER | UNKNOWN_AGENT | NO_STATUS | REJECTED
    allowed: frozenset[str] = field(default_factory=frozenset)

    def message(self, agent: str, status: str | None) -> str:
        if self.ok:
            return f"{agent}: status {status!r} -> {self.reason}"
        vocab = ", ".join(sorted(self.allowed)) or "(none)"
        return (f"{agent}: status {status!r} REJECTED — it never routes. "
                f"This agent may emit: {vocab}. Re-emit the output with a "
                f"status from that vocabulary; do not invent new ones.")


def load_registry(path, cfg: dict) -> dict:
    reg = {**DEFAULT_CONFIG["registry"], **cfg.get("registry", {})}
    agents = S.json_file(path, registry_shape(cfg))
    for key in filter(None, reg["agents_path"].split(".")):
        agents = agents[key]
    if isinstance(agents, list):
        agents = {a[reg["id_key"]]: a for a in agents}
    return agents


def gate(agents: dict, agent_id: str, status: str | None, cfg: dict | None = None) -> Verdict:
    """The gate. Deterministic; derives everything from the registry + config."""
    cfg = {**DEFAULT_CONFIG, **(cfg or {})}
    publishes_key = {**DEFAULT_CONFIG["registry"], **cfg.get("registry", {})}["publishes_key"]

    # Rule 4: observers are exempt BY NAME — their status is an ack, not a bus event.
    if agent_id in cfg["exempt"]:
        return Verdict(True, "EXEMPT_OBSERVER")

    entry = agents.get(agent_id)
    # Rule 5: unknown agent = registration problem, not a status problem — fail open.
    if entry is None:
        return Verdict(True, "UNKNOWN_AGENT")
    if status is None:
        return Verdict(True, "NO_STATUS")

    # Rule 1: allowed set is DERIVED — publishes + skip forms + shared terminals.
    allowed = frozenset(entry.get(publishes_key, [])) | frozenset(cfg["extra_allowed"])
    if status in allowed or any(status.endswith(sfx) for sfx in cfg["allowed_suffixes"]):
        return Verdict(True, "ALLOWED", allowed)
    return Verdict(False, "REJECTED", allowed)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--registry", required=True, help="registry JSON (the routing source of truth)")
    ap.add_argument("--agent", required=True, help="agent id as it appears in the registry")
    ap.add_argument("--status", help="emitted status to check (omit to model 'no status emitted')")
    ap.add_argument("--config", help="optional gate config JSON (exempt list, extra_allowed, suffixes)")
    args = ap.parse_args()

    cfg = dict(DEFAULT_CONFIG)
    if args.config:
        cfg.update(S.json_file(args.config, CONFIG))
    agents = load_registry(args.registry, cfg)

    verdict = gate(agents, args.agent, args.status, cfg)
    stream = sys.stdout if verdict.ok else sys.stderr
    print(verdict.message(args.agent, args.status), file=stream)
    return 0 if verdict.ok else 2


if __name__ == "__main__":
    S.run(main)
