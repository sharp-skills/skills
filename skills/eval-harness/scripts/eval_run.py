#!/usr/bin/env python3
"""Evaluate observability-tracing JSONL runs with a deterministic structural rubric."""

from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys
from typing import Any

import ask_helper
import strict_read as S

DEFAULT_REQUIRED_EVENT_FIELDS = {
    "trace_id": "str",
    "span": "str",
    "step": "int",
    "kind": "str",
    "ts": "str",
    "agent": "str",
    "status": "str",
    "input_tokens": "int",
    "output_tokens": "int",
    "parent": "any",
}

DEFAULT_RUBRIC: dict[str, Any] = {
    "min_score": 80,
    "scored_kinds": ["step_complete"],
    "required_event_fields": DEFAULT_REQUIRED_EVENT_FIELDS,
    "required_meta_fields": [],
    "required_output_fields": [],
    "output_fields_meta_key": "output_fields",
    "confidence": {"meta_key": "confidence", "threshold": 0.7, "required": False, "blocking": True},
    "schema": {"meta_key": "schema_valid", "required": False},
    "alerts": {"meta_keys": ["alerts", "flags"], "blocking_labels": ["error", "blocked", "policy_violation"]},
    "blocking_statuses": ["error"],
    "weights": {"shape": 40, "contract": 25, "confidence": 15, "schema": 10, "status_alerts": 10},
}

BLOCKING_PREFIXES = (
    "MISSING_REQUIRED_FIELD:",
    "INVALID_TYPE:",
    "MISSING_CONTRACT_FIELD:",
    "LOW_CONFIDENCE:",
    "SCHEMA_INVALID:",
    "EVENT_STATUS_ERROR:",
    "EVENT_ERROR_PRESENT:",
    "ALERT_PRESENT:",
    "NO_SCORABLE_EVENTS",
)


# What this script reads. The rubric and the baseline are this skill's own files: closed. A rubric is
# merged over the defaults, so every key of it is optional; a key that is present must be right.
TYPE_NAMES = ("any", "str", "int", "number", "bool", "list", "dict")
NAMES = S.list_of(S.line)
SCORE = S.number(0, 100)
RUBRIC = S.record(optional={
    "min_score": SCORE, "scored_kinds": NAMES, "required_event_fields": S.mapping(S.choice(*TYPE_NAMES)),
    "required_meta_fields": NAMES, "required_output_fields": NAMES, "output_fields_meta_key": S.line,
    "confidence": S.record(optional={"meta_key": S.line, "threshold": S.number(0, 1e9), "required": S.flag, "blocking": S.flag}),
    "schema": S.record(optional={"meta_key": S.line, "required": S.flag}),
    "alerts": S.record(optional={"meta_keys": NAMES, "blocking_labels": NAMES}),
    "blocking_statuses": NAMES,
    "weights": S.record(optional={name: SCORE for name in DEFAULT_RUBRIC["weights"]})})
BASELINE = S.record({"overall": SCORE, "agent_scores": S.mapping(SCORE)},
                    {"version": S.whole(1), "trace": S.line, "saved_at": S.line, "min_score": SCORE,
                     "flags": NAMES, "scored_events": S.whole(0)})
# A trace event is what is inspected: any object. A missing field or one of the wrong type is a flag
# of the rubric, not bad input. (A line that is not JSON, or holds NaN or infinity, is bad input.)
EVENT = S.record(open=True)
# The judge's verdict.
VERDICT = S.record({"score": SCORE, "label": S.choice("pass", "warn", "fail")}, {"findings": S.list_of(S.record(open=True))})


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_rubric(path: str | None) -> dict[str, Any]:
    if not path:
        return dict(DEFAULT_RUBRIC)
    merged = deep_merge(DEFAULT_RUBRIC, S.json_file(path, RUBRIC))
    total = sum(merged["weights"].values())
    if round(total, 6) != 100.0:        # partial overrides are merged: the five weights together must still be 100
        raise S.Damaged(f"{path}: weights: must sum to 100, got {total:g}")
    return merged


def find_latest_trace(traces_dir: pathlib.Path) -> pathlib.Path:
    if not traces_dir.exists():
        raise S.Damaged(f"traces dir not found: {traces_dir}")
    candidates = sorted(traces_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise S.Damaged(f"no .jsonl traces found in {traces_dir}")
    return candidates[0]


def resolve_trace_path(trace_id: str | None, latest: bool, traces_dir: pathlib.Path) -> pathlib.Path:
    if latest:
        return find_latest_trace(traces_dir)
    if not trace_id:
        raise S.Damaged("provide trace_id or --latest")
    candidate = pathlib.Path(trace_id)
    if candidate.exists():
        return candidate
    name = trace_id if trace_id.endswith(".jsonl") else f"{trace_id}.jsonl"
    path = traces_dir / name
    if not path.exists():
        raise S.Damaged(f"trace not found: {path}")
    return path


def load_events(path: pathlib.Path) -> list[dict[str, Any]]:
    events = S.json_lines(path, EVENT)
    if not events:
        raise S.Damaged(f"{path}: the trace is empty")
    return events


def type_ok(value: Any, type_name: str) -> bool:
    if type_name == "any":
        return True
    if type_name == "str":
        return isinstance(value, str)
    if type_name == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "bool":
        return isinstance(value, bool)
    if type_name == "list":
        return isinstance(value, list)
    if type_name == "dict":
        return isinstance(value, dict)
    return True


def flag(flags: list[str], text: str) -> None:
    flags.append(text)


def scored(event: dict[str, Any], rubric: dict[str, Any]) -> bool:
    return isinstance(event.get("kind"), str) and event["kind"] in rubric["scored_kinds"]


def blocked(event: dict[str, Any], rubric: dict[str, Any]) -> bool:
    return isinstance(event.get("status"), str) and event["status"] in rubric["blocking_statuses"]


def get_meta(event: dict[str, Any]) -> dict[str, Any]:
    meta = event.get("meta")
    return meta if isinstance(meta, dict) else {}


def output_field_names(meta: dict[str, Any], key: str) -> set[str]:
    value = meta.get(key)
    if isinstance(value, dict):
        return {str(k) for k in value.keys()}
    if isinstance(value, list):
        return {str(v) for v in value}
    return set()


def score_event(event: dict[str, Any], event_index: int, rubric: dict[str, Any]) -> tuple[float, list[str]]:
    flags: list[str] = []
    weights = rubric["weights"]
    score = 0.0

    shape_checks = 0
    shape_passes = 0
    for field, type_name in rubric["required_event_fields"].items():
        shape_checks += 1
        if field not in event:
            flag(flags, f"MISSING_REQUIRED_FIELD:{event_index}:{field}")
        elif not type_ok(event[field], type_name):
            flag(flags, f"INVALID_TYPE:{event_index}:{field}")
        else:
            shape_passes += 1
    score += weights["shape"] * (shape_passes / shape_checks if shape_checks else 1.0)

    meta = get_meta(event)
    contract_checks = 0
    contract_passes = 0
    for field in rubric["required_meta_fields"]:
        contract_checks += 1
        if field in meta:
            contract_passes += 1
        else:
            flag(flags, f"MISSING_CONTRACT_FIELD:{event_index}:meta.{field}")

    produced_fields = output_field_names(meta, rubric["output_fields_meta_key"])
    for field in rubric["required_output_fields"]:
        contract_checks += 1
        if field in produced_fields:
            contract_passes += 1
        else:
            flag(flags, f"MISSING_CONTRACT_FIELD:{event_index}:{field}")
    contract_ratio = contract_passes / contract_checks if contract_checks else 1.0
    score += weights["contract"] * contract_ratio

    conf_cfg = rubric["confidence"]
    conf_key, conf_required, conf_threshold = conf_cfg["meta_key"], conf_cfg["required"], conf_cfg["threshold"]
    conf_value = meta.get(conf_key)
    if conf_value is None:
        if conf_required:
            flag(flags, f"MISSING_CONTRACT_FIELD:{event_index}:meta.{conf_key}")
            conf_ratio = 0.0
        else:
            conf_ratio = 0.75
    elif isinstance(conf_value, (int, float)) and not isinstance(conf_value, bool):
        # finite: the reader refuses a trace line that holds NaN, infinity or a number that overflows
        if conf_value >= conf_threshold:
            conf_ratio = 1.0
        else:
            low_conf_flag = "LOW_CONFIDENCE" if conf_cfg["blocking"] else "LOW_CONFIDENCE_INFO"
            flag(flags, f"{low_conf_flag}:{event_index}:{conf_value}")
            conf_ratio = max(0.0, conf_value / conf_threshold) if conf_threshold else 0.0
    else:
        flag(flags, f"INVALID_TYPE:{event_index}:meta.{conf_key}")
        conf_ratio = 0.0
    score += weights["confidence"] * conf_ratio

    schema_key, schema_required = rubric["schema"]["meta_key"], rubric["schema"]["required"]
    schema_value = meta.get(schema_key)
    if schema_value is True:
        schema_ratio = 1.0
    elif schema_value is False:
        flag(flags, f"SCHEMA_INVALID:{event_index}")
        schema_ratio = 0.0
    elif schema_required:
        flag(flags, f"MISSING_CONTRACT_FIELD:{event_index}:meta.{schema_key}")
        schema_ratio = 0.0
    else:
        schema_ratio = 0.75
    score += weights["schema"] * schema_ratio

    status_ratio = 1.0
    if blocked(event, rubric):
        flag(flags, f"EVENT_STATUS_ERROR:{event_index}:{event['status']}")
        status_ratio = 0.0
    if event.get("error"):
        flag(flags, f"EVENT_ERROR_PRESENT:{event_index}")
        status_ratio = 0.0

    blocking_labels = {v.lower() for v in rubric["alerts"]["blocking_labels"]}
    for key in rubric["alerts"]["meta_keys"]:
        value = meta.get(key)
        labels: list[str] = []
        if isinstance(value, list):
            labels = [str(item) for item in value]
        elif isinstance(value, str) and value:
            labels = [value]
        elif isinstance(value, dict):
            labels = [str(k) for k, enabled in value.items() if enabled]
        for label in labels:
            if not blocking_labels or label.lower() in blocking_labels:
                flag(flags, f"ALERT_PRESENT:{event_index}:{label}")
                status_ratio = 0.0
    score += weights["status_alerts"] * status_ratio

    return max(0.0, min(100.0, score)), flags


def _judge_digest(events: list[dict[str, Any]], rubric: dict[str, Any]) -> dict[str, Any]:
    """The digest to send a judge: a few labels per scored event, not the outputs.
    The `meta` values are copied as the trace holds them; nothing is checked or removed."""
    rows = []
    for i, e in enumerate(events, 1):
        if not scored(e, rubric):
            continue
        meta = get_meta(e)
        rows.append({
            "i": i, "agent": e.get("agent"), "status": e.get("status"),
            # meant to be enum-ish / boolean / numeric labels; free text logged here is sent too
            "event": meta.get("event"), "confidence": meta.get("confidence"),
            "schema_valid": meta.get("schema_valid"), "alert": meta.get("alert"),
        })
    return {"events": rows}


def llm_judge(events: list[dict[str, Any]], rubric: dict[str, Any],
              cmd: str | None = None) -> tuple:
    """Judging seam: the judge sees run labels, not the outputs.

    Returns (verdict, why): the verdict, or None and why there is none.

    - `cmd is None`  -> (None, None) (the historical stub; structural-only CI).
    - `cmd` given    -> shell out to an external judge CLI (a prompt with the
      first 6,000 characters of the digest, appended as the last arg), expect a JSON verdict, and **fail soft**:
      any problem (missing binary, timeout, exit code other than 0, output that
      is not exactly one verdict object) gives None, never a fabricated score. The result is advisory and kept separate from the
      structural score — it never changes the structural exit code. Promoting a
      judge score to a release gate is a project-local decision *after*
      calibration (see references/judge.md), not this seam's job.
    """
    if not cmd:
        return None, None
    prompt = (
        "You are an independent content-quality judge for a multi-agent run. "
        "You are given a SANITIZED digest (event shape and labels only, no raw "
        "outputs). Assess overall content quality and return ONLY JSON: "
        '{"score": 0-100, "label": "pass|warn|fail", "findings": '
        '[{"i": <event-index>, "severity": "low|medium|high", "reason": "..."}]}.'
        "\n\nDIGEST:\n" + json.dumps(_judge_digest(events, rubric), ensure_ascii=False)[:6000]
    )
    return ask_helper.ask(cmd, prompt, VERDICT)


def bar(score: float, width: int = 24) -> str:
    filled = round((score / 100.0) * width)
    return "█" * filled + "░" * (width - filled)


def evaluate(events: list[dict[str, Any]], rubric: dict[str, Any]) -> dict[str, Any]:
    all_flags: list[str] = []
    per_agent: dict[str, list[float]] = {}
    scored_count = 0

    for idx, event in enumerate(events, 1):
        # Parse every event for blocking runtime failures.
        if blocked(event, rubric):
            flag(all_flags, f"EVENT_STATUS_ERROR:{idx}:{event.get('status')}")
        if event.get("error"):
            flag(all_flags, f"EVENT_ERROR_PRESENT:{idx}")

        if not scored(event, rubric):
            continue
        scored_count += 1
        score, flags = score_event(event, idx, rubric)
        all_flags.extend(flags)
        agent = str(event.get("agent", "unknown"))
        per_agent.setdefault(agent, []).append(score)

    if scored_count == 0:
        flag(all_flags, "NO_SCORABLE_EVENTS")

    agent_scores = {agent: statistics.mean(scores) for agent, scores in sorted(per_agent.items())}
    overall = statistics.mean(agent_scores.values()) if agent_scores else 0.0
    return {"overall": overall, "agent_scores": agent_scores, "flags": sorted(set(all_flags)), "scored_events": scored_count}


def is_blocking(flag_text: str) -> bool:
    return flag_text.startswith(BLOCKING_PREFIXES)


def save_baseline(path: pathlib.Path, trace_path: pathlib.Path, result: dict[str, Any], min_score: float) -> None:
    import datetime

    payload = {
        "version": 1,
        "trace": trace_path.name,
        "saved_at": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "min_score": min_score,
        "overall": round(result["overall"], 4),
        "agent_scores": {agent: round(score, 4) for agent, score in result["agent_scores"].items()},
        "flags": result["flags"],
        "scored_events": result["scored_events"],
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        raise S.Damaged(f"cannot write baseline: {exc}") from exc


def load_baseline(path: pathlib.Path) -> dict[str, Any]:
    return S.json_file(path, BASELINE)


def compare_to_baseline(result: dict[str, Any], baseline: dict[str, Any], max_drop: float) -> tuple[list[str], list[str]]:
    """Return (report_lines, regressions). Any regression should fail CI."""
    lines: list[str] = []
    regressions: list[str] = []

    base_overall = baseline["overall"]
    delta = result["overall"] - base_overall
    lines.append(f"overall: {base_overall:.1f} -> {result['overall']:.1f} ({delta:+.1f})")
    if delta < -max_drop:
        regressions.append(f"OVERALL_SCORE_DROP:{delta:+.1f}")

    base_agents = baseline["agent_scores"]
    for agent in sorted(set(base_agents) | set(result["agent_scores"])):
        old = base_agents.get(agent)
        new = result["agent_scores"].get(agent)
        if old is None:
            lines.append(f"agent {agent}: (new) -> {new:.1f}")
        elif new is None:
            lines.append(f"agent {agent}: {old:.1f} -> (missing)")
            regressions.append(f"AGENT_MISSING:{agent}")
        else:
            agent_delta = new - old
            lines.append(f"agent {agent}: {old:.1f} -> {new:.1f} ({agent_delta:+.1f})")
            if agent_delta < -max_drop:
                regressions.append(f"AGENT_SCORE_DROP:{agent}:{agent_delta:+.1f}")

    base_flags = set(baseline.get("flags", []))
    new_flags = [item for item in result["flags"] if item not in base_flags]
    for item in new_flags:
        lines.append(f"new flag: {item}")
        if is_blocking(item):
            regressions.append(f"NEW_BLOCKING_FLAG:{item}")
    return lines, regressions


def print_report(trace_path: pathlib.Path, result: dict[str, Any], min_score: float, judge_result: Any, judge_requested: bool, judge_why: str | None = None) -> None:
    print(f"trace: {trace_path}")
    print(f"scored events: {result['scored_events']}")
    print("\nper-agent structural score:")
    if result["agent_scores"]:
        for agent, score in result["agent_scores"].items():
            print(f"  {agent:24} {score:6.1f}  {bar(score)}")
    else:
        print("  (none)")
    print(f"\noverall structural score: {result['overall']:.1f}")
    print(f"minimum passing score:    {min_score:.1f}")

    flags = result["flags"]
    print("\nflags:")
    if flags:
        for item in flags:
            marker = "BLOCK" if is_blocking(item) else "INFO"
            print(f"  [{marker}] {item}")
    else:
        print("  none")

    if judge_requested:
        print("\njudge (advisory, separate from the structural score):")
        if judge_result is None:
            if judge_why:
                print(f"  unavailable: --judge-cmd failed soft ({judge_why}); structural score unchanged")
            else:
                print("  unavailable: llm_judge() stub returned None; pass --judge-cmd to wire a real judge")
            print("  [INFO] JUDGE_UNAVAILABLE")
        else:
            print(json.dumps(judge_result, indent=2, sort_keys=True))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate an observability-tracing JSONL run with a deterministic structural rubric.",
    )
    parser.add_argument("trace_id", nargs="?", help="Trace id, trace JSONL path, or filename under --traces-dir")
    parser.add_argument("--latest", action="store_true", help="Evaluate the most recently modified .jsonl trace")
    parser.add_argument("--traces-dir", default=".context/traces", help="Directory containing per-trace JSONL files")
    parser.add_argument("--rubric", help="Optional JSON rubric config to merge over defaults")
    parser.add_argument("--min-score", type=S.option(SCORE), help="Override the rubric minimum passing score")
    parser.add_argument("--judge", action="store_true", help="Show the judge section; without --judge-cmd it reports the judge as unavailable")
    parser.add_argument("--judge-cmd", help="External judge CLI; a digest of run labels (not the answers, first 6000 characters) is appended as the last arg; JSON verdict on stdout; fails soft (advisory, never gates the structural score)")
    parser.add_argument("--baseline", help="Compare against a saved baseline JSON; regressions fail the run")
    parser.add_argument("--save-baseline", help="Write this run's scores/flags to a baseline JSON (after comparison, if both given)")
    parser.add_argument("--max-drop", type=S.option(SCORE), default=0.0, help="Allowed score drop vs baseline before failing (default 0)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.trace_id and args.latest:
        raise S.Damaged("--latest and trace_id are mutually exclusive")
    rubric = load_rubric(args.rubric)
    min_score = args.min_score if args.min_score is not None else rubric["min_score"]
    baseline = load_baseline(pathlib.Path(args.baseline)) if args.baseline else None
    trace_path = resolve_trace_path(args.trace_id, args.latest, pathlib.Path(args.traces_dir))
    events = load_events(trace_path)
    result = evaluate(events, rubric)
    judge_requested = args.judge or bool(args.judge_cmd)
    judge_result, judge_why = llm_judge(events, rubric, args.judge_cmd) if judge_requested else (None, None)
    print_report(trace_path, result, min_score, judge_result, judge_requested, judge_why)

    regressions: list[str] = []
    if baseline is not None:
        lines, regressions = compare_to_baseline(result, baseline, args.max_drop)
        print(f"\nbaseline comparison ({args.baseline}):")
        for line in lines:
            print(f"  {line}")
        if regressions:
            print("  regressions:")
            for item in regressions:
                print(f"    [BLOCK] {item}")
        else:
            print("  no regressions")
    if args.save_baseline:
        save_baseline(pathlib.Path(args.save_baseline), trace_path, result, min_score)
        print(f"\nbaseline saved: {args.save_baseline}")

    blocking_flags = [item for item in result["flags"] if is_blocking(item)]
    if result["overall"] < min_score or blocking_flags or regressions:
        return 1
    return 0


if __name__ == "__main__":
    S.run(main)
