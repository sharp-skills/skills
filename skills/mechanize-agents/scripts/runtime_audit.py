#!/usr/bin/env python3
"""Runtime audit for mechanized agents.

Cross-checks the routing registry against a handler manifest (two JSON files;
the handler code itself is never read):

  1. every registry agent with runtime "code"/"hybrid" has a manifest handler;
  2. every event the manifest declares for a handler is that agent's registry publish-event
     (same-events-out rule — the rest of the pipeline must not notice a flip);
  3. every handler the manifest marks "hybrid" declares a defer_status, and that status is NOT a
     registry event of any agent (defer is an internal hand-off, not routing);
  4. manifest handlers that point at agents the registry doesn't know fail
     loudly.

Not reported: registry events the handler does not declare, a runtime that differs
between the two files, a registry runtime other than code/hybrid/llm (read as an
LLM agent), a module that does not exist.

Manifest shape (handlers.json):
  {"agents": {
     "publisher": {"runtime": "code",   "module": "handlers/git.py",
                    "events": ["GITHUB_PR_OPENED", "GITHUB_MERGED"]},
     "cost_gate":   {"runtime": "hybrid", "module": "handlers/cost.py",
                    "events": ["COST_GATE_PASSED", "COST_GATE_BLOCKED"],
                    "defer_status": "ANALYST_REQUIRED"}}}

Registry: agents map with `publishes` and optional `runtime` per agent
(same format as the rest of this bundle). Both files must hold the map under
the key `agents` (or the one given with --agents-path); the manifest may hold
nothing else, and a handler only the four keys shown above.

Exit codes: 0 = contract holds, 1 = violations, 2 = bad input. Stdlib only.
"""

from __future__ import annotations

import argparse
import sys

import strict_read as S

# The manifest is this skill's own file: closed. The registry belongs to the pipeline and may carry
# anything else, but what the audit uses in it is checked.
HANDLER = S.record(optional={"runtime": S.choice("code", "hybrid"), "module": S.path_glob,
                             "events": S.list_of(S.line), "defer_status": S.line})
REGISTRY_AGENT = S.record(optional={"publishes": S.list_of(S.line), "runtime": S.line}, open=True)


def manifest_shape(key: str = "agents") -> S.Shape:
    return S.record({key: S.mapping(HANDLER)})


def registry_shape(key: str = "agents") -> S.Shape:
    return S.record({key: S.mapping(REGISTRY_AGENT)}, open=True)


MANIFEST, REGISTRY = manifest_shape(), registry_shape()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--registry", required=True, help="routing registry JSON")
    ap.add_argument("--manifest", required=True, help="handler manifest JSON")
    ap.add_argument("--agents-path", default="agents", help="key of the agents map in both files")
    args = ap.parse_args()

    reg_agents = S.json_file(args.registry, registry_shape(args.agents_path))[args.agents_path]
    man_agents = S.json_file(args.manifest, manifest_shape(args.agents_path))[args.agents_path]

    all_events: set[str] = set()
    for a in reg_agents.values():
        all_events |= set(a.get("publishes", []))

    violations: list[str] = []

    # 1. registry code/hybrid agents must have handlers
    for aid, entry in sorted(reg_agents.items()):
        runtime = entry.get("runtime", "llm")
        if runtime in ("code", "hybrid") and aid not in man_agents:
            violations.append(
                f"{aid}: registry says runtime={runtime!r} but the manifest has "
                f"no handler — the dispatcher would fan out to nothing")

    for aid, h in sorted(man_agents.items()):
        entry = reg_agents.get(aid)
        # 4. explicit wiring fails loudly
        if entry is None:
            violations.append(
                f"{aid}: manifest handler for an agent the registry doesn't "
                f"know — fix the id or remove the handler (silent skips are "
                f"how unguarded surface is born)")
            continue
        allowed = set(entry.get("publishes", []))
        runtime = h.get("runtime", "code")

        # 2. same events out
        for ev in h.get("events", []):
            if ev not in allowed:
                violations.append(
                    f"{aid}: handler may emit {ev!r} which is not in the "
                    f"registry publishes {sorted(allowed)} — a flip must keep "
                    f"the same events out, or every consumer changes too")

        # 3. hybrid defer contract
        if runtime == "hybrid":
            defer = h.get("defer_status")
            if defer is None:
                violations.append(
                    f"{aid}: hybrid handler without defer_status — the code "
                    f"path has no declared way to hand ambiguity to the LLM")
            elif defer in all_events:
                violations.append(
                    f"{aid}: defer_status {defer!r} is a registry event — "
                    f"defer is an internal hand-off, not a bus event; routing "
                    f"it doubles the event surface")

    checked = len(man_agents)
    print(f"Checked {checked} handler(s) against {len(reg_agents)} registry agent(s).")
    if violations:
        print(f"\n{len(violations)} violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    print("✅ No violations: every code/hybrid agent has a manifest entry, declared events are in the "
          "registry, and hybrid defer statuses are not bus events. The handler code was not read.")
    return 0


if __name__ == "__main__":
    S.run(main)
