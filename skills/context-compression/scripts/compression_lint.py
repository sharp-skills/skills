#!/usr/bin/env python3
"""Lint a context-compaction config against the rules that keep it from
silently destroying a run.

Modern agent runtimes compact context for you — it is a config surface, not
code you write. The catch is that the *summary* model (the one that rewrites
old turns into a shorter form) has its own context window, and a handful of
settings decide whether compaction helps or quietly eats the conversation.

Checks:

  1. WINDOW (the hard rule): the compaction model's context window MUST be
     >= the main model's. If it is smaller, the very context that overflowed
     the main model cannot even be read by the summarizer — you get API errors
     and lost context, not a shorter history. This is why a tiny local model is
     the wrong summarizer for a large-window main model.

  2. MODEL DECLARED: a compaction model is named and resolvable in the model
     catalog, so its window is a known fact, not an assumption.

  3. PROTECT RECENT: protect_last_n is a positive integer — the freshest turns
     (the ones the agent is actively reasoning over) are never compacted.

  4. RATIOS: 0 < target_ratio < threshold < 1 — compaction triggers before the
     window is full and compresses to meaningfully less than the trigger, or it
     thrashes (compact, immediately over threshold again, compact...).

  5. ENABLED: compaction is on; a long multi-agent run with it off overflows
     the main window and drops context with no warning.

Config shape (config.json):
  {"enabled": true, "main_model": "big-cloud",
   "compaction": {"model": "flash", "threshold": 0.5,
                  "target_ratio": 0.2, "protect_last_n": 20}}
Catalog shape (models.json): {"big-cloud": {"context_window": 400000}, ...}

Exit codes: 0 = config is safe, 1 = violations, 2 = bad input. Stdlib only.
"""

from __future__ import annotations

import argparse
import sys

import strict_read as S

# Both files belong to the runtime, so they may carry more than is read here. What is read is checked
# for type: a ratio written as text or a window that is not a positive whole number is bad input.
# A value of the right type that breaks a rule (a ratio outside (0,1), protect_last_n of 0, a missing
# field) is a finding.
COMPACTION = S.record(optional={"model": S.line, "threshold": S.number(), "target_ratio": S.number(),
                                "protect_last_n": S.whole()}, open=True)
CONFIG = S.record({"compaction": COMPACTION}, {"enabled": S.flag, "main_model": S.line}, open=True)
CATALOG = S.mapping(S.record(optional={"context_window": S.whole(1)}, open=True))


def window_of(catalog: dict, name: "str | None") -> "int | None":
    return catalog.get(name, {}).get("context_window")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True, help="compaction config JSON")
    ap.add_argument("--models", required=True, help="model catalog JSON (name -> context_window)")
    args = ap.parse_args()

    cfg = S.json_file(args.config, CONFIG)
    catalog = S.json_file(args.models, CATALOG)
    comp = cfg["compaction"]

    violations: list[str] = []

    # 5. enabled
    if not cfg.get("enabled", False):
        violations.append(
            "compaction is not enabled — a long run will overflow the main "
            "model window and drop context silently; set enabled:true (or move "
            "the run to a model whose window fits the whole task)")

    # 2 + 1. models resolvable, then the window rule
    main_name = cfg.get("main_model")
    comp_name = comp.get("model")
    main_w = window_of(catalog, main_name)
    comp_w = window_of(catalog, comp_name)

    if main_name is None:
        violations.append("main_model is not named")
    elif main_w is None:
        violations.append(
            f"main_model {main_name!r} not in the catalog (or no context_window) "
            f"— cannot verify the window rule")
    if comp_name is None:
        violations.append(
            "compaction.model is not named — the runtime will fall back to a "
            "default summarizer you didn't choose")
    elif comp_w is None:
        violations.append(
            f"compaction.model {comp_name!r} not in the catalog (or no "
            f"context_window) — cannot verify the window rule")

    if main_w is not None and comp_w is not None and comp_w < main_w:
        violations.append(
            f"compaction model window {comp_w} < main model window {main_w} — "
            f"the summarizer cannot read the context that overflowed the main "
            f"model; this errors and loses context. Pick a summarizer whose "
            f"window is >= the main model's ({main_w}).")

    # 3. protect recent turns
    pln = comp.get("protect_last_n")
    if pln is None or pln <= 0:
        violations.append(
            "protect_last_n must be a positive integer — the freshest turns "
            "must never be compacted out from under the agent")

    # 4. ratios
    thr = comp.get("threshold")
    tgt = comp.get("target_ratio")
    if thr is None or tgt is None:
        violations.append("threshold and target_ratio must both be given, as numbers in (0,1)")
    else:
        if not 0 < thr < 1:
            violations.append(f"threshold {thr} must be in (0,1)")
        if not 0 < tgt < 1:
            violations.append(f"target_ratio {tgt} must be in (0,1)")
        if 0 < thr < 1 and 0 < tgt < 1 and not tgt < thr:
            violations.append(
                f"target_ratio {tgt} is not below threshold {thr} — compaction "
                f"would compress to at/above its own trigger and thrash")

    print(f"Linted compaction config for main_model={main_name!r}, "
          f"summarizer={comp_name!r}.")
    if violations:
        print(f"\n{len(violations)} violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
        return 1
    print("✅ Compaction config is safe: summarizer window >= main, recent turns "
          "protected, ratios sane.")
    return 0


if __name__ == "__main__":
    S.run(main)
