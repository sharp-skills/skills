#!/usr/bin/env python3
"""Run the calls listed in examples/cases.json and check each result.

    python3 run_cases.py            every case
    python3 run_cases.py NAME ...   only these

A case is one call of a script of this skill:
  name     what the case shows; unique
  script   file under ../scripts
  args     its command-line arguments; paths are relative to examples/
  stdin    what it gets on standard input, described like a file below (default: nothing)
  env      environment variables to set
  files    every data file the call reads: {path: description}. A path may be a pattern (*) for
           fixtures in a folder, and may lead outside the skill ("../../shared.json").
  exit     the exit code it must end with
  out      texts that must appear in its output (standard output and error together)
  not_out  texts that must not appear
  written  {path: [texts]}: a file the call must have written, and texts that must be in it
  damage   false: the damaged-input check leaves this case alone (it shows a refusal already)
  seconds  time limit, 20 by default

A file is described by:
  text     its content, if it is not a fixture that lies in the skill
  made_by  {case, path}: its content is what another case wrote to `path` ("stdout": what it printed)
  edits    [[old, new], ...] applied to that content in order; each `old` must occur exactly once
  form     json, jsonl, jsonl# (JSON lines with # comment lines), csv or text: how the script reads it
  shape    name of the shape the script declares for it (a module-level name in the script)
  refused  {exit, out}: the result the script must give when this file is damaged (default: exit 2
           and the reader's message); a list of them where the script has more than one such result
  link_to  instead of content: the path is a link to this other path
  pipe     true, instead of content: the path is a pipe that nobody writes to

cases.json may also hold "shown": every script command that the skill's own texts show must run.
  in       the texts, as patterns from the skill's folder ("SKILL.md", "references/*.md")
  replace  [[old, new], ...] applied to each command found, in order: placeholders made real
  skip     a command that still holds one of these texts is not run; every other one is run as
           it stands, also one that still holds a <placeholder>: none is passed over in silence
A command is what stands between backticks from "scripts/<name>.py" on, with arguments after it
(the bare name of a script is not a command). Each runs in a fresh copy
of the skill, from the skill's folder, and must end with exit 0.

Each case runs in a fresh copy of the skill inside a temporary folder; nothing is written elsewhere.
Exit 0 = every case gave the expected result, 1 = not, 2 = cases.json itself is wrong.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True


def shapes(S):
    refusal = S.record({"exit": S.whole(0, 255)}, {"out": S.document})
    part = {"text": S.document, "made_by": S.record({"case": S.line, "path": S.line}),
            "edits": S.list_of(S.pair(S.document, S.document)), "form": S.choice("json", "jsonl", "jsonl#", "csv", "text"),
            "shape": S.line, "refused": S.one_of(refusal, S.list_of(refusal, 2)), "link_to": S.line, "pipe": S.choice(True)}
    file = S.record(optional=part)
    case = S.record({"name": S.line, "script": S.relative_glob, "exit": S.whole(0, 255)},
                    {"args": S.list_of(S.document), "stdin": file, "env": S.mapping(S.document),
                     "files": S.mapping(file, S.line), "out": S.list_of(S.document, 1),
                     "not_out": S.list_of(S.document, 1), "written": S.mapping(S.list_of(S.document)),
                     "damage": S.choice(False), "seconds": S.number(1, 600)})
    shown = S.record({"in": S.list_of(S.relative_glob, 1)}, {"replace": S.list_of(S.pair(S.document, S.document)),
                                                             "skip": S.list_of(S.line)})
    return S.record({"cases": S.list_of(case, 1)}, {"shown": shown})


def load(skill):
    """The cases of a skill folder, read strictly: (cases, problem)."""
    sys.path.insert(0, str(Path(skill) / "scripts"))
    try:
        import strict_read as S
    finally:
        sys.path.pop(0)
    load.shown = None
    try:
        whole = S.json_file(Path(skill) / "examples" / "cases.json", shapes(S), "cases.json")
    except S.Damaged as exc:
        return [], str(exc)
    cases, load.shown = whole["cases"], whole.get("shown")
    names = [c["name"] for c in cases]
    twice = sorted({n for n in names if names.count(n) > 1})
    return cases, ("cases.json: the name %r is used twice" % twice[0] if twice else None)


class Runner:
    def __init__(self, skill, cases, root):
        self.skill, self.root, self.done = Path(skill), Path(os.path.realpath(root)), {}
        self.cases = {c["name"]: c for c in cases}

    def box(self, name):
        return self.root / ("case-%d" % list(self.cases).index(name))

    def content(self, spec, chain):
        """The bytes a described file starts with, or None if it is a fixture lying in the skill."""
        if "made_by" in spec:
            maker = spec["made_by"]
            if maker["case"] not in self.cases or maker["case"] in chain:
                raise ValueError("made_by names the case %r, which does not exist or needs this one" % maker["case"])
            result = self.run(maker["case"], chain)
            if maker["path"] == "stdout":
                data = result["stdout"]
            else:
                data = (self.box(maker["case"]) / "skill" / "examples" / maker["path"]).read_bytes()
        elif "text" in spec:
            data = spec["text"].encode("utf-8")
        else:
            if "edits" in spec:
                raise ValueError("edits need text or made_by")
            return None
        text = data.decode("utf-8")
        for old, new in spec.get("edits", []):
            if text.count(old) != 1:
                raise ValueError("the edit %r matches %d times, not once" % (old[:60], text.count(old)))
            text = text.replace(old, new)
        return text.encode("utf-8")

    def stage(self, name, box, chain=(), damaged=None):
        """Lay out the copy of the skill for a case in `box`. `damaged` is {path or "stdin": bytes} to
        put in place of the declared content. Returns (working folder, standard input bytes or None)."""
        case = self.cases[name]
        shutil.copytree(self.skill, box / "skill", ignore=shutil.ignore_patterns("__pycache__"))
        (box / "tmp").mkdir()
        cwd = box / "skill" / "examples"
        damaged = damaged or {}
        laid = [(path, self.content(spec, chain + (name,))) for path, spec in case.get("files", {}).items()]
        # damaged content goes last and by its real path: a file may be declared by a pattern
        for path, data in laid + [(p, d) for p, d in damaged.items() if p != "stdin"]:
            if data is None:
                continue
            target = Path(os.path.normpath(cwd / path))
            if self.root not in target.parents:
                raise ValueError("the file %r would lie outside the temporary folder" % path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        for path, spec in case.get("files", {}).items():
            if "link_to" in spec or "pipe" in spec:
                target, other = (Path(os.path.normpath(cwd / p)) for p in (path, spec.get("link_to", path)))
                if self.root not in target.parents or self.root not in other.parents:
                    raise ValueError("the file %r would lie outside the temporary folder" % path)
                os.symlink(str(other), str(target)) if "link_to" in spec else os.mkfifo(str(target))
        stdin = None
        if "stdin" in case:
            stdin = damaged["stdin"] if "stdin" in damaged else self.content(case["stdin"], chain + (name,))
            if stdin is None:
                raise ValueError("stdin needs text or made_by")
        return cwd, stdin

    def call(self, name, box, cwd, stdin, extra_env=None):
        case = self.cases[name]
        env = {"PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ.get("PATH", ""),
               "HOME": str(box / "tmp"), "TMPDIR": str(box / "tmp"), "PYTHONDONTWRITEBYTECODE": "1",
               "PYTHONIOENCODING": "utf-8", "LC_ALL": "C"}
        env.update(case.get("env", {}))
        env.update(extra_env or {})
        script = cwd.parent / "scripts" / case["script"]
        try:
            done = subprocess.run([sys.executable, str(script)] + case.get("args", []), cwd=str(cwd), env=env,
                                  input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=case.get("seconds", 20))
            return {"exit": done.returncode, "stdout": done.stdout, "stderr": done.stderr}
        except subprocess.TimeoutExpired as exc:
            return {"exit": "no answer in time", "stdout": exc.stdout or b"", "stderr": exc.stderr or b""}

    def run(self, name, chain=()):
        if name not in self.done:
            box = self.box(name)
            box.mkdir()
            cwd, stdin = self.stage(name, box, chain)
            self.done[name] = dict(self.call(name, box, cwd, stdin), cwd=cwd)
        return self.done[name]

    def wrong(self, name):
        """What differs from the expected result of a case; empty if nothing does."""
        case = self.cases[name]
        try:
            result = self.run(name)
        except (ValueError, OSError) as exc:
            return ["cannot be set up: %s" % exc]
        said = (result["stdout"] + b"\n" + result["stderr"]).decode("utf-8", "replace")
        bad = [] if result["exit"] == case["exit"] else ["exit %s, expected %d" % (result["exit"], case["exit"])]
        bad += ["the output lacks %r" % t for t in case.get("out", []) if t not in said]
        bad += ["the output has %r" % t for t in case.get("not_out", []) if t in said]
        for path, texts in case.get("written", {}).items():
            try:
                body = (result["cwd"] / path).read_text(encoding="utf-8")
            except (OSError, ValueError) as exc:
                bad.append("%s was not written as text: %s" % (path, exc))
                continue
            bad += ["%s lacks %r" % (path, t) for t in texts if t not in body]
        return bad + (["it said: " + " | ".join(said.strip().splitlines()[-4:])[:600]] if bad else [])


def shown_commands(skill, shown):
    """[(file, command as shown, arguments or None if it is not to be run)] for every script command in the texts."""
    import glob
    import re
    import shlex
    found = []
    for pattern in shown["in"]:
        for path in sorted(glob.glob(str(Path(skill) / pattern))):
            for cmd in re.findall(r"`(?:[^`\n]*?[ /])?(scripts/[\w.-]+\.py [^`\n]+)`", Path(path).read_text(encoding="utf-8")):
                line = cmd
                for old, new in shown.get("replace", []):
                    line = line.replace(old, new)
                argv = None
                if not any(t in line for t in shown.get("skip", [])):
                    try:
                        argv = shlex.split(line)
                    except ValueError:
                        argv = [line]           # it cannot be split: it will fail, and be listed
                found.append((os.path.relpath(path, str(skill)), cmd, argv))
    return found


def run_shown(skill, shown, root):
    """Run every command the texts show. Returns (lines to print, how many failed)."""
    lines, failed, ran = [], 0, 0
    for n, (where, cmd, argv) in enumerate(shown_commands(skill, shown)):
        if argv is None:
            continue
        ran += 1
        box = Path(root) / ("shown-%d" % n)
        shutil.copytree(skill, box / "skill", ignore=shutil.ignore_patterns("__pycache__"))
        (box / "tmp").mkdir()
        env = {"PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ.get("PATH", ""), "HOME": str(box / "tmp"),
               "TMPDIR": str(box / "tmp"), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8", "LC_ALL": "C"}
        try:
            done = subprocess.run([sys.executable] + argv, cwd=str(box / "skill"), env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            code, said = done.returncode, done.stdout.decode("utf-8", "replace")
        except (subprocess.TimeoutExpired, OSError) as exc:
            code, said = "no answer in time", str(exc)
        bad = code != 0
        failed += bad
        lines.append("%s  shown in %s: %s -> exit 0" % ("FAIL" if bad else "PASS", where, cmd[:90]))
        if bad:
            lines.append("      exit %s; it said: %s" % (code, " | ".join(said.strip().splitlines()[-3:])[:400]))
    if not ran:
        failed += 1
        lines.append("FAIL  the texts named under \"shown\" show no script command that can be run")
    return lines, failed


def main():
    skill = HERE.parent
    cases, problem = load(skill)
    if problem:
        print("ERROR: %s" % problem, file=sys.stderr)
        return 2
    only = sys.argv[1:]
    unknown = [n for n in only if n not in [c["name"] for c in cases]]
    if unknown:
        print("ERROR: no case is named %r" % unknown[0], file=sys.stderr)
        return 2
    failed = 0
    with tempfile.TemporaryDirectory(prefix="cases-") as root:
        runner = Runner(skill, cases, root)
        for case in cases:
            if only and case["name"] not in only:
                continue
            bad = runner.wrong(case["name"])
            failed += bool(bad)
            print("%s  %s -> exit %d" % ("FAIL" if bad else "PASS", case["name"], case["exit"]))
            for line in bad:
                print("      " + line)
        if load.shown and not only:
            lines, bad = run_shown(skill, load.shown, root)
            failed += bad
            print("\n".join(lines))
    print("SELFTEST FAILED (%d)" % failed if failed else "SELFTEST OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
