#!/usr/bin/env python3
"""Feed damaged input to every skill script and fail on crashes and hangs.

Each skill's examples/selftest.sh is run once in a temporary copy while a python3
shim records how it calls the skill's scripts. Those calls are then repeated with
one input file damaged at a time. New skills are covered as soon as they have a
self-test; nothing has to be registered here.

A script may accept damaged input or refuse it with its own message and exit code.
These are failures: a Python traceback, a run longer than the time limit, death by
a signal, exit 0 without a warning on a JSON file that cannot be parsed. A traceback matters even in a checker: Python exits 1 on it, and 1 also
means "violation found".

  python3 scripts/ci/fuzz_skills.py                      # all skills, seed 1
  python3 scripts/ci/fuzz_skills.py --only status-gates --seed 7 --rounds 40

Standard library only, no network. Exit 0 = clean, 1 = failures, 2 = nothing was tested.
"""
import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHIM = """#!%s
import json, os, sys
with open(os.environ["FUZZ_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"cwd": os.getcwd(), "argv": sys.argv[1:]}) + "\\n")
os.execv(%r, [%r] + sys.argv[1:])
"""
ODD = [None, True, 0, -1, 10 ** 30, 1.5, "", "\u0000", "é漢字", "../../x", [], {}, [[]], [None], {"": None}, "x" * 5000]


UNREADABLE = ("not utf-8", "random bytes", "deep nesting")


def record(skill, work, log):
    """Run the self-test on a copy; return the calls it made to this skill's scripts."""
    copy = work / skill.name
    shutil.copytree(skill, copy)
    env = dict(os.environ, FUZZ_LOG=str(log), PATH="%s%s%s" % (work / "bin", os.pathsep, os.environ["PATH"]))
    code = subprocess.run(["sh", "examples/selftest.sh"], cwd=copy, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300).returncode
    calls, seen = [], set()
    for line in (log.read_text(encoding="utf-8").splitlines() if log.exists() else []):
        call = json.loads(line)
        cwd, argv = Path(call["cwd"]), call["argv"]
        if not argv or not argv[0].endswith(".py"):
            continue
        script = (cwd / argv[0]).resolve()
        if (copy / "scripts").resolve() not in script.parents or not script.exists():
            continue
        inputs = []
        for arg in argv[1:]:
            path = (cwd / arg).resolve() if len(arg) < 200 and "\n" not in arg else None
            if path is None or copy.resolve() not in path.parents:
                continue
            files = [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else []
            inputs += [f for f in files if f.suffix not in (".py", ".sh")]
        key = (script, tuple(argv))
        if inputs and key not in seen:
            seen.add(key)
            calls.append((cwd.resolve().relative_to(copy.resolve()), argv,
                          sorted({f.relative_to(copy.resolve()) for f in inputs})))
    return code, copy, calls


def swap_node(doc, rnd):
    """Replace, drop or rename one random node of a JSON document."""
    spots = []

    def walk(node):
        for key in (node if isinstance(node, dict) else range(len(node)) if isinstance(node, list) else ()):
            spots.append((node, key))
            walk(node[key])
    walk(doc)
    if not spots:
        return rnd.choice(ODD)
    node, key = rnd.choice(spots)
    if isinstance(node, dict) and rnd.random() < 0.25:
        del node[key]
    else:
        node[key] = rnd.choice(ODD)
    return doc


def damage(raw, rnd):
    """Return (label, bytes). Half the time keep the JSON valid, so checks past the parser are reached."""
    text = raw.decode("utf-8", "replace")
    if rnd.random() < 0.6:
        try:
            return "node swapped", json.dumps(swap_node(json.loads(text), rnd)).encode()
        except ValueError:
            lines = text.splitlines()
            good = [i for i, l in enumerate(lines) if l.strip()[:1] in ("{", "[")]
            if good:
                i = rnd.choice(good)
                try:
                    lines[i] = json.dumps(swap_node(json.loads(lines[i]), rnd))
                    return "node swapped in line %d" % (i + 1), "\n".join(lines).encode()
                except ValueError:
                    pass
    kind = rnd.choice(["empty", "cut", "not utf-8", "random bytes", "deep nesting", "bare value"])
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
    return kind, json.dumps(rnd.choice(ODD)).encode()


def one(job):
    copy, (cwd, argv, inputs), seed, limit = job
    rnd = random.Random(seed)
    with tempfile.TemporaryDirectory(prefix="fuzz-") as tmp:
        box = Path(tmp) / copy.name
        shutil.copytree(copy, box)
        target = rnd.choice(inputs)
        label, data = damage((copy / target).read_bytes(), rnd)
        (box / target).write_bytes(data)
        args = [a.replace(str(copy.resolve()), str(box)).replace(str(copy), str(box)) for a in argv]
        try:
            r = subprocess.run([sys.executable] + args, cwd=box / cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=limit)
        except subprocess.TimeoutExpired:
            why = "no answer in %d s" % limit
        else:
            out = r.stdout.decode("utf-8", "replace")
            if "Traceback (most recent call last)" in out:
                last = [l for l in out.strip().splitlines() if re.match(r"\w[\w.]*(Error|Exception|Interrupt|Exit)\b", l)]
                spot = re.findall(r'File "[^"]*?([^/"]+\.py)", line (\d+)', out)
                spot = [s for s in spot if s[0] == Path(argv[0]).name][-1:] or spot[-1:]
                why = "%s at %s" % (re.sub(r"\d+|0x\w+|: '.*", "N", (last or ["traceback"])[-1])[:110], ":".join(spot[0]) if spot else "?")
            elif r.returncode < 0:
                why = "killed by signal %d" % -r.returncode
            elif r.returncode == 0 and label in UNREADABLE and target.suffix in (".json", ".jsonl") \
                    and any(target.name in a or target.stem == a for a in argv[1:]) \
                    and not re.search(r"(?i)warn|malformed|corrupt|cannot|skip", out):
                why = "exit 0 without a word on an unreadable file (%s)" % label
            else:
                return None
        return copy.name, Path(argv[0]).name, why, "%s in %s (seed %s)" % (label, target, seed)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--rounds", type=int, default=12, help="damaged runs per recorded call (default 12)")
    ap.add_argument("--timeout", type=int, default=10)
    ap.add_argument("--only", action="append", help="skill name; may be repeated")
    a = ap.parse_args()
    skills = [p.parents[1] for p in sorted(ROOT.glob("skills/*/examples/selftest.sh"))]
    skills = [s for s in skills if not a.only or s.name in a.only]
    failures, runs, bad = {}, 0, False
    with tempfile.TemporaryDirectory(prefix="fuzz-src-") as tmp:
        work = Path(tmp).resolve()
        (work / "bin").mkdir()
        shim = work / "bin" / "python3"
        shim.write_text(SHIM % (sys.executable, sys.executable, sys.executable), encoding="utf-8")
        shim.chmod(0o755)
        jobs = []
        for skill in skills:
            code, copy, calls = record(skill, work, work / (skill.name + ".log"))
            if code != 0 or not calls:
                bad = True
                print("NOT TESTED  %s: %s" % (skill.name, "its self-test failed (exit %d)" % code if code else
                                               "no call with an input file was seen"))
                continue
            jobs += [(copy, c, "%s/%s/%d/%d" % (a.seed, skill.name, i, n), a.timeout)
                     for i, c in enumerate(calls) for n in range(a.rounds)]
        with ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as pool:
            for res in pool.map(one, jobs):
                runs += 1
                if res:
                    failures.setdefault(res[:3], []).append(res[3])
    for (skill, script, why), where in sorted(failures.items()):
        print("FAIL  %s/%s: %s  [%d times; first: %s]" % (skill, script, why, len(where), where[0]))
    print("%d skills, %d damaged runs, seed %d: %d distinct failures" % (len(skills), runs, a.seed, len(failures)))
    if failures:
        return 1
    return 2 if bad or not runs else 0


if __name__ == "__main__":
    sys.exit(main())
