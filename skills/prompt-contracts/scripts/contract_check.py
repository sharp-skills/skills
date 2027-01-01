#!/usr/bin/env python3
"""Static contract check for multi-agent pipelines.

Compares three layers of a multi-agent system on output statuses:

  1. registry  — which events each agent may publish (the source of truth)
  2. schemas   — which `status` values each agent's output schema lists
  3. prompts   — which status names each agent's prompt writes down (incl. examples)

Rule: for every non-exempt agent, every status a schema lists or a prompt writes
must be a registry-published event of that agent, an allowed suffix form (e.g.
*_SKIPPED), or a globally allowed value (e.g. PIPELINE_FAILED).

What is read:
  schemas   every value of `enum` and `const` of the `status` property, in the
            schema itself and in every part that applies to the same output: `$ref`
            (inside the file, or to another file by relative path),
            `$defs`/`definitions`, `anyOf`, `oneOf`, `allOf`, `if`/`then`/`else`,
            `dependentSchemas`, a `patternProperties` pattern that matches "status",
            `additionalProperties`/`unevaluatedProperties` where `status` is not a
            listed property, and an `enum`/`const` of whole outputs. A value that is
            not text (null, a number, true) is a violation: it cannot be a routing
            event. Statuses under `not` are not offered and not collected. A
            reference that cannot be followed (a URL, an anchor, `$dynamicRef`,
            `$recursiveRef`) is reported as NOT CHECKED and the run ends with exit
            2: it is never passed. Not read: schemas of array items, and statuses
            inside other properties.
  prompts   a text search, not an understanding of the prompt. It reads a list of
            values after the word `status` (plain, quoted, in backticks, bold or
            _status_):
              after `:` or `=`      a quoted value, whatever is between the quotes
                                    ("status": "success"), or a word that begins
                                    with two CAPITALS (status: SUCCESS);
              after `->`, to, is, of, as, be, must be (should, will, may, can), or
              directly              a word that begins with two CAPITALS, bare or
                                    quoted (Set status to SUCCESS, status `OK`).
            "one of", "either", "any of" may stand before the list. The list goes on
            after `|`, `/`, "or" or a comma ("A" | "B", A, B or C); inside quotes
            `|` separates values ("A|B"). After a comma, a value followed by a colon
            is the next key of an example, not a status. Emphasis marks and the
            brackets ( [ < around a value are stepped over ([A, B], <A>); a quote
            that does not close is read to the end of the line. Every value is compared
            whole: a placeholder ("<one of your events>") or a phrase in quotes is
            reported like any other status the registry does not list; reword it
            or name it in `extra_allowed`. Everything the earlier version of this
            search found (status: or status = and three or more CAPITALS) is still
            found. NOT seen: a status in unquoted lower case (status: success), a
            word that does not begin with two capitals (Success), a quoted value
            that does not begin with two capitals after a word such as "is", a
            value on another line than `status`, a value after any other word or
            sign ("and", "else", ";", "{"), a status described in words. The list
            ends at the first thing that is none of the above, and the rest of the
            line is not read.
  registry  every agent in it must be mapped under `agents` or named in `exempt`
            (not checked with --agent).

Stdlib only. Exit codes: 0 = no forbidden status found in what is read (above),
1 = violations, 2 = bad input, or a part that could not be checked.

Usage:
  contract_check.py --config contract-config.json
  contract_check.py --config contract-config.json --agent BA   # check one agent

Config shape: see references/config.md next to this skill.
"""

from __future__ import annotations

import argparse
import glob
import json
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
# check walks (properties.status, $ref, oneOf/anyOf/allOf, if/then/else, definitions) are checked as
# they are walked.
SCHEMA = S.record(open=True)


def registry_shape(agents_path: str, publishes_key: str) -> S.Shape:
    """The registry belongs to the pipeline and may carry anything else; the map of agents at
    `agents_path` ("" = the document itself) and each agent's list of events are checked."""
    shape = S.mapping(S.record(optional={publishes_key: S.list_of(S.line)}, open=True))
    for key in reversed([k for k in agents_path.split(".") if k]):
        shape = S.record({key: shape}, open=True)
    return shape


REGISTRY = registry_shape("agents", "publishes")      # as the shipped examples are wired

# The prompt search. A text search for known written forms (listed in the text at the top).
STATUS_WORD = re.compile(r"""(?<![A-Za-z0-9_])(?:status|_status_)(?![A-Za-z0-9_])["'`*]*[ \t]*"""
                         r"""(?P<link>[:=]|->|→|(?:(?:must|should|will|may|can)[ \t]+be|to|is|of|as|be)\b)?"""
                         r"""[ \t]*(?:(?:one of|either|any of)\b:?[ \t]*)?""", re.IGNORECASE)
# A value: whatever stands between two quotes of one kind (to the end of the line, if the quote does
# not close), or a word that begins with two capitals. The word is taken to its end (letters, digits,
# _ . -), so that nothing is cut off it. Emphasis marks and brackets around a value are stepped over.
STATUS_VALUE = re.compile(r"""[*_\[(<]*(?:(?P<q>["'`])(?P<quoted>(?:(?!(?P=q))[^\n])*)(?:(?P=q)|$)"""
                          r"""|(?P<bare>[A-Z][A-Z0-9_][A-Za-z0-9_.-]*))[*\])>]*""", re.MULTILINE)
STATUS_MORE = re.compile(r"""[ \t]*(?:(?P<comma>,)(?:[ \t]*or\b)?|\||/|\bor\b)[ \t]*""")
TWO_CAPITALS = re.compile(r"[A-Z][A-Z0-9_]")
# What this search read at the start of this skill; kept, so that nothing found then is missed now.
EARLIER_FORM = re.compile(r"""["']?status["']?\s*[:=]\s*["']?([A-Z][A-Z0-9_]{2,})["']?""")


def prompt_statuses(text: str) -> set:
    """The status values the text writes in a known form, each one whole."""
    values = {found.group(1) for found in EARLIER_FORM.finditer(text)}
    for found in STATUS_WORD.finditer(text):
        key_value = found.group("link") in (":", "=")
        at, after_comma = found.end(), False
        while True:
            value = STATUS_VALUE.match(text, at)
            if not value:
                break
            # `"status": "A", "confidence": 82`: after a comma, what a colon follows is the next key.
            if after_comma and re.match(r"[ \t]*:", text[value.end():]):
                break
            if value.group("bare"):
                values.add(value.group("bare").rstrip(".-_"))
            elif key_value or TWO_CAPITALS.match(value.group("quoted").lstrip()):
                values.update(piece.strip() for piece in value.group("quoted").split("|"))
            else:
                break       # a quoted phrase after a word such as "is": not a form this search reads
            more = STATUS_MORE.match(text, value.end())
            if not more:
                break
            at, after_comma = more.end(), bool(more.group("comma"))
    return values


SAME_OUTPUT_LISTS = ("oneOf", "anyOf", "allOf")
SAME_OUTPUT_PARTS = ("if", "then", "else")
SAME_OUTPUT_MAPS = ("definitions", "$defs", "dependentSchemas")
OTHER_PROPERTIES = ("additionalProperties", "unevaluatedProperties")
NOT_FOLLOWED = ("$dynamicRef", "$recursiveRef")


class SchemaWalk:
    """Collect every status enum/const of one output schema, through every part that applies to the
    same output. A part of the wrong kind is bad input: skipped, it would hide the statuses under it.
    A reference that cannot be followed goes to `unchecked`: it may hold statuses nobody read."""

    def __init__(self) -> None:
        self.found: set = set()
        self.not_text: set = set()      # values that are not text, as they are written in JSON
        self.unchecked: list = []
        self.seen: set = set()
        self.docs: dict = {}

    def load(self, path: Path) -> dict:
        key = str(path.resolve())
        if key not in self.docs:
            self.docs[key] = S.json_file(path, SCHEMA)
        return self.docs[key]

    def part(self, holder: dict, key: str, kind: type, where: str):
        value = holder.get(key, kind())
        if not isinstance(value, kind):
            raise S.Damaged(f"{where}{key}: must be {'an object' if kind is dict else 'a list'}")
        return value

    def resolve(self, ref: object, path: Path, where: str):
        """(the part `ref` points to, its file, its place), or None with a line in `unchecked`."""
        if not isinstance(ref, str):
            raise S.Damaged(f"{where}$ref: must be text")
        target, _, pointer = ref.partition("#")
        if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", target) or (pointer and not pointer.startswith("/")):
            self.unchecked.append(f"{where}$ref {ref!r}: not a path in a file; what it points to was not read")
            return None
        to = path.parent / target if target else path
        if target and not to.is_file():
            self.unchecked.append(f"{where}$ref {ref!r}: no such file next to the schema; what it points to was not read")
            return None
        node = self.load(to)
        for step in pointer.split("/")[1:]:
            step = step.replace("~1", "/").replace("~0", "~")
            if isinstance(node, list) and step.isdigit() and int(step) < len(node):
                node = node[int(step)]
            elif isinstance(node, dict) and step in node:
                node = node[step]
            else:
                raise S.Damaged(f"{where}$ref {ref!r}: points to nothing in {to.name}")
        return node, to, pointer

    def listed(self, values: list) -> None:
        """Every listed value counts: text as a status name, anything else as a value that is not text."""
        for v in values:
            if isinstance(v, str):
                self.found.add(v)
            else:
                self.not_text.add(json.dumps(v, ensure_ascii=False, sort_keys=True)[:80])

    def values(self, status: object, path: Path, where: str, depth: int = 0) -> None:
        """The names a `status` schema lists: its own enum/const and those of the parts it is built from."""
        if isinstance(status, bool):
            return
        if not isinstance(status, dict):
            raise S.Damaged(f"{where.rstrip('.')}: must be an object")
        if depth > 50:
            self.unchecked.append(f"{where}: nested or self-referring too deep; not read to its end")
            return
        self.listed(self.part(status, "enum", list, where) + ([status["const"]] if "const" in status else []))
        for key in SAME_OUTPUT_LISTS:
            for i, sub in enumerate(self.part(status, key, list, where)):
                self.values(sub, path, f"{where}{key}[{i}].", depth + 1)
        for key in SAME_OUTPUT_PARTS:
            if key in status:
                self.values(status[key], path, f"{where}{key}.", depth + 1)
        for key in NOT_FOLLOWED:
            if key in status:
                self.unchecked.append(f"{where}{key}: this check does not follow it")
        if "$ref" in status:
            there = self.resolve(status["$ref"], path, where)
            if there:
                self.values(there[0], there[1], f"{there[1]}: #{there[2]}: ", depth + 1)

    def walk(self, node: object, path: Path, where: str, at: tuple = None) -> None:
        if isinstance(node, bool):       # `true` and `false` are schemas that list nothing
            return
        if not isinstance(node, dict):
            raise S.Damaged(f"{where.rstrip(': .')}: must be an object")
        if at is not None:
            if at in self.seen:
                return
            self.seen.add(at)
        properties = self.part(node, "properties", dict, where)
        if "status" in properties:
            self.values(properties["status"], path, where + "properties.status.")
        by_pattern = False
        for pattern, sub in self.part(node, "patternProperties", dict, where).items():
            try:
                hit = re.search(pattern, "status")
            except (re.error, RecursionError, OverflowError):
                self.unchecked.append(f"{where}patternProperties: the pattern {pattern!r} could not be tried on \"status\"")
                continue
            if hit:
                by_pattern = True
                self.values(sub, path, f"{where}patternProperties.{pattern}.")
        if "status" not in properties and not by_pattern:
            for key in OTHER_PROPERTIES:
                if key in node:
                    self.values(node[key], path, f"{where}{key}.")
        # An enum/const of whole outputs: the status inside each listed output counts.
        whole = self.part(node, "enum", list, where) + ([node["const"]] if "const" in node else [])
        self.listed([v["status"] for v in whole if isinstance(v, dict) and "status" in v])
        for key in SAME_OUTPUT_LISTS:
            for i, sub in enumerate(self.part(node, key, list, where)):
                self.walk(sub, path, f"{where}{key}[{i}].")
        for key in SAME_OUTPUT_PARTS:
            if key in node:
                self.walk(node[key], path, f"{where}{key}.")
        for key in SAME_OUTPUT_MAPS:
            for sub_name, sub in self.part(node, key, dict, where).items():
                self.walk(sub, path, f"{where}{key}.{sub_name}.")
        for key in NOT_FOLLOWED:
            if key in node:
                self.unchecked.append(f"{where}{key}: this check does not follow it")
        if "$ref" in node:
            there = self.resolve(node["$ref"], path, where)
            if there:
                self.walk(there[0], there[1], f"{there[1]}: #{there[2]}: ", at=(str(there[1].resolve()), there[2]))


def collect_status_enums(path: Path) -> tuple:
    """(status names the schema file lists, listed values that are not text, parts that could not be checked)."""
    walk = SchemaWalk()
    walk.walk(walk.load(path), path, f"{path}: ", at=(str(path.resolve()), ""))
    return sorted(walk.found), sorted(walk.not_text), walk.unchecked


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
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
    unchecked: list[str] = []
    checked_schemas = checked_prompts = checked_agents = exempt_agents = 0

    # Every agent of the registry is mapped or named exempt: one that the config leaves out is
    # an agent nobody checks, and is reported, not passed over.
    if not args.agent:
        mapped = {wiring.get("registry_id", agent) for agent, wiring in agent_map.items()}
        for registry_id in sorted(set(agents_node) - mapped - exempt):
            errors.append(f"registry agent {registry_id!r} is not in the config: map it under "
                          f"agents, or name it in exempt")

    for agent, wiring in sorted(agent_map.items()):
        if agent in exempt or wiring.get("registry_id", agent) in exempt:
            print(f"  {agent}: exempt (named observer/ack agent)")
            exempt_agents += 1
            continue
        checked_agents += 1
        entry = agents_node.get(wiring.get("registry_id", agent))
        if entry is None:
            errors.append(f"{agent}: registry has no entry "
                          f"{wiring.get('registry_id', agent)!r} — explicit wiring "
                          f"must fail loudly, fix the config")
            continue
        allowed = allowed_for(agent, entry.get(publishes_key, []), cfg)
        if not wiring.get("schema") and not wiring.get("prompts"):
            errors.append(f"{agent}: has neither schema nor prompts: nothing of it would be checked")

        # 1. schema enums (recursive)
        for sp in expand_files(root, wiring.get("schema", []), "schema",
                               agent, errors):
            enum, not_text, not_followed = collect_status_enums(sp)
            unchecked.extend(not_followed)
            checked_schemas += 1
            for v in not_text:
                violations.append(
                    f"{agent}: schema {sp.name} lists a status that is not text: {v} — "
                    f"a status must be the name of a routing event.")
            for v in enum:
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
            for v in sorted(prompt_statuses(text)):
                if not is_allowed(v, allowed, cfg):
                    violations.append(
                        f"{agent}: prompt {pp.name} teaches status {v!r} "
                        f"(likely inside a worked example) that the registry "
                        f"forbids — the model imitates examples over rules. If it is a "
                        f"placeholder or a phrase, reword it or name it in extra_allowed.")

    print(f"\nRead {checked_schemas} schema(s) and {checked_prompts} prompt file(s) of "
          f"{checked_agents} agent(s); {exempt_agents} agent(s) exempt.")

    if errors:
        print(f"\n{len(errors)} wiring error(s):", file=sys.stderr)
        for e in errors:
            print(f"  ✗ {e}", file=sys.stderr)
    if violations:
        print(f"\n{len(violations)} contract violation(s):", file=sys.stderr)
        for v in violations:
            print(f"  ✗ {v}", file=sys.stderr)
    if unchecked:
        print(f"\nNOT CHECKED, {len(unchecked)} schema part(s) this check cannot follow; they may list "
              f"statuses nobody read. Put the definition in the file or next to it:", file=sys.stderr)
        for u in unchecked:
            print(f"  ? {u}", file=sys.stderr)
    if errors or unchecked:
        return 2
    if violations:
        return 1
    if not checked_schemas and not checked_prompts:
        print("Nothing was read: every agent looked at is exempt.")
        return 0
    read = []
    if checked_schemas:
        read.append(f"the `status` enum/const of {checked_schemas} schema(s) (through $ref, $defs, "
                    f"anyOf/oneOf/allOf, if/then/else)")
    if checked_prompts:
        read.append(f"{checked_prompts} prompt file(s), searched as text for the written forms listed in "
                    f"--help; a status written another way is not seen")
    print("✅ No status outside the registry found in what was read: " + " and ".join(read)
          + ("." if not args.agent else ". With --agent the rest of the registry is not looked at."))
    return 0


if __name__ == "__main__":
    S.run(main)
