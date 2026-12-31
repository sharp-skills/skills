#!/usr/bin/env python3
"""Feed damaged input to every skill script and fail on crashes, hangs and silent passes.

Each skill's examples/selftest.sh is run once in a temporary copy. A recorder loaded into every
Python process the self-test starts notes each call of a script under the skill's scripts/ folder:
arguments, working directory, environment, standard input, the skill's files at that moment and
every file named on the command line or in a variable the self-test set, including temporary ones
outside the skill. Each call is then replayed in its own sandbox. First unchanged: the exit code must
match the recorded one (otherwise the replay is not a faithful copy), and the files the script opens
for reading are noted. Those files and standard input are its inputs; they are then damaged one at a
time.

What cannot be repeated faithfully is reported as a gap (exit 2), never passed over:
  - a call that Python was told to isolate (-I, -E, -S): the recorder is not loaded;
  - Python started in a self-test other than as `python3` or `python` found on PATH (a path to an
    interpreter, another name, a changed PATH, `command -p`, `env -i`), or a script whose first line
    is not `#!/usr/bin/env python3`: such a call goes round the recorder. This is found by reading the
    skill's shell files and first lines, not by watching the call;
  - a file outside the skill that a script read while the self-test ran, and that no argument or
    variable names by a path: the replay has no copy of it;
  - standard input that a script repositions: whether it was also read cannot be told, because the
    test for that is a pipe, and a pipe cannot be repositioned.
Limitation, stated and not worked around: the second point is found by reading files, not by watching
processes. An interpreter whose path is worked out while the self-test runs (from sys.executable,
say), one started under a name without "python" in it, or one started by a program that is not a
shell file of the skill, is not noticed. If such a call reads a fixture that no other call reads, the
fixture rule above still turns the run red; if it reads only temporary files, nothing does.
CONTRIBUTING.md tells self-tests to start scripts as `python3 <script>` and nothing else.

Green means covered. Every file under skills/*/scripts/ must have at least one replayed call with
an input to damage, and every fixture under examples/ (any file but .py, .sh and .md) must be read
by at least one replayed call, or be listed with a reason in scripts/ci/fuzz-exceptions.txt. A skill
with scripts and no self-test, a script the self-test never runs, a fixture no replayed call reads,
a replay that does not match: all red.

Failures of a damaged run:
  - a Python traceback (Python exits 1 on it, and 1 also means "violation found");
  - no answer within the time limit, or death by a signal;
  - exit 0 when the damaged input can no longer be parsed (JSON, or JSON lines). This is judged
    by parsing the damaged bytes here, never by words in the script's output. The two listed
    exceptions: `fail-open` scripts, which must exit 0 on such input, and `accepts-unreadable`.

  python3 scripts/ci/fuzz_skills.py                      # all skills, seed 1
  python3 scripts/ci/fuzz_skills.py --only status-gates --seed 7 --rounds 40

Standard library only, no network, nothing written outside temporary folders.
Exit 0 = clean and fully covered, 1 = failures, 2 = something was not tested.
"""
import argparse
import fnmatch
import hashlib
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

EXCEPTIONS = "scripts/ci/fuzz-exceptions.txt"
KINDS = ("not-fuzzed", "fail-open", "accepts-unreadable")
ENV_SKIP = {"FUZZ_REC", "FUZZ_SKILL", "FUZZ_BASE", "PYTHONPATH", "PWD", "OLDPWD", "SHLVL", "_"}
ODD = [None, True, 0, -1, 10 ** 30, 1.5, "", "\u0000", "é漢字", "\ud800", "../../x", [], {}, [[]], [None],
       {"": None}, "x" * 5000,
       float("inf"), "(", "x{999999999999}"]      # int() overflows; not a pattern; a pattern that overflows

# Stands in for `python3` and `python` while a self-test runs. With -I, -E or -S Python does not load the
# recorder, so such a call of a skill script is written down here and becomes a gap.
SHIM = r"""#!/bin/sh
skip=
for a in "$@"; do
  if [ -n "$skip" ]; then skip=; continue; fi
  case $a in
    -X|-W) skip=1 ;;
    --*|-X*|-W*) ;;
    -*[cm]*) break ;;
    -*[IES]*) isolated=1 ;;
    -*) ;;
    *) if [ -n "$isolated" ]; then
         case $(cd "$(dirname "$a")" 2>/dev/null && pwd -P)/ in
           "$FUZZ_SKILL"/scripts/*) printf '%s\n' "$*" >>"$FUZZ_REC/isolated" ;;
         esac
       fi
       break ;;
  esac
done
exec "@PYTHON@" "$@"
"""

# Loaded as sitecustomize by every Python process of a self-test or a replay. In a self-test a call of
# a skill script is saved, then run as a child so that its exit code can be saved too. In a replay
# with FUZZ_OPENED set, every file opened for reading is written to that log.
RECORDER = r'''
import os, sys


def _fuzz_opened():
    log = os.environ.get("FUZZ_OPENED")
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


def _fuzz_record():
    out, skill = os.environ.get("FUZZ_REC"), os.environ.get("FUZZ_SKILL")
    argv = list(getattr(sys, "argv", None) or [""])
    if not out or not skill or not argv[0].endswith(".py"):
        return
    if not os.path.realpath(argv[0]).startswith(os.path.join(skill, "scripts") + os.sep):
        return
    import json, shutil, subprocess, time

    def inside(path):
        return path == skill or path.startswith(skill + os.sep)

    def small(path):
        count = 0
        for _, _, names in os.walk(path):
            count += len(names)
            if count > 200:
                return False
        return True

    box = os.path.join(out, "%020d-%d" % (time.time_ns(), os.getpid()))
    os.makedirs(os.path.join(box, "ext"))
    data = b""
    try:
        while True:
            chunk = os.read(0, 1 << 16)
            if not chunk:
                break
            data += chunk
    except OSError:
        pass
    with open(os.path.join(box, "stdin"), "wb") as fh:
        fh.write(data)
    shutil.copytree(skill, os.path.join(box, "skill"), symlinks=True)
    refs, copied = [], []
    for i, tok in enumerate(argv):
        if i == 0:
            continue
        forms = [("", tok)]
        if tok.startswith("-") and "=" in tok:
            forms.append((tok[:tok.index("=") + 1], tok[tok.index("=") + 1:]))
        for prefix, val in forms:
            if not val or len(val) > 1000 or "\n" in val or "\0" in val:
                continue
            path = os.path.realpath(val)
            name = os.path.basename(path) or "x"
            if inside(path):
                refs.append({"i": i, "prefix": prefix, "in": os.path.relpath(path, skill), "abs": os.path.isabs(val)})
            elif os.path.isfile(path) or (os.path.isdir(path) and small(path)):
                dest = os.path.join(box, "ext", str(i))
                os.makedirs(dest)
                if os.path.isdir(path):
                    shutil.copytree(path, os.path.join(dest, name), symlinks=True)
                else:
                    shutil.copy2(path, os.path.join(dest, name))
                refs.append({"i": i, "prefix": prefix, "ext": "%d/%s" % (i, name)})
                copied.append(path)
            elif os.path.isabs(val) and not os.path.exists(path) and os.path.isdir(os.path.dirname(path)):
                refs.append({"i": i, "prefix": prefix, "new": name})
            else:
                continue
            break
    env = {k: v for k, v in os.environ.items() if k != "FUZZ_REC"}
    with open(os.environ["FUZZ_BASE"], encoding="utf-8") as fh:
        base = json.load(fh)
    envs = {}
    for n, (k, v) in enumerate(sorted(env.items())):
        # a value with a path separator in it is taken for a path, absolute or relative to this folder
        if base.get(k) == v or k in ("PWD", "OLDPWD", "_") or os.sep not in v or "\0" in v or len(v) > 1000:
            continue
        path = os.path.realpath(v)
        if os.path.isfile(path) and not inside(path):
            os.makedirs(os.path.join(box, "ext", "env%d" % n))
            shutil.copy2(path, os.path.join(box, "ext", "env%d" % n, os.path.basename(path)))
            envs[k] = "env%d/%s" % (n, os.path.basename(path))
            copied.append(path)
    log = os.path.join(box, "opened.log")
    with open(os.path.join(box, "stdin"), "rb") as fh:
        rc = subprocess.run([sys.executable] + sys.orig_argv[1:], stdin=fh, env=dict(env, FUZZ_OPENED=log)).returncode
    # Files outside the skill that the call read and that the replay will not have: no copy was made of
    # them, because no argument or variable named them. Python's own files do not count, nor does a file
    # the call wrote before reading it.
    import sysconfig
    own = {os.path.realpath(p) for p in [sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix,
                                         os.path.dirname(os.path.abspath(__file__))] + list(sysconfig.get_paths().values())}
    first, stray = {}, []
    if os.path.exists(log):
        with open(log, encoding="utf-8", errors="surrogateescape") as fh:
            for line in fh:
                kind, _, path = line.rstrip("\n").partition("\t")
                first.setdefault(path, kind)
    for path, kind in sorted(first.items()):
        if kind == "r" and os.path.isfile(path) and not inside(path) \
                and not any(path == p or path.startswith(p + os.sep) for p in own | set(copied)):
            stray.append(path)
    meta = {"cwd": os.path.realpath(os.getcwd()), "pre": sys.orig_argv[1:len(sys.orig_argv) - len(argv)],
            "argv": argv, "refs": refs, "rc": rc, "env": env, "envs": envs, "stray": stray}
    with open(os.path.join(box, "meta.tmp"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh)
    os.replace(os.path.join(box, "meta.tmp"), os.path.join(box, "meta.json"))
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc if rc >= 0 else 128 - rc)


_fuzz_opened()
_fuzz_record()
'''


def read_exceptions(root):
    """Lines of `kind path [argument] [input=pattern] -- reason`. Returns (entries, problems)."""
    entries, problems = [], []
    path = root / EXCEPTIONS
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines() if path.exists() else [], 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        head, _, reason = line.partition(" -- ")
        words = head.split()
        only = [w[6:] for w in words[2:] if w.startswith("input=")]
        words = [w for w in words if w not in ["input=" + o for o in only]]
        if len(words) not in (2, 3) or len(only) > 1 or words[0] not in KINDS or not reason.strip() \
                or (words[0] == "not-fuzzed" and (only or len(words) == 3)):
            problems.append("%s:%d: expected `kind path [argument] [input=pattern] -- reason`, kind one of %s" % (
                EXCEPTIONS, n, ", ".join(KINDS)))
        elif not (root / words[1]).is_file():
            problems.append("%s:%d: %s does not exist; delete the line" % (EXCEPTIONS, n, words[1]))
        else:
            entries.append({"kind": words[0], "path": words[1], "arg": words[2] if len(words) == 3 else None,
                            "input": only[0] if only else None, "reason": reason.strip(), "text": head.strip()})
    return entries, problems


def files_under(path):
    if path.is_file():
        return [path]
    return sorted(p for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts) if path.is_dir() else []


def record(skill, work, shell):
    """Run the self-test on a copy of the skill; return (exit code, calls, what could not be recorded)."""
    copy = Path(os.path.realpath(work / "copies" / skill.name))
    shutil.copytree(skill, copy, symlinks=True)
    rec = work / "calls" / skill.name
    rec.mkdir(parents=True)
    env = dict(os.environ, FUZZ_REC=str(rec), FUZZ_SKILL=str(copy),
               PYTHONPATH=os.pathsep.join(filter(None, [str(work / "hook"), os.environ.get("PYTHONPATH")])),
               PATH=str(work / "bin") + os.pathsep + os.environ.get("PATH", os.defpath),
               FUZZ_BASE=str(work / "base" / (skill.name + ".json")))
    Path(env["FUZZ_BASE"]).write_text(json.dumps(env), encoding="utf-8")
    try:
        code = subprocess.run([shell, "examples/selftest.sh"], cwd=copy, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300).returncode
    except subprocess.TimeoutExpired:
        code = 124
    calls, seen, unseen = [], set(), set()
    for box in sorted(p for p in rec.iterdir() if p.is_dir()):
        if not (box / "meta.json").exists():
            continue
        meta = json.loads((box / "meta.json").read_text(encoding="utf-8"))
        script = Path(os.path.realpath(os.path.join(meta["cwd"], meta["argv"][0])))
        for path in meta["stray"]:
            unseen.add("%s read %s, a file outside the skill that no argument or variable names by a path: name it "
                       "that way, or keep it inside the skill" % (script.relative_to(copy).as_posix(), Path(path).name))
        cwd = os.path.relpath(meta["cwd"], copy)
        stdin = (box / "stdin").read_bytes()
        delta = {k: v.replace(str(copy), "{SKILL}") for k, v in meta["env"].items()
                 if k not in ENV_SKIP and env.get(k) != v}
        unset = sorted(k for k in os.environ if k not in meta["env"] and k not in ENV_SKIP)
        digest = hashlib.sha256(repr((str(script), meta["pre"], meta["argv"], cwd, delta, unset, stdin, [
            (str(f.relative_to(box)), f.read_bytes()) for f in files_under(box / "skill") + files_under(box / "ext")
        ])).encode()).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        calls.append({"skill": skill.name, "copy": str(copy), "box": box, "script": script.relative_to(copy).as_posix(),
                      "cwd": cwd, "pre": meta["pre"], "argv": meta["argv"], "refs": meta["refs"], "rc": meta["rc"],
                      "env": delta, "envs": meta["envs"], "unset": unset, "inputs": [], "stdin": stdin})
    isolated = rec / "isolated"
    unseen |= {"a call with -I, -E or -S cannot be repeated; run the script without it: " + line[:120]
               for line in (isolated.read_text(encoding="utf-8").splitlines() if isolated.exists() else [])}
    return code, calls, sorted(unseen | round_the_recorder(skill))


# How a self-test may start Python: these words, found on PATH, where the recorder stands in for them.
PYTHON_NAMES = ("python3", "python")
SHEBANGS = ("#!/usr/bin/env python3", "#!/usr/bin/env python")


def round_the_recorder(skill):
    """Ways of starting Python that go round the recorder, found by reading the skill's shell files and the
    first line of each script. A plain list of what is allowed, not a shell parser: it can be wrong about a
    word in a comment, and then says so loudly; what it cannot find is named in the docstring above."""
    found = set()
    for path in sorted(p for p in files_under(skill) if p.suffix == ".sh"):
        rel = path.relative_to(skill).as_posix()
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for word in re.findall(r"[A-Za-z0-9_./-]*python[A-Za-z0-9_./-]*", line):
                if word.lstrip("-") not in PYTHON_NAMES:        # ${PYTHON:-python3} reads as -python3
                    found.add("%s line %d starts Python as `%s`, which goes round the recorder; start it as python3"
                              % (rel, n, word[:60]))
            for what, pattern in (("sets PATH", r"(^|[\s;&|(])PATH="), ("uses `command -p`", r"\bcommand\s+-p\b"),
                                  ("uses `env -i`", r"\benv\s+(-\S+\s+)*-i\b")):
                if re.search(pattern, line):
                    found.add("%s line %d %s, so `python3` may no longer be the recorder; leave PATH as it is" % (rel, n, what))
    for path in files_under(skill / "scripts"):
        with open(path, "rb") as fh:
            head = fh.readline(200).decode("utf-8", "replace").rstrip()
        if head.startswith("#!") and head not in SHEBANGS:
            found.add("scripts/%s begins with `%s`: run by itself it goes round the recorder; use `%s`"
                      % (path.relative_to(skill / "scripts").as_posix(), head[:60], SHEBANGS[0]))
    return found


def replay(call, limit, hook, damaged=None, pipe=False):
    """Repeat one recorded call in a fresh sandbox. damaged = ((base, rel), bytes).
    Returns (exit code or None, output, inputs it opened: only looked for when nothing is damaged).
    With pipe=True standard input is a pipe, which can be read but not repositioned, and the third value is
    whether anything was read from it."""
    with tempfile.TemporaryDirectory(prefix="fuzz-") as tmp:
        tmp = Path(os.path.realpath(tmp))
        skill = tmp / call["skill"]
        shutil.copytree(call["box"] / "skill", skill, symlinks=True)
        shutil.copytree(call["box"] / "ext", tmp / "ext", symlinks=True)
        stdin = call["stdin"]
        if damaged and damaged[0][0] == "stdin":
            stdin = damaged[1]
        elif damaged:
            ((skill if damaged[0][0] == "skill" else tmp / "ext") / damaged[0][1]).write_bytes(damaged[1])
        args = list(call["argv"])
        if os.path.isabs(args[0]):
            args[0] = str(skill / call["script"])
        for ref in call["refs"]:
            if "in" in ref and ref["abs"]:
                args[ref["i"]] = ref["prefix"] + str(skill / ref["in"])
            elif "ext" in ref:
                args[ref["i"]] = ref["prefix"] + str(tmp / "ext" / ref["ext"])
            elif "new" in ref:
                (tmp / "new" / str(ref["i"])).mkdir(parents=True)
                args[ref["i"]] = ref["prefix"] + str(tmp / "new" / str(ref["i"]) / ref["new"])
        cwd = skill / call["cwd"]
        if call["cwd"].split("/")[0] == "..":       # the self-test ran the script from a folder outside the skill
            cwd = tmp / "elsewhere"
            cwd.mkdir()
        env = {k: v for k, v in os.environ.items() if k not in ("FUZZ_REC", "FUZZ_SKILL")}
        env.update({k: v.replace("{SKILL}", str(skill)) for k, v in call["env"].items()})
        env.update({k: str(tmp / "ext" / rel) for k, rel in call["envs"].items()})
        for k in call["unset"]:
            env.pop(k, None)
        if pipe:
            return None, "", reads_pipe([sys.executable] + call["pre"] + args, cwd, env, stdin, limit)
        if not damaged:
            env.update(FUZZ_OPENED=str(tmp / "opened.log"),
                       PYTHONPATH=os.pathsep.join(filter(None, [hook, env.get("PYTHONPATH")])))
        try:
            with open(tmp / "stdin", "w+b") as fh:
                fh.write(stdin)
                fh.seek(0)
                r = subprocess.run([sys.executable] + call["pre"] + args, cwd=cwd, stdin=fh, env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit)
                read_stdin = os.lseek(fh.fileno(), 0, os.SEEK_CUR) > 0      # the position is shared with the script
        except subprocess.TimeoutExpired:
            return None, "", []
        inputs = set()
        if not damaged and (tmp / "opened.log").exists():
            for line in (tmp / "opened.log").read_text(encoding="utf-8", errors="surrogateescape").splitlines():
                if not line.startswith("r\t"):
                    continue
                path = Path(line[2:])
                for base, top in (("skill", skill), ("ext", tmp / "ext")):
                    if top in path.parents and path.is_file() and path.suffix not in (".py", ".sh", ".pyc") \
                            and skill / "scripts" not in path.parents:
                        inputs.add((base, path.relative_to(top).as_posix()))
        if read_stdin:
            inputs.add(("stdin", ""))
        return r.returncode, r.stdout.decode("utf-8", "replace"), sorted(inputs)


def reads_pipe(command, cwd, env, data, limit):
    """Run a command with data in a pipe as its standard input; True if it took any of it."""
    out, into = os.pipe()
    data = data[:4096]                       # fits in any pipe, so the write cannot block
    try:
        os.write(into, data)
        os.close(into)
        try:
            subprocess.run(command, cwd=cwd, env=env, stdin=out, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=limit)
        except subprocess.TimeoutExpired:
            pass
        os.set_blocking(out, False)
        left = 0
        try:
            while chunk := os.read(out, 65536):
                left += len(chunk)
        except BlockingIOError:              # a child that is still alive holds nothing we need
            pass
        return left < len(data)
    finally:
        os.close(out)


def parses(data, form):
    try:
        text = data.decode("utf-8")
        if form == "json":
            json.loads(text)
        else:
            for line in text.splitlines():
                if line.strip() and not (form == "jsonl#" and line.lstrip().startswith("#")):
                    json.loads(line)
    except (ValueError, RecursionError):
        return False
    return True


def form_of(raw, name):
    """What the input was before the damage: 'json', 'jsonl' (one document per line), 'jsonl#' (a .jsonl file
    with # comment lines) or None. None means free text or a fixture that was unreadable to begin with: there is
    then no telling whether exit 0 is right, so no verdict is given on it."""
    lines = name.endswith((".jsonl", ".ndjson"))
    if not raw.strip():
        return "jsonl" if lines else None
    return next((form for form in (("jsonl", "jsonl#") if lines else ("json", "jsonl")) if parses(raw, form)), None)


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


def huge_number(text):
    """Valid JSON by the standard, but Python refuses to read an integer this long."""
    digits = "9" * 5000
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        return digits
    body = json.dumps(doc)
    if isinstance(doc, dict):
        return body[:-1] + (", " if doc else "") + '"n": ' + digits + "}"
    if isinstance(doc, list):
        return body[:-1] + (", " if doc else "") + digits + "]"
    return digits


def damage(raw, rnd):
    """Return (label, bytes). Half the time keep the JSON valid, so checks past the parser are reached."""
    text = raw.decode("utf-8", "replace")
    lines = text.splitlines()
    good = [i for i, l in enumerate(lines) if l.strip()[:1] in ("{", "[")]
    if rnd.random() < 0.6:
        try:
            return "node swapped", json.dumps(swap_node(json.loads(text), rnd)).encode()
        except (ValueError, RecursionError):
            if good:
                i = rnd.choice(good)
                try:
                    lines[i] = json.dumps(swap_node(json.loads(lines[i]), rnd))
                    return "node swapped in line %d" % (i + 1), "\n".join(lines).encode()
                except (ValueError, RecursionError):
                    pass
    kind = rnd.choice(["empty", "cut", "not utf-8", "random bytes", "deep nesting", "bare value", "huge number"])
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
        if len(good) > 1 and not parses(raw, "json"):
            i = rnd.choice(good)
            lines[i] = huge_number(lines[i])
            return kind, "\n".join(lines).encode()
        return kind, huge_number(text).encode()
    return kind, json.dumps(rnd.choice(ODD)).encode()


def rule_for(call, target, rules):
    name = "stdin" if target[0] == "stdin" else target[1]
    for rule in rules:
        if rule["kind"] != "not-fuzzed" and rule["path"] == "skills/%s/%s" % (call["skill"], call["script"]) \
                and (rule["arg"] is None or rule["arg"] in call["argv"][1:]) \
                and (rule["input"] is None or fnmatch.fnmatch(name, rule["input"])):
            return rule["kind"]
    return None


def baseline(job):
    call, limit, hook = job
    code, _, call["inputs"] = replay(call, limit, hook)
    # The position of standard input moves when a script reads it and also when it only seeks in it. A pipe
    # tells the two apart for a script that reads from start to end. For one that seeks it cannot: the seek
    # fails on a pipe, and nothing after it is reached. Then standard input stays an input to damage, and
    # the call is reported, because "was not read" is not known.
    call["unsure"] = ("stdin", "") in call["inputs"] and not replay(call, limit, hook, pipe=True)[2]
    return call, code


def one(job):
    call, rules, seed, limit, turn = job
    rnd = random.Random(seed)
    target = call["inputs"][turn % len(call["inputs"])]      # in turn, so that none is left out
    raw = call["stdin"] if target[0] == "stdin" else (call["box"] / target[0] / target[1]).read_bytes()
    label, data = damage(raw, rnd)
    form = form_of(raw, target[1])
    unreadable = form is not None and not parses(data, form)
    code, out, _ = replay(call, limit, None, (target, data))
    rule = rule_for(call, target, rules)
    if code is None:
        why = "no answer in %d s" % limit
    elif "Traceback (most recent call last)" in out:
        last = [l for l in out.strip().splitlines() if re.match(r"\w[\w.]*(Error|Exception|Interrupt|Exit)\b", l)]
        spot = re.findall(r'File "[^"]*?([^/"]+\.py)", line (\d+)', out)
        spot = [s for s in spot if s[0] == Path(call["script"]).name][-1:] or spot[-1:]
        why = "%s at %s" % (re.sub(r"\d+|0x\w+|: '.*", "N", (last or ["traceback"])[-1])[:110], ":".join(spot[0]) if spot else "?")
    elif code < 0:
        why = "killed by signal %d" % -code
    elif unreadable and rule == "fail-open" and code != 0 and replay(call, limit, None, (target, b"{}"))[0] == 0:
        # An empty document is allowed by this very call, so it is the damage that made the script refuse.
        # (A call that refuses even that is stopped by something else, such as a missing config.)
        why = "exit %d on unreadable input, but the script is listed as fail-open (must exit 0)" % code
    elif unreadable and rule is None and code == 0:
        why = "exit 0 on input that cannot be parsed"
    else:
        return None
    where = "stdin" if target[0] == "stdin" else target[1] if target[0] == "skill" else "temporary file " + Path(target[1]).name
    said = " | ".join(out.strip().splitlines()[-3:])[:300] or "(no output)"
    return call["skill"], Path(call["script"]).name, why, "%s in %s (seed %s)\n      %s\n      it said: %s" % (
        label, where, seed, " ".join(call["argv"][1:])[:200], said)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--rounds", type=int, default=12, help="damaged runs per recorded call (default 12, and at least one per input)")
    ap.add_argument("--timeout", type=int, default=10)
    ap.add_argument("--only", action="append", help="skill name; may be repeated")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2]), help="repository to check (default: this one)")
    ap.add_argument("--sh", default="sh", help="shell that runs the self-tests (default: sh)")
    a = ap.parse_args()
    if sys.version_info < (3, 10):
        print("Python 3.10 or newer is needed to record the calls")
        return 2
    root = Path(a.root).resolve()
    rules, gaps = read_exceptions(root)
    skills = [d for d in sorted(root.glob("skills/*")) if d.is_dir() and (not a.only or d.name in a.only)]
    programs = {s.name: [f.relative_to(s).as_posix() for f in files_under(s / "scripts")] for s in skills}
    listed = {r["path"] for r in rules if r["kind"] == "not-fuzzed"}
    failures, runs, covered, unsure, total, fixtures = {}, 0, set(), set(), 0, set()
    with tempfile.TemporaryDirectory(prefix="fuzz-src-") as tmp:
        work = Path(os.path.realpath(tmp))
        (work / "hook").mkdir()
        (work / "hook" / "sitecustomize.py").write_text(RECORDER, encoding="utf-8")
        (work / "base").mkdir()
        (work / "bin").mkdir()
        for name in ("python3", "python"):
            (work / "bin" / name).write_text(SHIM.replace("@PYTHON@", sys.executable), encoding="utf-8")
            (work / "bin" / name).chmod(0o755)
        with ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as pool:
            tested = [s for s in skills if (s / "examples" / "selftest.sh").is_file()]
            recorded = dict(zip([s.name for s in tested], pool.map(lambda s: record(s, work, a.sh), tested)))
            calls = [c for code, cs, _ in recorded.values() if code == 0 for c in cs]
            good = []
            for call, code in pool.map(baseline, [(c, a.timeout, str(work / "hook")) for c in calls]):
                if code == call["rc"]:
                    fixtures |= {"skills/%s/%s" % (call["skill"], rel) for base, rel in call["inputs"] if base == "skill"}
                if code == call["rc"] and call["unsure"]:
                    good.append(call)       # still damaged, standard input included: nothing that may be read is left out
                    unsure.add("skills/%s/%s" % (call["skill"], call["script"]))
                    gaps.append("NOT COVERED  skills/%s/%s %s: it repositions its standard input, so whether it reads "
                                "it cannot be told (a pipe cannot be repositioned); read standard input from start to "
                                "end, or give the script a file" % (call["skill"], call["script"], " ".join(call["argv"][1:])[:80]))
                elif code == call["rc"] and call["inputs"]:
                    good.append(call)
                    covered.add("skills/%s/%s" % (call["skill"], call["script"]))
                elif code != call["rc"]:
                    gaps.append("REPLAY DIFFERS  skills/%s/%s %s: exit %s when recorded, %s when repeated" % (
                        call["skill"], call["script"], " ".join(call["argv"][1:])[:80], call["rc"],
                        "no answer" if code is None else code))
            jobs = [(c, rules, "%s/%s/%d/%d" % (a.seed, c["skill"], i, n), a.timeout, n)
                    for i, c in enumerate(good) for n in range(max(a.rounds, len(c["inputs"])))]
            for res in pool.map(one, jobs):
                runs += 1
                if res:
                    failures.setdefault(res[:3], []).append(res[3])
    for skill in skills:
        code, cs, unseen = recorded.get(skill.name, (None, [], []))
        gaps += ["NOT RECORDED  skills/%s: %s" % (skill.name, line) for line in unseen]
        for rel in programs[skill.name]:
            path = "skills/%s/%s" % (skill.name, rel)
            total += 1
            if path in listed:
                if path in covered:
                    gaps.append("STALE EXCEPTION  %s is tested now; delete its not-fuzzed line in %s" % (path, EXCEPTIONS))
                continue
            if path in covered or path in unsure:       # an unsure call has its own line above
                continue
            why = "the skill has no examples/selftest.sh" if code is None else \
                "its self-test failed (exit %d)" % code if code else \
                "only Python scripts can be tested" if not rel.endswith(".py") else \
                "the self-test never runs it" if not any(c["script"] == rel for c in cs) else \
                "it reads no file and no standard input when the self-test runs it" if not any(
                    c["script"] == rel and c["inputs"] for c in cs) else "its calls could not be repeated"
            gaps.append("NOT COVERED  %s: %s" % (path, why))
        if code and not programs[skill.name]:
            gaps.append("NOT COVERED  skills/%s: its self-test failed (exit %d)" % (skill.name, code))
        # A fixture that no repeated call reads was never damaged. Either nothing uses it, or the call that
        # does went round the recorder: this is the one trace such a call leaves.
        for file in files_under(skill / "examples") if code == 0 and programs[skill.name] else []:
            path = file.relative_to(root).as_posix()
            if file.suffix in (".py", ".sh", ".md"):
                continue
            if path in listed and path in fixtures:
                gaps.append("STALE EXCEPTION  %s is read by a repeated call now; delete its not-fuzzed line in %s" % (path, EXCEPTIONS))
            elif path not in listed and path not in fixtures:
                gaps.append("NOT COVERED  %s: no repeated call reads this fixture. If the self-test gives it to a script, "
                            "that call was not recorded (start scripts as python3, see CONTRIBUTING.md); if nothing "
                            "reads it, delete it or list it in %s" % (path, EXCEPTIONS))
    for rule in rules:
        print("EXCEPTION  %s -- %s" % (rule["text"], rule["reason"]))
    for (skill, script, why), where in sorted(failures.items()):
        print("FAIL  %s/%s: %s  [%d times; first: %s]" % (skill, script, why, len(where), where[0]))
    for gap in gaps:
        print(gap)
    print("%d skills, %d of %d scripts covered, %d exceptions, %d calls, %d damaged runs, seed %d: "
          "%d distinct failures, %d coverage gaps" % (len(skills), len(covered), total, len(rules), len(good), runs,
                                                    a.seed, len(failures), len(gaps)))
    if failures:
        return 1
    return 2 if gaps or not runs else 0


if __name__ == "__main__":
    sys.exit(main())
