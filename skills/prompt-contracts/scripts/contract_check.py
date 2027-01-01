#!/usr/bin/env python3
"""Static contract check for multi-agent pipelines.

Compares three layers of a multi-agent system on output statuses:

  1. registry  - which events each agent may publish (the source of truth)
  2. schemas   - which `status` values each agent's output schema lists
  3. prompts   - which status names each agent's prompt writes in the two forms below

Rule: for each agent that is not exempt, a status read from a schema or a prompt
must be a registry-published event of that agent, an allowed suffix form (e.g.
*_SKIPPED), or a globally allowed value (e.g. PIPELINE_FAILED).

WHAT THIS CHECK READS. This table is the whole promise; a status written any other
way is not compared.

  Schemas (JSON)
    S1  properties.status.enum      {"properties": {"status": {"enum": ["BA_COMPLETE"]}}}
    S2  properties.status.const     {"properties": {"status": {"const": "BA_COMPLETE"}}}
    S3  variants of the output      oneOf / anyOf / allOf, if / then / else,
                                    dependentSchemas: each part is read like the schema
    S4  definitions / $defs         each entry is read like the schema
    S5  variants inside the status  "status": {"anyOf": [{"const": "A"}, {"enum": ["B"]}]}
                                    (oneOf / anyOf / allOf, if / then / else)
    S6  $ref                        to a place in the same file ("#/$defs/Status") or
                                    in another file by relative path ("common.json#/x"),
                                    counted from the folder of the schema file
    S7  a listed value that is      null, a number, true: a violation, it cannot be a
        not text                    routing event
  Prompts (text, line by line)
    P1  status: NAME                status: BA_COMPLETE      status = BA_COMPLETE
    P2  "status": "NAME"            {"status": "BA_COMPLETE"}   'status': 'BA_COMPLETE'
        NAME is a capital letter followed by two or more capitals, digits or `_`.
        `status` is in lower case and may end a longer word (exit_status: FAILED);
        the quotes are " or ' and the name stands directly between them.
  Registry
    R1  agents                      each agent of the registry is mapped under `agents`
                                    or named in `exempt` (not looked at with --agent)

What is outside the table, and what the program does about it:
  NOT READ     listed, the exit code does not change. A prompt line where the letters
               "status" stand (any case) in another form, or where more capitals follow
               the name that was read (status: A | B - only A is read); a prompt or
               schema file in which nothing was read; `patternProperties`, a schema
               under `additionalProperties`/`unevaluatedProperties`, and an enum/const
               of whole outputs, at a place that is read.
  NOT CHECKED  listed, exit 2. A reference that cannot be followed: a URL, an anchor,
               a file that is not there, `$dynamicRef`, `$recursiveRef`. `$id` is not
               read: it does not change where a reference is looked for.
  not seen     a status on a prompt line without the letters "status" (a list under a
               heading, a status described in words); statuses of array items and
               inside other properties of a schema; statuses under `not`.
What the published version 1.0 of this search found in a prompt is still found: the
name is compared also where it is cut from a longer word or the quotes do not pair
(status: SUCCESSful gives SUCCESS), and the line is listed as NOT READ as well.

Stdlib only. Exit codes: 0 = no forbidden status in the forms of the table,
1 = violations, 2 = bad input, or a part that is NOT CHECKED.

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

# The prompt search: the two written forms of the table, and nothing else.
# READ_FORM is the search of the published version 1.0, unchanged: its values are the ones compared.
READ_FORM = re.compile(r"""["']?status["']?\s*[:=]\s*["']?([A-Z][A-Z0-9_]{2,})["']?""")
# The same two forms written whole, on one line: the name is not cut from a longer word and the
# quotes pair. A place where "status" stands and this does not match is listed as NOT READ.
WHOLE_FORM = re.compile(r"""status["']?[ \t]*[:=][ \t]*(?:(?P<q>["'])[A-Z][A-Z0-9_]{2,}(?P=q)|[A-Z][A-Z0-9_]{2,}(?!["']))"""
                        r"""(?![A-Za-z0-9_-])(?!\.[A-Za-z0-9])""")
MORE_CAPITALS = re.compile(r"(?<![A-Za-z0-9_])[A-Z][A-Z0-9_]{2,}")


def prompt_statuses(text: str) -> set:
    """The status names the text writes in the forms P1 and P2."""
    return {found.group(1) for found in READ_FORM.finditer(text)}


def prompt_lines_not_read(text: str) -> list:
    """Numbers of the lines that hold the letters "status" outside a whole form, or capitals after one.
    By construction, each place where "status" stands is inside a whole form or on a line listed here."""
    numbers = []
    for number, line in enumerate(text.split("\n"), 1):
        lower, at, doubt, after = line.lower(), 0, False, None
        while True:
            place = lower.find("status", at)
            if place < 0:
                break
            if after is not None and MORE_CAPITALS.search(line[after:place]):
                doubt = True
            whole = WHOLE_FORM.match(line, place)
            if whole:
                at = after = whole.end()
            else:
                doubt, at = True, place + len("status")
        if doubt or (after is not None and MORE_CAPITALS.search(line[after:])):
            numbers.append(number)
    return numbers


VARIANT_LISTS = ("oneOf", "anyOf", "allOf")
VARIANT_PARTS = ("if", "then", "else")
VARIANT_MAPS = ("definitions", "$defs", "dependentSchemas")
OTHER_PROPERTIES = ("additionalProperties", "unevaluatedProperties")
NOT_FOLLOWED = ("$dynamicRef", "$recursiveRef")


class SchemaWalk:
    """Collect the status enum/const of one output schema, through the parts the table names.
    A part of the wrong kind is bad input: skipped, it would hide the statuses under it.
    A reference that cannot be followed goes to `unchecked`; a keyword that may hold a status and is
    not in the table goes to `not_read`."""

    def __init__(self) -> None:
        self.found: set = set()
        self.not_text: set = set()      # values that are not text, as they are written in JSON
        self.unchecked: list = []
        self.not_read: list = []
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
        """Text counts as a status name, anything else as a value that is not text."""
        for v in values:
            if isinstance(v, str):
                self.found.add(v)
            else:
                self.not_text.add(json.dumps(v, ensure_ascii=False, sort_keys=True)[:80])

    def values(self, status: object, path: Path, where: str, depth: int = 0) -> None:
        """The names a `status` schema lists: its own enum/const and those of its variants (S1, S2, S5, S6)."""
        if isinstance(status, bool):
            return
        if not isinstance(status, dict):
            raise S.Damaged(f"{where.rstrip('.')}: must be an object")
        if depth > 50:
            self.unchecked.append(f"{where}: nested or self-referring too deep; not read to its end")
            return
        self.listed(self.part(status, "enum", list, where) + ([status["const"]] if "const" in status else []))
        for key in VARIANT_LISTS:
            for i, sub in enumerate(self.part(status, key, list, where)):
                self.values(sub, path, f"{where}{key}[{i}].", depth + 1)
        for key in VARIANT_PARTS:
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
        """One output schema, or a part that is read like one (S3, S4, S6)."""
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
        for key in VARIANT_LISTS:
            for i, sub in enumerate(self.part(node, key, list, where)):
                self.walk(sub, path, f"{where}{key}[{i}].")
        for key in VARIANT_PARTS:
            if key in node:
                self.walk(node[key], path, f"{where}{key}.")
        for key in VARIANT_MAPS:
            for sub_name, sub in self.part(node, key, dict, where).items():
                self.walk(sub, path, f"{where}{key}.{sub_name}.")
        for key in NOT_FOLLOWED:
            if key in node:
                self.unchecked.append(f"{where}{key}: this check does not follow it")
        if "$ref" in node:
            there = self.resolve(node["$ref"], path, where)
            if there:
                self.walk(there[0], there[1], f"{there[1]}: #{there[2]}: ", at=(str(there[1].resolve()), there[2]))
        # Outside the table, and cheap to notice: keywords that may hold a status at a place that is read.
        if "patternProperties" in node:
            self.not_read.append(f"{where}patternProperties")
        for key in OTHER_PROPERTIES:
            if isinstance(node.get(key), dict) and node[key] and "status" not in properties:
                self.not_read.append(f"{where}{key}")
        for key in ("enum", "const"):
            whole = node[key] if key == "enum" and isinstance(node.get(key), list) else [node.get(key)]
            if any(isinstance(v, dict) and "status" in v for v in whole):
                self.not_read.append(f"{where}{key} of whole outputs")


def collect_status_enums(path: Path) -> tuple:
    """(status names the schema file lists, listed values that are not text, parts NOT CHECKED, places NOT READ)."""
    walk = SchemaWalk()
    walk.walk(walk.load(path), path, f"{path}: ", at=(str(path.resolve()), ""))
    return sorted(walk.found), sorted(walk.not_text), walk.unchecked, walk.not_read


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
    not_read: list[str] = []
    names_read = 0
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
            enum, not_text, not_followed, outside = collect_status_enums(sp)
            unchecked.extend(not_followed)
            not_read.extend(f"{agent}: schema {o}: may hold a status; not in the table" for o in outside)
            if not enum and not not_text:
                not_read.append(f"{agent}: schema {sp.name}: no status enum or const in the places of the table")
            checked_schemas += 1
            names_read += len(enum) + len(not_text)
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
            taught = sorted(prompt_statuses(text))
            names_read += len(taught)
            lines = prompt_lines_not_read(text)
            if lines:
                shown = ", ".join(map(str, lines[:20])) + (f" and {len(lines) - 20} more" if len(lines) > 20 else "")
                not_read.append(f"{agent}: prompt {pp.name}: line(s) {shown}: \"status\" in another form than "
                                f"P1/P2, or more capitals after the name that was read")
            elif not taught:
                not_read.append(f"{agent}: prompt {pp.name}: no status in the forms P1/P2")
            for v in taught:
                if not is_allowed(v, allowed, cfg):
                    violations.append(
                        f"{agent}: prompt {pp.name} teaches status {v!r} "
                        f"(likely inside a worked example) that the registry "
                        f"forbids — the model imitates examples over rules.")

    print(f"\nRead {checked_schemas} schema(s) and {checked_prompts} prompt file(s) of "
          f"{checked_agents} agent(s), {names_read} status name(s) in them; {exempt_agents} agent(s) exempt.")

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
    if not_read:
        print(f"\nNOT READ, {len(not_read)} place(s) outside the table \"What this check reads\" (--help); "
              f"nothing there was compared, look at them yourself:", file=sys.stderr)
        for n in not_read:
            print(f"  ? {n}", file=sys.stderr)
    if errors or unchecked:
        return 2
    if violations:
        return 1
    if not checked_schemas and not checked_prompts:
        print("Nothing was read: every agent looked at is exempt.")
        return 0
    print(f"✅ No status outside the registry among the {names_read} name(s) read. Only the forms listed "
          f"in the table \"What this check reads\" (--help, SKILL.md) are read"
          + (f"; {len(not_read)} place(s) are listed above as NOT READ" if not_read else "")
          + ("." if not args.agent else ". With --agent the rest of the registry is not looked at."))
    return 0


if __name__ == "__main__":
    S.run(main)
