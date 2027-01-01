#!/usr/bin/env python3
"""Read typed signals from free-form model output where they stand alone in a listed form; report the rest.

Sometimes you can't get JSON: the producer answers in prose, or is a component
you don't control. You still need the decision out of it. A regex for the first
"approve" fails silently when the reasoning mentions "reject" before the
conclusion, when the text says "cannot approve", or when a label is given twice.

What is read is a closed list: the table "What this check reads" in SKILL.md,
one case in examples/cases.json per row. In short, a value is taken only where
it stands ALONE:

  - on a labeled line: `name: value`, `name = value` or `name is value` (the
    name may stand alone inside `**` or `__`: `**name**: value`), with nothing
    else on the line after the value; or
  - as the whole reply (the model answered just `approve`), when the spec has
    a single target.

A matched pair of quotes, bold marks, backticks or brackets around the value and
one final full stop are ignored; nothing one-sided is (`<5`, `~85`, `approve?`).
This script does not understand negation, hedging, units or sentences, so it
does not try. Words BEFORE a label (`Final verdict:`) are not read; two labels
of one target must agree. A place where the name is followed by `:`, `=` or
`is` in another way (`Score**: 6`, `subscore: 6`) is reported as not read.
The name written any other way (`Score - 6`, `Scores: 6`) is not a label and is
not compared with the labels.

Outcome per target:

  ok        - one value, standing alone; the labels of this target agree.
  not_found - no label, and no possible value in the text.
  ambiguous - a possible value is there but cannot be read safely: labels that
              disagree, a label with a value beside a label without one, a
              label line with more than the value on it ("do not approve",
              "85/100", "1,000", "85%", "<5", "approve, score 9"), a place
              that looks like a label but is not in a listed form, or a value
              mentioned only in unlabeled text. Do NOT guess: re-ask.
  invalid   - labels are there but none holds an allowed value, or the number
              is outside its bounds.

Spec (spec.json):
  {"targets": [
     {"name": "verdict", "kind": "enum", "values": ["approve", "reject", "revise"]},
     {"name": "score", "kind": "number", "min": 0, "max": 100},
     {"name": "blocking", "kind": "boolean"}]}

A number is digits 0-9 with an optional sign: a whole number of up to 30 digits
(`85`, `-3`), or a decimal of up to 15 digits after its leading zeros (`0.85`),
so that no digit is rounded away. A longer one is reported, not read. A boolean is yes/true/y/1
or no/false/n/0.

Exit codes: 0 = each target is ok, 1 = not_found/ambiguous/invalid (re-ask),
2 = bad input. Exit 0 means the text stated each value alone and consistently;
it does not mean the value is right. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import strict_read as S

TRUE = {"yes", "true", "y", "1"}
FALSE = {"no", "false", "n", "0"}

# The spec is the caller's own file: closed, one form per kind of target. The model's output is free
# text and is not declared: reading what it says is the job.
BOUND = S.number()
SPEC = S.record({"targets": S.list_of(S.one_of(
    S.record({"name": S.line, "kind": S.choice("enum"), "values": S.list_of(S.line, 1)}),
    S.record({"name": S.line, "kind": S.choice("number")}, {"min": BOUND, "max": BOUND}),
    S.record({"name": S.line, "kind": S.choice("boolean")})), 1)})


# A plain number: digits 0-9 with an optional sign. A whole number is read exactly; 30 digits is far
# past any id or timestamp. A decimal becomes a float, which holds 15 digits (leading zeros aside) without rounding. A
# longer one is not read as a value (it is reported).
WHOLE = re.compile(r"[-+]?[0-9]{1,30}")
DECIMAL = re.compile(r"[-+]?[0-9]+\.[0-9]+")
DECIMAL_DIGITS = 15
PAIRS = {"*": "*", "`": "`", '"': '"', "'": "'", "“": "”", "‘": "’", "[": "]", "(": ")"}


def bare(clause: str) -> str:
    """The clause without decoration that stands AROUND it as a matched pair (quotes, `*`,
    backticks, square or round brackets) and without one final full stop. Nothing one-sided is
    removed: `<5`, `~85`, `approve?` stay as they are, and so are not a value."""
    prev = None
    while prev != clause:
        prev = clause
        clause = clause.strip()
        if len(clause) >= 2 and PAIRS.get(clause[0]) == clause[-1]:
            clause = clause[1:-1]
        elif clause.endswith(".") and not clause.endswith(".."):
            clause = clause[:-1]
    return clause


ODD = "looks like a label but is not in a listed form: "


def label_lines(text: str, name: str) -> "tuple[list[str], list[str]]":
    """(clauses, odd). Every place where the name is followed by `:`, `=` or `is`, with nothing but
    marks and blanks between, is looked at. Where it is a label in a listed form (`name: ...`,
    `name = ...`, `name is ...`; the name not glued to a letter, digit, `_` or `-` before it, or
    alone inside one matched pair of `**` or `__`), the
    rest of its line is a clause; a value on the line after `name:` counts as its line. Where it is
    not (`Score**: 6`, `__Score:__ 6`, `subscore: 6`), the place goes to `odd`: reported, never
    skipped."""
    # Bold marks may close after the separator (`**Verdict:** approve`): a run of them that is followed
    # by a blank belongs to the label. A run that touches the value (`:**approve**`) is the value's.
    # The name alone inside one matched pair of `**` or `__` (`**Verdict**: approve`) is the same label.
    # Other marks between the name and the separator (`Verdict**: approve`) are not a listed form.
    listed = re.compile(rf"(?<![\w-]){re.escape(name)}\b[ \t]*(?::|=|\bis\b)(?:[*_`]+(?=[ \t\r\n]|$))?"
                        rf"[ \t]*(?:\r?\n[ \t]*)?([^\r\n]*)", re.I)
    paired = re.compile(rf"(?<![\w*-])(\*\*|__){re.escape(name)}\1[ \t]*(?::|=|\bis\b)(?:[*_`]+(?=[ \t\r\n]|$))?"
                        rf"[ \t]*(?:\r?\n[ \t]*)?([^\r\n]*)", re.I)
    clauses, odd = [], []
    for place in re.finditer(rf"(?={re.escape(name)}(?:[^\w\s:=]|_)*[ \t]*(?:[:=]|is\b))", text, re.I):
        label = listed.match(text, place.start()) or paired.match(text, max(place.start() - 2, 0))
        if label:
            clauses.append(label.group(label.lastindex))
        else:
            line = text[text.rfind("\n", 0, place.start()) + 1:].splitlines()[0].strip()
            odd.append(ODD + line[:60])
    return clauses, odd


def settle(text: str, name: str, exact, mentions, alone: bool):
    """One rule for every kind of target.
    exact(clause)   -> the value if the bare clause is exactly one value, else None
    mentions(text)  -> the possible values that appear somewhere in a text (for the report only).
    Each label of the target must hold the same value, alone. A label that holds anything else
    (another value, more words, no value at all) is never skipped in favour of a better one, and
    neither is a place that looks like a label and is not in a listed form."""
    values, seen, off = [], [], []
    clauses, odd = label_lines(text, name)
    for clause in clauses:
        val = exact(bare(clause))
        if val is not None:
            if val not in values:
                values.append(val)
            continue
        hits = mentions(clause)
        if hits:
            seen += [h for h in hits if h not in seen]
        else:
            off.append(bare(clause))
    if odd:  # a label this check does not read: it may hold another value
        return "ambiguous", values + odd
    if seen:  # a label line that says more than the value: negation, hedge, unit, second value
        return "ambiguous", values + [h for h in seen if h not in values]
    if len(values) > 1:  # labels disagree
        return "ambiguous", values
    if values and off:  # one label gives a value, another gives something that is not one
        return "ambiguous", values + off
    if values:
        return "ok", values[0]
    if off:
        return "invalid", off[0]
    # No label at all. If this is the only target, the whole reply may be just the value; otherwise
    # nothing in free text is read.
    val = exact(bare(text)) if alone else None
    if val is not None:
        return "ok", val
    hits = mentions(text)
    return ("ambiguous", hits) if hits else ("not_found", None)


def extract_enum(text: str, name: str, values: list[str], alone: bool = False):
    def exact(clause):
        same = [v for v in values if v.lower() == clause.lower()]
        return same[0] if len(same) == 1 else None

    def mentions(part):
        return [v for v in values if re.search(rf"(?<!\w){re.escape(v)}(?!\w)", part, re.I)]

    return settle(text, name, exact, mentions, alone)


def extract_number(text: str, name: str, lo, hi, alone: bool = False):
    def in_bounds(x):
        return (lo is None or x >= lo) and (hi is None or x <= hi)

    def exact(clause):
        if WHOLE.fullmatch(clause):
            return int(clause)
        if DECIMAL.fullmatch(clause) and len(clause.replace(".", "").lstrip("+-").lstrip("0")) <= DECIMAL_DIGITS:
            return float(clause)
        return None

    def in_label(part):
        return sorted(set(re.findall(r"[-+<>~≈]?\d+(?:[.,/]\d+)*%?", part)))

    status, val = settle(text, name, exact, in_label, alone)
    if status == "ok" and not in_bounds(val):
        return "invalid", val
    if status == "ambiguous" and label_lines(text, name) == ([], []):
        # Unlabeled text: only numbers within the bounds are candidates (a year is not a 0-100 score).
        found = re.findall(r"-?\d+(?:\.\d+)?", text)
        nums = sorted({exact(n) for n in found if exact(n) is not None and in_bounds(exact(n))})
        nums += sorted({n[:20] + "..." for n in found if exact(n) is None})  # too long to read: say so
        return ("ambiguous", nums) if nums else ("not_found", None)
    return status, val


def extract_bool(text: str, name: str, alone: bool = False):
    def exact(clause):
        word = clause.lower()
        return True if word in TRUE else False if word in FALSE else None

    def mentions(part):
        toks = set(re.findall(r"[a-z]+|\d+", part.lower()))
        return [w for w, known in (("true", TRUE), ("false", FALSE)) if toks & known]

    return settle(text, name, exact, mentions, alone)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--spec", required=True, help="extraction spec JSON")
    ap.add_argument("--output", required=True, help="raw model output text")
    args = ap.parse_args()

    targets = S.json_file(args.spec, SPEC)["targets"]
    try:
        data = Path(args.output).read_bytes()
    except OSError as exc:
        raise S.Damaged(f"{args.output}: cannot be read: {exc.strerror or exc}") from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        # The model's output is unusable, the caller's input is fine: exit 1 (re-ask), not 2.
        print(f"✗ the output is not UTF-8 text: {exc}; re-ask.", file=sys.stderr)
        return 1

    problems: list[str] = []
    alone = len(targets) == 1
    for t in targets:
        name, kind = t["name"], t["kind"]
        if kind == "enum":
            status, val = extract_enum(text, name, t["values"], alone)
        elif kind == "number":
            status, val = extract_number(text, name, t.get("min"), t.get("max"), alone)
        else:
            status, val = extract_bool(text, name, alone)
        if status == "ok":
            print(f"  {name} = {val!r}")
        else:
            problems.append(f"{name}: {status} ({val!r}) — not stated alone and consistently; do not guess, re-ask"
                            if status == "ambiguous" else f"{name}: {status} ({val!r})")

    if problems:
        print(f"\n{len(problems)} unresolved target(s):", file=sys.stderr)
        for p in problems:
            print(f"  ✗ {p}", file=sys.stderr)
        return 1
    print("✅ Each target has one value that stands alone on a labeled line (or is the whole reply), and "
          "its labels agree. Only the forms listed under \"What this check reads\" in SKILL.md are read; "
          "whether the value is right was not checked.")
    return 0


if __name__ == "__main__":
    S.run(main)
