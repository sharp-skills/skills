#!/usr/bin/env python3
"""Damage every input of every skill script and fail on a crash, a hang or a damaged input taken as good.

The calls come from each skill's examples/cases.json, the same list its self-test runs
(scripts/shared/run_cases.py). This check starts each script itself, in a fresh copy of the skill, so
there is no call it cannot see. For every case it runs:

  1. the case unchanged: the result must be the expected one, and the data files the script opens
     must be the declared ones (a file read but not declared, or declared but not read, is red);
  2. by value: every value in every declared JSON, JSON-lines or CSV input is replaced in turn by
     values of the wrong kind (another type, out of range, infinity, a control character, a missing
     or an unknown key; in a CSV file each cell by odd texts, and the rows by structure). Only
     replacements that the declared shape refuses are kept, one of each kind of refusal per place,
     and each must give the refusal the case declares: exit 2 and the reader's message by default,
     or `refused` in the case (exit 1, a warning, a note). Every declared input of every case is
     damaged on its own, also when two inputs have the same content;
  3. by bytes: cut, emptied, not UTF-8, random bytes, deep nesting, a number too long. If the reader
     and the declared shape refuse the result, the same refusal is required; if they accept it, the
     script must still not crash.
A case that expects exit 2, or says "damage": false, shows a refusal already and is only run unchanged.

Before that, for the whole repository:
  - scripts/shared/ files (strict_read.py, ask_helper.py, run_cases.py, selftest.sh) and their copies
    in the skills are the same byte for byte;
  - no skill script decodes input itself (json.load(s), json.JSONDecoder, raw_decode, csv.reader,
    csv.DictReader): that is the reader's work;
  - every script has a case, and every data fixture under examples/ is declared by a case.
The few exceptions are listed with reasons in scripts/ci/damage-exceptions.txt.

  python3 scripts/ci/damage_cases.py                       # all skills, seed 1
  python3 scripts/ci/damage_cases.py --only status-gates --seed 7

Standard library only, no network, nothing written outside temporary folders.
Exit 0 = clean and fully covered, 1 = failures, 2 = something is not tested or not declared.
"""
import argparse
import ast
import csv
import fnmatch
import hashlib
import importlib.util
import io
import json
import os
import random
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
EXCEPTIONS = "scripts/ci/damage-exceptions.txt"
KINDS = ("no-case", "decodes")
SHARED = {"strict_read.py": "scripts", "ask_helper.py": "scripts", "run_cases.py": "examples", "selftest.sh": "examples"}
DECODERS = {("json", "load"), ("json", "loads"), ("json", "JSONDecoder"), ("csv", "reader"), ("csv", "DictReader")}
INFINITY = "\u0001infinity\u0001"
CELLS = ["", " ", "x", "0", "-1", "1.5", "99999999999", "2026-13-45", "not run yet"]      # odd texts for a CSV cell
ODD = [None, True, 0, -1, 1.5, 10 ** 30, "", "x", "a\u0000b", "a\nb", "\ud800", "(", "/x/../y", [], {}, [None],
       {"": None}, INFINITY]

# Loaded into every Python process a case starts: notes each file opened, and whether to read or write.
WATCHER = r'''
import os, sys


def _watch():
    log = os.environ.get("DAMAGE_OPENED")
    if not log:
        return
    fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)

    def hook(event, args):
        if event != "open" or not isinstance(args[0], (str, bytes)):
            return
        mode, flags = args[1], args[2] or 0
        if (mode and mode[0] in "wx") or (mode is None and flags & (os.O_TRUNC | os.O_EXCL)):
            kind = "w"          # made or emptied by the script: whatever it reads back is its own output
        elif (mode is None and flags & 3 != os.O_WRONLY) or (mode and ("r" in mode or "+" in mode)):
            kind = "r"
        else:
            kind = "w"
        try:
            os.write(fd, (kind + "\t" + os.path.realpath(os.fsdecode(args[0])) + "\n").encode("utf-8", "surrogateescape"))
        except Exception:
            pass
    sys.addaudithook(hook)


_watch()
'''


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(Path(path).parent))
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
        sys.modules.pop(name, None)
    return module


def read_exceptions(root):
    """Lines of `kind path -- reason`. Returns ({kind: {path: reason}}, problems)."""
    entries, problems = {k: {} for k in KINDS}, []
    path = root / EXCEPTIONS
    for n, text in enumerate(path.read_text(encoding="utf-8").splitlines() if path.exists() else [], 1):
        text = text.strip()
        if not text or text.startswith("#"):
            continue
        head, _, reason = text.partition(" -- ")
        words = head.split()
        if len(words) != 2 or words[0] not in KINDS or not reason.strip():
            problems.append("%s:%d: expected `kind path -- reason`, kind one of %s" % (EXCEPTIONS, n, ", ".join(KINDS)))
        elif not (root / words[1]).is_file():
            problems.append("%s:%d: %s does not exist; delete the line" % (EXCEPTIONS, n, words[1]))
        else:
            entries[words[0]][words[1]] = reason.strip()
    return entries, problems


def decodes(path):
    """Lines of a script that decode JSON or CSV themselves."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module in ("json", "csv"):
            found.append(node.lineno)
        elif isinstance(node, ast.Attribute) and (node.attr == "raw_decode" or (
                isinstance(node.value, ast.Name) and (node.value.id, node.attr) in DECODERS)):
            found.append(node.lineno)
    return sorted(set(found))


# ------------------------------------------------------------------------------------------ damage
def dump(doc):
    return json.dumps(doc, ensure_ascii=True).replace(json.dumps(INFINITY), "1e999")


def places(doc):
    """(holder, key) of every value inside a document."""
    for key in (doc if isinstance(doc, dict) else range(len(doc)) if isinstance(doc, list) else ()):
        yield doc, key
        yield from places(doc[key])


def bounds(shape, seen=None):
    """The numbers just outside every range a shape declares."""
    seen = set() if seen is None else seen
    if id(shape) in seen or not hasattr(shape, "__dict__"):
        return []
    seen.add(id(shape))
    out = [v + d for v, d in ((getattr(shape, "least", None), -1), (getattr(shape, "most", None), 1))
           if isinstance(v, (int, float)) and not isinstance(v, bool)]
    for part in vars(shape).values():
        for one in (part.values() if isinstance(part, dict) else part if isinstance(part, (list, tuple)) else [part]):
            out += bounds(one, seen)
    return out


def by_value(text, refuses, shape, rnd):
    """Documents made from `text` by one wrong value each, that the shape refuses: [(label, text, message)].
    One is kept for each kind of refusal at each place (places that differ only by a number count as one)."""
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        return []
    odd = ODD + sorted(set(bounds(shape)))
    made = []

    def keep(label):
        body = dump(doc)
        message = refuses(body)
        if message:
            made.append((label, body, message))

    for value in odd:                                   # the whole document
        saved, doc = doc, value
        keep("the whole document = %s" % dump(value)[:30])
        doc = saved
    for holder, key in list(places(doc)):
        saved = holder[key]
        for value in odd:
            holder[key] = value
            keep("%s = %s" % (key, dump(value)[:30]))
        holder[key] = saved
        if isinstance(holder, dict):
            del holder[key]
            keep("%s removed" % key)
            holder[key] = saved     # goes to the end of the object; the order of keys carries no meaning
    for holder in [doc] + [h[k] for h, k in places(doc)]:
        if isinstance(holder, dict) and "not_a_known_key" not in holder:
            holder["not_a_known_key"] = 1
            keep("an unknown key added")
            del holder["not_a_known_key"]
    rnd.shuffle(made)
    kinds = {}
    for label, body, message in made:
        kinds.setdefault(re.sub(r"\d+", "#", message), (label, body, message))
    return list(kinds.values())


def csv_damage(text):
    lines = text.split("\n")
    last = max((i for i, l in enumerate(lines) if l.strip()), default=0)
    return [("heading changed", "x" + text), ("a cell added", "\n".join(lines[:last] + [lines[last] + ",extra"] + lines[last + 1:])),
            ("a cell dropped", "\n".join(lines[:last] + [lines[last].rpartition(",")[0]] + lines[last + 1:])),
            ("a quote left open", "\n".join(lines[:last] + [lines[last] + ',"open'] + lines[last + 1:])),
            ("a line break inside a cell", "\n".join(lines[:last] + ['"a\nb",' + lines[last]] + lines[last + 1:]))]


def csv_cells(text, refuses):
    """The file with one cell of one row replaced, for every cell and every odd text that the declared
    table refuses there: [(label, text, message)], one for each different refusal."""
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error:
        return []
    kinds = {}
    for r in range(1, len(rows)):
        for c in range(len(rows[r])):
            saved = rows[r][c]
            for value in CELLS:
                rows[r][c] = value
                out = io.StringIO(newline="")
                csv.writer(out, lineterminator="\n").writerows(rows)
                message = refuses(out.getvalue())
                if message:
                    kinds.setdefault(message, ("row %d, cell %d = %r" % (r, c + 1, value), out.getvalue(), message))
            rows[r][c] = saved
    return list(kinds.values())


def by_bytes(raw, rnd):
    kind = rnd.choice(["empty", "cut", "not utf-8", "random bytes", "deep nesting", "bare value", "huge number", "a key twice"])
    if kind == "empty":
        return kind, b""
    if kind == "cut":
        return kind, raw[:rnd.randrange(len(raw) + 1)]
    if kind == "not utf-8":
        at = rnd.randrange(len(raw) + 1)
        return kind, raw[:at] + b"\xff\xfe\x80" + raw[at:]
    if kind == "random bytes":
        return kind, bytes(rnd.randrange(256) for _ in range(rnd.randrange(1, 400)))
    if kind == "deep nesting":
        return kind, b"[" * 100000 + b"]" * 100000
    if kind == "huge number":
        return kind, re.sub(rb"\d+|$", b"9" * 5000, raw, count=1)
    if kind == "a key twice":
        return kind, re.sub(rb'("[^"\\]*"\s*:)', rb'\1 0, \1', raw, count=1)
    return kind, dump(rnd.choice(ODD)).encode()


# -------------------------------------------------------------------------------------------- skill
class Skill:
    def __init__(self, path, root, work, seed, rounds):
        self.path, self.root, self.seed, self.rounds = path, root, seed, rounds
        self.name = path.name
        self.runs = load_module(root / "scripts/shared/run_cases.py", "run_cases")
        self.cases, self.problem = self.runs.load(path)
        self.runner = self.runs.Runner(path, self.cases, work)
        self.reader = load_module(path / "scripts" / "strict_read.py", "strict_read")
        self.modules, self.work, self.hook = {}, Path(os.path.realpath(work)), Path(os.path.realpath(work)) / "hook"
        self.hook.mkdir()
        (self.hook / "sitecustomize.py").write_text(WATCHER, encoding="utf-8")

    def refuses(self, case, spec, data):
        """The reader's message if the declared reader and shape refuse these bytes, else None. For a file
        whose shape cannot be found the answer is an error text beginning with '!'."""
        form, S = spec.get("form", "text"), self.reader
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return "not UTF-8 text"
        if form == "text":
            return None
        if "shape" not in spec:
            return "!no shape is declared for it"
        if case["script"] not in self.modules:
            for other, loaded in list(sys.modules.items()):     # what another skill's script imported from its folder
                if "/scripts/" in (getattr(loaded, "__file__", None) or "").replace(os.sep, "/") and loaded is not self.reader:
                    del sys.modules[other]
            sys.modules["strict_read"] = self.reader    # the skill's own copy, the one its shapes are made of
            try:
                self.modules[case["script"]] = load_module(self.path / "scripts" / case["script"], "script_" + self.name)
            except Exception as exc:
                self.modules[case["script"]] = "cannot be imported: %s: %s" % (type(exc).__name__, exc)
        module = self.modules[case["script"]]
        shape = getattr(module, spec["shape"], None) if not isinstance(module, str) else None
        if shape is None:
            return "!the script has no shape named %s (%s)" % (spec["shape"], module if isinstance(module, str) else "not found")
        try:
            if form == "json":
                S.json_text(text, shape, "@")
            elif form in ("jsonl", "jsonl#"):
                for n, part in enumerate(text.split("\n"), 1):
                    if part.strip() and not (form == "jsonl#" and part.lstrip().startswith("#")):
                        S.json_text(part, shape, "@: line %d" % n)
            else:
                path = self.work / ("csv-%s" % hashlib.sha256(data).hexdigest())
                path.write_bytes(data)
                S.csv_file(path, shape, "@")
        except Exception as exc:        # Damaged, and whatever a wrong declaration raises
            text = str(exc)
            return text[3:] if text.startswith("@: ") else text
        return None

    def baseline(self, name):
        """Run a case unchanged. Returns (problems, inputs): inputs are {declared path or 'stdin': bytes}."""
        case, runner = self.cases_by[name], self.runner
        bad = runner.wrong(name)
        if bad:
            return ["the case does not give its expected result: " + "; ".join(bad)], {}
        # again, watched: which data files does it open?
        box = self.work / ("watch-%d" % list(self.cases_by).index(name))
        box.mkdir()
        cwd, stdin = runner.stage(name, box)
        log = box / "opened.log"
        runner.call(name, box, cwd, stdin, {"PYTHONPATH": str(self.hook), "DAMAGE_OPENED": str(log)})
        first = {}
        for entry in log.read_text(encoding="utf-8", errors="surrogateescape").splitlines() if log.exists() else []:
            kind, _, path = entry.partition("\t")
            first.setdefault(path, kind)
        read = {os.path.relpath(p, cwd) for p, kind in first.items() if kind == "r" and p.startswith(str(box) + os.sep)
                and not p.endswith(".py") and os.path.isfile(p)}        # a .py file is a program, not data
        declared, problems, inputs = case.get("files", {}), [], {}
        for path in sorted(read):
            if not any(fnmatch.fnmatchcase(path, os.path.normpath(d)) for d in declared):
                problems.append("it reads %s, which the case does not declare under files" % path)
        for d, spec in declared.items():
            hits = sorted(p for p in read if fnmatch.fnmatchcase(p, os.path.normpath(d)))
            if not hits and case["exit"] != 2 and case.get("damage") is not False:
                problems.append("it declares %s, but the script does not read it" % d)
            for path in hits:
                inputs[path] = (spec, (cwd / path).read_bytes())
        if stdin is not None:
            inputs["stdin"] = (case["stdin"], stdin)
        return problems, inputs

    def damaged(self, name, target, spec, label, data, message):
        """Run a case with one input replaced. Returns a failure text or None."""
        case, runner = self.cases_by[name], self.runner
        box = Path(tempfile.mkdtemp(prefix="run-", dir=str(self.work)))
        try:
            cwd, stdin = runner.stage(name, box, damaged={target: data})
        except (ValueError, OSError) as exc:
            return "cannot be set up: %s" % exc
        result = runner.call(name, box, cwd, stdin)
        said = (result["stdout"] + b"\n" + result["stderr"]).decode("utf-8", "replace")
        wants = spec.get("refused", {"exit": 2})
        wants = wants if isinstance(wants, list) else [wants]
        if not isinstance(result["exit"], int):
            why = result["exit"]
        elif "Traceback (most recent call last)" in said or "internal error" in said:
            why = "the script crashed"
        elif result["exit"] < 0:
            why = "killed by signal %d" % -result["exit"]
        elif message is None:
            return None             # still a readable input: any verdict will do
        elif result["exit"] not in [w["exit"] for w in wants]:
            why = "exit %d where a refusal (exit %s) is declared" % (result["exit"], " or ".join(str(w["exit"]) for w in wants))
        elif not any(w["exit"] == result["exit"] and w.get("out", message) in said for w in wants):
            why = "exit %d, but the output lacks %s" % (result["exit"], " or ".join(
                repr(w.get("out", message)) for w in wants if w["exit"] == result["exit"]))
        else:
            return None
        return "%s: %s  [%s in %s; case %r]\n      it said: %s" % (
            case["script"], why, label, target, name, " | ".join(said.strip().splitlines()[-3:])[:300] or "(no output)")

    def jobs(self):
        """Everything to run for this skill: (problems, [job, ...]); a job is the arguments of damaged()."""
        self.cases_by = {c["name"]: c for c in self.cases}
        problems, jobs = [], []
        rnd = random.Random("%s/%s" % (self.seed, self.name))
        for name, case in self.cases_by.items():
            bad, inputs = self.baseline(name)
            problems += ["skills/%s, case %r: %s" % (self.name, name, b) for b in bad]
            if bad or case["exit"] == 2 or case.get("damage") is False:
                continue
            self.damaged_cases = getattr(self, "damaged_cases", set()) | {case["script"]}
            for target, (spec, raw) in sorted(inputs.items()):
                form = spec.get("form", "text")
                refuses = lambda body, spec=spec: self.refuses(case, spec, body if isinstance(body, bytes) else body.encode())
                wrong = refuses(raw)
                if wrong:
                    problems.append("skills/%s, case %r: %s %s" % (self.name, name, target, wrong.lstrip("!") if wrong.startswith("!")
                                    else "is refused by the shape the case declares for it: " + wrong))
                    continue
                text, made = raw.decode("utf-8"), []
                if form == "json":
                    made = by_value(text, refuses, self.shape_of(case, spec), rnd)
                elif form in ("jsonl", "jsonl#"):
                    lines, kinds = text.split("\n"), {}
                    for i, part in enumerate(lines):
                        if form == "jsonl#" and part.lstrip().startswith("#"):
                            continue
                        for label, body, message in by_value(part, lambda b: self.refuses(case, dict(spec, form="json"), b.encode()),
                                                             self.shape_of(case, spec), rnd) if part.strip() else []:
                            whole = "\n".join(lines[:i] + [body] + lines[i + 1:])
                            kinds.setdefault(re.sub(r"\d+", "#", message), ("line %d: %s" % (i + 1, label), whole, refuses(whole)))
                    made = list(kinds.values())
                elif form == "csv":
                    made = [(label, body, refuses(body)) for label, body in csv_damage(text)] + csv_cells(text, refuses)
                jobs += [(name, target, spec, label, body.encode(), message) for label, body, message in made]
                for _ in range(self.rounds):
                    label, data = by_bytes(raw, rnd)
                    jobs.append((name, target, spec, label, data, refuses(data)))
        return problems, jobs

    def shape_of(self, case, spec):
        module = self.modules.get(case["script"])
        return getattr(module, spec.get("shape", ""), None)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2]), help="repository root")
    ap.add_argument("--only", action="append", help="skill name; may be repeated")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--rounds", type=int, default=4, help="byte damage per input of each case")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    root = Path(args.root).resolve()
    listed, gaps = read_exceptions(root)
    used = {k: set() for k in KINDS}
    failures, runs, cases = [], 0, 0
    skills = [d for d in sorted(root.glob("skills/*")) if d.is_dir() and list(d.glob("scripts/*.py"))]
    for skill in skills:
        for name, folder in SHARED.items():
            master, copy = root / "scripts/shared" / name, skill / folder / name
            if name == "ask_helper.py" and not copy.exists():
                continue
            if not copy.is_file() or copy.read_bytes() != master.read_bytes():
                gaps.append("NOT THE SHARED FILE  skills/%s/%s/%s differs from scripts/shared/%s or is missing" % (skill.name, folder, name, name))
        for script in sorted(skill.glob("scripts/*.py")):
            rel = script.relative_to(root).as_posix()
            lines = [] if script.name in SHARED else decodes(script)
            if lines and rel in listed["decodes"]:
                used["decodes"].add(rel)
            elif lines:
                gaps.append("DECODES INPUT ITSELF  %s line %s: read it with strict_read, or list the script in %s"
                            % (rel, ", ".join(map(str, lines)), EXCEPTIONS))
    with tempfile.TemporaryDirectory(prefix="damage-") as tmp, ThreadPoolExecutor(args.workers) as pool:
        for skill in skills:
            if args.only and skill.name not in args.only:
                continue
            if any(g.startswith("NOT THE SHARED FILE  skills/%s/" % skill.name) for g in gaps):
                continue
            work = Path(tmp) / skill.name
            work.mkdir()
            one = Skill(skill, root, work, args.seed, args.rounds)
            if one.problem:
                gaps.append("NOT TESTED  skills/%s: %s" % (skill.name, one.problem))
                continue
            problems, jobs = one.jobs()
            gaps += ["NOT AS DECLARED  " + p for p in problems]
            cases += len(one.cases)
            with_case = {c["script"] for c in one.cases}
            for script in sorted(skill.glob("scripts/*.py")):
                rel = script.relative_to(root).as_posix()
                if script.name in SHARED:
                    continue
                if script.name not in with_case and rel in listed["no-case"]:
                    used["no-case"].add(rel)
                elif script.name not in with_case:
                    gaps.append("NOT TESTED  %s: no case in examples/cases.json runs it" % rel)
                elif script.name not in getattr(one, "damaged_cases", set()) and not any(
                        g.startswith("NOT AS DECLARED  skills/%s," % skill.name) for g in gaps):
                    gaps.append("NOT TESTED  %s: every case of it expects exit 2 or says \"damage\": false, so none is damaged" % rel)
            declared = {os.path.normpath(d) for c in one.cases for d in c.get("files", {})}
            for file in sorted(p for p in (skill / "examples").rglob("*") if p.is_file()):
                rel = file.relative_to(skill / "examples").as_posix()
                if file.suffix in (".py", ".sh", ".md", ".pyc") or rel == "cases.json":
                    continue
                if not any(fnmatch.fnmatchcase(rel, d) for d in declared):
                    gaps.append("NOT TESTED  skills/%s/examples/%s: no case declares this fixture under files" % (skill.name, rel))
            runs += len(jobs)
            for why in pool.map(lambda job, one=one: one.damaged(*job), jobs):
                if why:
                    failures.append("skills/%s/scripts/%s" % (skill.name, why))
    for kind in KINDS:
        for rel in sorted(set(listed[kind]) - used[kind]) if not args.only else []:
            gaps.append("STALE EXCEPTION  %s %s: the script no longer needs the line; delete it from %s" % (kind, rel, EXCEPTIONS))
    for kind in KINDS:
        for rel in sorted(used[kind]):
            print("EXCEPTION  %s %s -- %s" % (kind, rel, listed[kind][rel]))
    shown = {}
    for text in failures:
        shown.setdefault(re.sub(r"\[.*", "", text.splitlines()[0]), []).append(text)
    for head, texts in sorted(shown.items()):
        print("FAIL  %s  [%d times; first: %s" % (head.strip(), len(texts), texts[0].split("[", 1)[1]))
    for gap in gaps:
        print(gap)
    print("%d skills, %d cases, %d damaged runs, seed %d: %d distinct failures, %d gaps"
          % (len(skills) if not args.only else len(args.only), cases, runs, args.seed, len(shown), len(gaps)))
    return 1 if failures else 2 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
