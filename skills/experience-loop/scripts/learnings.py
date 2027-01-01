#!/usr/bin/env python3
"""Persistent agent experience: EMA confidence + structured learnings.

One JSON file holds per-agent experience:

  {"version": 1, "last_updated": "...",
   "agents": {"analyst": {
      "session_count": 12,
      "ema_confidence": 76.4,
      "learnings": [{"ts": "...", "category": "schema_drift",
                     "insight": "...", "outcome": "...", "retired": false}]}}}

Subcommands:
  record           add a learning and fold confidence into the EMA
  show [agent]     print current experience (all agents or one)
  check-staleness  exit 1 if the file as a whole hasn't been written in --max-age-days
                   (not checked per agent)

One writer at a time: there is no lock, and parallel record calls lose entries. Only the latest
EMA is kept, no history. Retiring an entry is a hand edit of the file.

EMA: new = alpha*observation + (1-alpha)*old, alpha default 0.3 — recent
behavior dominates, ancient history fades, one outlier moves it but can't decide it.

Exit codes: 0 ok · 1 stale (check-staleness only) · 2 bad input. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import strict_read as S

EMA_ALPHA = 0.3
BOOTSTRAP_CONFIDENCE = 70.0   # a new agent starts at a typical floor, not at 0

# What this script reads: its own store, and three numbers on the command line.
LEARNING = S.record({"ts": S.line, "category": S.line, "insight": S.document, "outcome": S.document},
                    {"retired": S.flag})
STORE = S.record({"agents": S.mapping(S.record({"session_count": S.whole(0), "ema_confidence": S.number(0, 100),
                                                "learnings": S.list_of(LEARNING)}))},
                 {"version": S.whole(1), "last_updated": S.nullable(S.line), "_fails_because": S.document})
CONFIDENCE = S.number(0, 100)
ALPHA = S.number(0, 1)
MAX_AGE_DAYS = S.number(0)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def load(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "last_updated": None, "agents": {}}
    return S.json_file(path, STORE)


def save(path: Path, doc: dict) -> None:
    doc["last_updated"] = now_iso()
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def ema(old: float, observation: float, alpha: float) -> float:
    return round(alpha * observation + (1 - alpha) * old, 3)


def cmd_record(args) -> int:
    if bool(args.category or args.insight) and not (args.category and args.insight and args.outcome):
        raise S.Damaged("a learning needs --category, --insight AND --outcome "
                        "(unstructured entries can't be counted, so they can't graduate)")
    path = Path(args.file)
    doc = load(path)
    agent = doc["agents"].setdefault(args.agent, {
        "session_count": 0,
        "ema_confidence": BOOTSTRAP_CONFIDENCE,
        "learnings": [],
    })
    agent["session_count"] += 1
    old = agent["ema_confidence"]
    agent["ema_confidence"] = ema(old, args.confidence, args.alpha)
    if args.category:
        agent["learnings"].append({
            "ts": now_iso(), "category": args.category,
            "insight": args.insight, "outcome": args.outcome, "retired": False,
        })
    save(path, doc)
    print(f"{args.agent}: sessions={agent['session_count']} "
          f"ema {old:.1f} -> {agent['ema_confidence']:.1f}"
          + (f" · learning[{args.category}] recorded" if args.category else ""))
    return 0


def cmd_show(args) -> int:
    doc = load(Path(args.file))
    agents = doc["agents"]
    names = [args.agent] if args.agent else sorted(agents)
    if args.agent and args.agent not in agents:
        raise S.Damaged(f"no such agent: {args.agent}")
    print(f"last_updated: {doc.get('last_updated')}")
    for name in names:
        a = agents[name]
        active = [l for l in a["learnings"] if not l.get("retired")]
        cats: dict[str, int] = {}
        for l in active:
            cats[l["category"]] = cats.get(l["category"], 0) + 1
        top = ", ".join(f"{c}×{n}" for c, n in
                        sorted(cats.items(), key=lambda kv: -kv[1])[:3]) or "—"
        print(f"  {name:<20} ema={a['ema_confidence']:5.1f} "
              f"sessions={a['session_count']:<4} "
              f"active_learnings={len(active):<3} top: {top}")
        if args.agent:
            for l in active:
                print(f"    [{l['category']}] {l['insight']} -> {l['outcome']}")
    return 0


def cmd_staleness(args) -> int:
    path = Path(args.file)
    doc = load(path)
    last = doc.get("last_updated")
    if not last:
        print(f"STALE: {path} has never been written — the capture end of the "
              f"loop is not wired", file=sys.stderr)
        return 1
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(last.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        raise S.Damaged(f"{path}: last_updated: is not a date and time: {last}") from None
    days = age.total_seconds() / 86400
    if days > args.max_age_days:
        print(f"STALE: last write {days:.1f} days ago (max {args.max_age_days}) — "
              f"a memory nobody writes is decoration; check the recorder hook",
              file=sys.stderr)
        return 1
    print(f"fresh: the file was last written {days:.1f} days ago (max {args.max_age_days}); "
          f"single agents are not checked")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("record", help="record a run's confidence (+ optional learning); one writer at a time")
    r.add_argument("--file", required=True)
    r.add_argument("--agent", required=True)
    r.add_argument("--confidence", type=S.option(CONFIDENCE), required=True, help="0..100 for this run")
    r.add_argument("--alpha", type=S.option(ALPHA), default=EMA_ALPHA)
    r.add_argument("--category")
    r.add_argument("--insight")
    r.add_argument("--outcome")
    r.set_defaults(fn=cmd_record)

    s = sub.add_parser("show", help="print experience (all agents or one)")
    s.add_argument("agent", nargs="?")
    s.add_argument("--file", required=True)
    s.set_defaults(fn=cmd_show)

    c = sub.add_parser("check-staleness", help="exit 1 if the file as a whole has not been written lately (not per agent)")
    c.add_argument("--file", required=True)
    c.add_argument("--max-age-days", type=S.option(MAX_AGE_DAYS), default=14)
    c.set_defaults(fn=cmd_staleness)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    S.run(main)
