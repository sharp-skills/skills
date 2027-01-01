#!/usr/bin/env python3
"""
Render a multi-agent trace as a human-readable timeline.

Requires Python 3.9+. No third-party dependencies.

Usage:
  python3 scripts/trace_view.py <trace_id>
  python3 scripts/trace_view.py --latest
  python3 scripts/trace_view.py --list
  python3 scripts/trace_view.py [options]

Reads JSONL files from .context/traces/ by default. Override with:
  --traces-dir <path>
  TRACES_DIR=<path> python3 scripts/trace_view.py ...
A folder named in either way must exist: another one is never read in its place.

The summary counts the readable events, adds up the token fields of every one,
and counts as errors the events of kind "error", with status "error" or with
error text. A line that is not readable is in none of these numbers, and the
summary says how many there were. It shows lines in file order and gives one
token total for the run. --list counts the lines of each file without reading
them.

Exit codes: 0 = rendered or listed; 1 = any error (no such trace or directory,
an empty trace). A line that is not a readable event (cut off, not JSON, not
UTF-8, a field of the wrong type) is not an error: it is named on stderr and
the rest of the trace is rendered. This is a viewer for people, not a gate.

Event schema: references/event-schema.md
"""
from __future__ import annotations

import argparse
import datetime
import os
import sys
from pathlib import Path

import strict_read as S

# One line of a trace (references/event-schema.md). Other tools write it and may add fields; the
# fields the timeline shows or adds up are checked, so that text is never counted as tokens.
EVENT = S.record(optional={
    "trace_id": S.line, "span": S.line, "step": S.whole(0), "kind": S.line, "ts": S.line, "agent": S.line,
    "tool": S.nullable(S.line), "status": S.line, "input_tokens": S.whole(0), "output_tokens": S.whole(0),
    "parent": S.nullable(S.line), "error": S.nullable(S.line),
    "meta": S.nullable(S.record(optional={"goal": S.document}, open=True))}, open=True)

DEFAULT_TRACES_SUBPATH = ".context/traces"

STATUS_ICON = {
    "started": "▶",
    "ok": "✓",
    "complete": "✓",
    "error": "✗",
    "skipped": "⊘",
}

KIND_LABEL = {
    "trace_start":   "TRACE START  ",
    "trace_end":     "TRACE END    ",
    "step_start":    "STEP START   ",
    "step_complete": "STEP DONE    ",
    "tool_call":     "TOOL CALL    ",
    "tool_result":   "TOOL RESULT  ",
    "error":         "ERROR        ",
}


# ---------------------------------------------------------------------------
# Directory resolution
# ---------------------------------------------------------------------------

def find_traces_dir(override: str | None = None) -> Path:
    """Locate the traces directory, searching upward from cwd if needed."""
    if override:
        p = Path(override).expanduser()
        if not p.exists():
            sys.exit(f"error: traces directory not found: {p}")
        return p

    env = os.environ.get("TRACES_DIR")
    if env:
        p = Path(env).expanduser()
        if not p.exists():
            sys.exit(f"error: traces directory not found (TRACES_DIR): {p}")
        return p

    # Walk upward from cwd looking for .context/traces/
    for parent in [Path.cwd()] + list(Path.cwd().parents):
        candidate = parent / ".context" / "traces"
        if candidate.is_dir():
            return candidate

    # Fall back to cwd-relative default (may not exist yet — callers handle this)
    return Path(DEFAULT_TRACES_SUBPATH)


# ---------------------------------------------------------------------------
# I/O helpers
# ---------------------------------------------------------------------------

def load_trace(traces_dir: Path, trace_id: str) -> tuple[list[dict] | None, Path, int]:
    """Return (events, path, whether the file holds any line). events is None if the file does not
    exist. A line that is not a readable event is named on stderr and left out."""
    path = traces_dir / f"{trace_id}.jsonl"
    if not path.exists():
        return None, path, False

    events: list[dict] = []
    any_line = 0        # lines that are not blank, readable or not
    for lineno, raw in enumerate(path.read_bytes().split(b"\n"), 1):
        if not raw.strip():
            continue
        any_line += 1
        try:
            events.append(S.json_text(raw.decode("utf-8"), EVENT, f"line {lineno}"))
        except UnicodeDecodeError:
            print(f"  [warn] line {lineno} is not a readable event: not UTF-8 text", file=sys.stderr)
        except S.Damaged as exc:
            print(f"  [warn] line {lineno} is not a readable event: {str(exc)[len(f'line {lineno}: '):]}", file=sys.stderr)
    return events, path, any_line


def latest_trace_id(traces_dir: Path) -> str | None:
    """Return the stem of the most recently modified .jsonl file."""
    if not traces_dir.is_dir():
        return None
    files = sorted(traces_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0].stem if files else None


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_list(traces_dir: Path) -> int:
    if not traces_dir.is_dir():
        print(f"No traces directory found at {traces_dir}")
        return 1

    files = sorted(traces_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        print(f"No traces in {traces_dir}")
        return 0

    print(f"Traces in {traces_dir}/\n")
    header = f"  {'TRACE ID':<42}  {'LINES':>6}  {'SIZE':>8}  MODIFIED"
    print(header)
    print("  " + "-" * (len(header) - 2))
    for f in files:
        stat = f.stat()
        lines = sum(1 for ln in f.read_bytes().split(b"\n") if ln.strip())      # counted, not read
        mtime = datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        size = f"{stat.st_size:,}"
        print(f"  {f.stem:<42}  {lines:>6}  {size:>8}  {mtime}")
    return 0


def cmd_render(trace_id: str, traces_dir: Path, verbose: bool = False) -> int:
    events, path, any_line = load_trace(traces_dir, trace_id)

    if events is None:
        print(f"Trace not found: {path}")
        print("Run with --list to see available traces.")
        return 1

    if not any_line:
        print(f"Trace {trace_id} exists but contains no events.")
        return 1
    if not events:
        print(f"Trace {trace_id} holds no readable event; every line is named above.")
        return 1

    # --- Header ---
    start_event = next((e for e in events if e.get("kind") == "trace_start"), {})
    goal = (start_event.get("meta") or {}).get("goal", "")
    print(f"\n🧵  trace  {trace_id}")
    if goal:
        print(f'    goal  "{goal}"')
    print()

    # --- Timeline ---
    agents_seen: set[str] = set()
    tools_seen: set[str] = set()
    total_in = total_out = 0
    errors: list[dict] = []

    for e in events:
        kind    = e.get("kind", "unknown")
        ts_raw  = e.get("ts", "")
        agent   = e.get("agent") or "?"
        tool    = e.get("tool") or ""
        status  = e.get("status") or ""
        in_t    = e.get("input_tokens", 0)
        out_t   = e.get("output_tokens", 0)
        span    = e.get("span") or ""
        parent  = e.get("parent") or ""
        error   = e.get("error")

        if e.get("agent"):          # "?" stands for an event that names none
            agents_seen.add(agent)
        if tool:
            tools_seen.add(tool)
        total_in  += in_t
        total_out += out_t
        if kind == "error" or status == "error" or error:
            errors.append(e)

        ts_display = ts_raw[11:19] if len(ts_raw) >= 19 else ts_raw
        icon  = STATUS_ICON.get(status, "·")
        label = KIND_LABEL.get(kind, f"{kind:<13}")

        parts = [f"  {ts_display}  {icon}  {label}  {agent:<16}"]
        if tool:
            parts.append(f"tool:{tool:<18}")
        if in_t or out_t:
            parts.append(f"[{in_t}→{out_t}]")
        if error:
            parts.append(f"!! {error}")
        if verbose and span:
            parent_str = f" parent={parent}" if parent else ""
            parts.append(f"({span}{parent_str})")

        print("  ".join(parts))

    # --- Summary ---
    print()
    print(f"  ── {len(events)} event{'s' if len(events) != 1 else ''}  ·  {len(agents_seen)} agents  "
          f"·  {total_in:,}↑ {total_out:,}↓ tokens  "
          f"·  {len(errors)} error{'s' if len(errors) != 1 else ''}")

    if any_line > len(events):
        left_out = any_line - len(events)
        print(f"     {left_out} line{'s' if left_out != 1 else ''} not readable and left out of every number above "
              f"(named in the warnings)")
    if tools_seen:
        print(f"     tools used: {', '.join(sorted(tools_seen))}")

    if errors:
        print()
        print("  Errors:")
        for e in errors:
            ts_display = (e.get("ts") or "")[11:19]
            print(f"    [{ts_display}] {e.get('agent') or '?'}: {e.get('error') or '(no error text)'}")

    print()
    return 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        prog="trace_view.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "trace_id",
        nargs="?",
        help="Trace ID to render (filename without .jsonl). "
             "Omit to use --latest.",
    )
    parser.add_argument(
        "--latest",
        action="store_true",
        help="Render the most recently modified trace.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List all available traces with line counts and sizes (lines are counted, not read).",
    )
    parser.add_argument(
        "--traces-dir",
        metavar="DIR",
        help=f"Path to traces directory (default: {DEFAULT_TRACES_SUBPATH}, "
             "searched upward from cwd). Also settable via TRACES_DIR env var. "
             "The folder must exist.",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Show span IDs and parent relationships in the timeline.",
    )
    args = parser.parse_args()

    traces_dir = find_traces_dir(args.traces_dir)

    if args.list:
        return cmd_list(traces_dir)

    if args.latest or not args.trace_id:
        trace_id = latest_trace_id(traces_dir)
        if not trace_id:
            print(f"No traces found in {traces_dir}")
            return 1
        return cmd_render(trace_id, traces_dir, verbose=args.verbose)

    return cmd_render(args.trace_id, traces_dir, verbose=args.verbose)


if __name__ == "__main__":
    S.run(main, 1)      # exit 1 is this script's code for any error
