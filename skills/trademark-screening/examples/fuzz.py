#!/usr/bin/env python3
"""Damaged and random inputs for every script of this skill (variants.py with places.py, fees.py). Standard library only, no network.

Called by selftest.sh on every change. Each case runs one script in its own sandbox folder,
with a time limit and, where the system allows it, a memory limit.

A case PASSES when the script either did its job (exit 0) or refused with a message and one of
its own exit codes (1, 2 or 3). A case FAILS on: a Python traceback, a hang, an exit code that
is not the script's own, a refusal that says nothing, a changed or deleted input, a file written
outside the result folder, or a temp file left behind.

  fuzz.py                      # fixed seed, about 20 seconds
  fuzz.py --seed 7 --count 400 # another seed, more cases
  fuzz.py --only 113           # replay one case and show its command and output
  FUZZ_SEED=7 fuzz.py          # the seed can also come from outside

The seed is printed; a failure prints the case number to replay.
"""
import argparse
import hashlib
import os
import random
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SEED = 20261228
TIME_LIMIT = 20             # seconds per case
MEMORY_LIMIT = 1536 << 20   # bytes of address space per case, where the system can enforce it
OWN_CODES = (0, 1, 2)

NASTY_TEXT = ["", " ", "!!!", "a", "A" * 81, "A" * 5000, "Caf\u00e9 Luna", "\u0421\u043e\u043a\u043e\u043b", "\u6771\u4eac \u8336",
              "\u0645\u0631\u062d\u0628\u0627", "na\u0308ive", "\U0001f600 smile", "a|b", 'a"b', "a\nb", "a\x00b", "a\tb", "x" + "\u0301" * 40,
              "-", "--", "-x", "--out", "../x", "../../x", "/", "%s%s%n", "{0}{j}{cc}", "\u202eevil", "\ufeffbom", "a b c d e f g",
              "O'Neil & Sons", "100%", "<svg>", "\\", "name;rm -rf", "$(id)", "\u00df\u00f8\u00e6", "\ud800".encode("utf-8", "surrogatepass").decode("utf-8", "replace")]
NASTY_NUM = ["0", "-1", "1", "45", "46", "5", "6", "999999999999999999999", "-999999999999", "1e9", "nan", "inf", "", "x",
             "1.5", "0x10", "\u0663", "+3", " 2 ", "9,42", "9;42", "4096", "4097", "65536"]

def mutate(rng, data):
    data = bytearray(data)
    for _ in range(rng.randint(1, 6)):
        if not data:
            break
        kind = rng.randrange(6)
        i = rng.randrange(len(data))
        if kind == 0:
            data[i] = rng.randrange(256)
        elif kind == 1:
            del data[i:i + rng.randint(1, 40)]
        elif kind == 2:
            data[i:i] = bytes(rng.randrange(256) for _ in range(rng.randint(1, 20)))
        elif kind == 3:
            data = data[:i]
        elif kind == 4:
            j = rng.randrange(len(data))
            data[i:i] = data[j:j + rng.randint(1, 200)]
        else:
            data[i:i + 1] = rng.choice([b"\x00", b"\xff\xff\xff\xff", b"<", b"&", b"\n", b"|", b"1e999", b"-"])
    return bytes(data)


def ledger(rng, scripts, sb):
    """A ledger as the plan writes it, filled in at random and then sometimes damaged."""
    path = os.path.join(sb, "in", "ledger.txt")
    name = rng.choice(GOOD_NAMES)
    subprocess.run([sys.executable, os.path.join(scripts, "variants.py"), name, "--kind", rng.choice(["software", "goods", "local", "media"]),
                    "--countries", rng.choice(["uk", "us", "eu"]), "--ledger", path],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=TIME_LIMIT)
    text = open(path, encoding="utf-8").read() if os.path.isfile(path) else "# places planned: 3\n? | a | b | c\n"
    lines = []
    wild = rng.random() < 0.4
    for line in text.splitlines():
        if line.startswith("? |"):
            what = rng.choice(["found", "none", "none", "none", "not checked"])
            tail = {"found": "Acme Ltd https://example.com/acme", "none": "", "not checked": rng.choice(
                ["site refused: 403", "the person declined: do not search this", "denied by permission: blocked", "timeout"])}[what]
            if wild and rng.random() < 0.3:
                what, tail = rng.choice(["?", "FOUND", "maybe", "", "found", "not checked"]), rng.choice(["", rng.choice(NASTY_TEXT)])
            line = what + line[1:] + tail
        lines.append(line)
    data = ("\n".join(lines) + "\n").encode("utf-8", "replace")
    if rng.random() < 0.3:
        data = mutate(rng, data)
    if rng.random() < 0.05:
        data = b"# places planned: 99999999999999999999999\nfound | x | y | z\n"
    with open(path, "wb") as fh:
        fh.write(data)
    return path


GOOD_NAMES = ["Bright Harbour", "Kwikfix", "QuillNest", "Caf\u00e9 Luna", "\u0421\u043e\u043a\u043e\u043b", "\u6771\u4eac \u8336", "O'Neil & Sons",
              "na\u00efve-labs", "A1", "\u00d8ster\u00dfen", "\u0645\u0631\u062d\u0628\u0627", "x" * 80, "\u0938\u0942\u0930\u094d\u092f\u093e", "Blue-Moon",
              "\u0130stanbul \u00c7ay", "\u0e2a\u0e27\u0e31\u0e2a\u0e14\u0e35", "e\u0301cole", "\u05e9\u05b8\u05c1\u05dc\u05d5\u05b9\u05dd", "\ud55c\uae00 \uc571"]


def build_case(rng, scripts, sb):
    """Returns (argv, human label). Inputs go to sb/in, results may only go to sb/out.

    About half the values are sound, so that the scripts get past their argument checks and
    the damaged part reaches the code behind them."""
    ind, out = os.path.join(sb, "in"), os.path.join(sb, "out")
    py = [sys.executable]

    def pick(good, bad, p=0.15):
        return rng.choice(bad) if rng.random() < p else rng.choice(good)

    def put(name, data):
        path = os.path.join(ind, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def trap(name):
        """A link in the result folder, named like a result, pointing at something that must survive."""
        target = rng.choice([os.path.join(ind, "canary.txt"), os.path.join(sb, "outside.txt")])
        if not os.path.lexists(os.path.join(out, name)):
            os.symlink(target, os.path.join(out, name))

    kind = rng.randrange(7)
    if kind in (0, 1, 2):
        argv = py + [os.path.join(scripts, "variants.py"), pick(GOOD_NAMES, NASTY_TEXT, 0.3)]
        if rng.random() < 0.7:
            argv += ["--kind", pick(["software", "goods", "local", "media"], ["x", ""], 0.05)]
        if rng.random() < 0.6:
            argv += ["--what", pick(["invoicing app", "coffee", "a podcast about tea", "vscode extension game"], NASTY_TEXT, 0.3)]
        if rng.random() < 0.6:
            argv += ["--classes"] + [pick(["9", "42", "9,42", "35"], NASTY_NUM, 0.1) for _ in range(rng.randint(1, 3))]
        if rng.random() < 0.8:
            argv += ["--countries"] + [pick(["uk", "us", "eu", "intl"], ["zz", ""], 0.03) for _ in range(rng.randint(1, 3))]
        if rng.random() < 0.3:
            argv += ["--store"] + [pick(["de", "FR", "es"], ["x", "abc", "\u00e9\u00e9", ""], 0.2) for _ in range(rng.randint(1, 2))]
        if rng.random() < 0.7:
            name = rng.choice(["l.txt", "l.txt", "l.txt", "sub/l.txt"])
            if rng.random() < 0.4 and "/" not in name:
                trap(name)
            argv += [rng.choice(["--ledger", "--log"]), os.path.join(out, name)] + (["--force"] if rng.random() < 0.1 else [])
        if rng.random() < 0.1:
            # an existing file named without --force must be left alone (with --force the person asked for it)
            argv = [x for x in argv if x != "--force"] + [rng.choice(["--ledger", "--log"]), os.path.join(ind, "canary.txt")]
        return argv, "plan"
    if kind in (3, 4):
        led = ledger(rng, scripts, sb)
        argv = py + [os.path.join(scripts, "variants.py"), "--verify", led]
        if rng.random() < 0.8:
            body = rng.choice(["nothing was found.", "No namesake exists. https://example.com/acme", "## 4. Not checked\n- Product Hunt\n",
                               "Found: Acme Ltd https://example.com/acme. None in the results read at 9 places.",
                               rng.choice(NASTY_TEXT) * 50, "x" * 200000])
            rep = put("report.md", mutate(rng, body.encode("utf-8", "replace")) if rng.random() < 0.3 else body.encode("utf-8", "replace"))
            argv.append(pick([rep], [ind, os.path.join(ind, "missing.md")], 0.1))
        return argv, "verify"
    if kind == 5:
        rows = "date_run,source,query_or_image,filters,total_results,results_opened,status,notes\n" + "".join(
            "%s,%s,q,,%s,%s,%s,%s\n" % (pick(["2026-12-28"], ["", "x"]), rng.choice(["web", ""]), pick(["12", "0", ""], NASTY_NUM),
                                        pick(["5", "0", ""], NASTY_NUM), pick(["run", "not run", "failed", "cut off", "refused by site"], ["RUN", ""], 0.05),
                                        rng.choice(["", "n"]))
            for _ in range(rng.randint(0, 6)))
        data = rows.encode("utf-8", "replace")
        log = put("log.csv", mutate(rng, data) if rng.random() < 0.4 else data + (b"a,b\n" if rng.random() < 0.2 else b""))
        return py + [os.path.join(scripts, "variants.py"), "--check", log], "log check"
    argv = py + [os.path.join(scripts, "fees.py"), "--classes", pick(["1", "2", "3", "45"], NASTY_NUM)]
    for flag in ("--us-freeform", "--us-insufficient", "--uk-right-start", "--uk-paper", "--us-intent-to-use", "--eu-paper"):
        if rng.random() < 0.4:
            argv.append(flag)
    for flag, good in (("--us-extra-1000", ["0", "2"]), ("--us-extensions", ["0", "1", "5"]), ("--uk-series", ["0", "2", "6"])):
        if rng.random() < 0.4:
            argv += [flag, pick(good, NASTY_NUM)]
    return argv, "fees"


def snapshot(sb):
    """Everything in the sandbox except the result folder and temp: name -> content hash (links by target)."""
    seen = {}
    for root, dirs, files in os.walk(sb):
        rel = os.path.relpath(root, sb)
        if rel == ".":
            dirs[:] = [d for d in dirs if d not in ("out", "tmp")]
        for name in files + [d for d in dirs if os.path.islink(os.path.join(root, d))]:
            p = os.path.join(root, name)
            if os.path.islink(p):
                seen[os.path.relpath(p, sb)] = "link:" + os.readlink(p)
            else:
                with open(p, "rb") as fh:
                    seen[os.path.relpath(p, sb)] = hashlib.sha256(fh.read()).hexdigest()
    return seen


# The memory limit is set by the child itself before it starts the script: no code runs between
# fork and exec in this (threaded) process, which the subprocess documentation warns against.
WRAP = ("import os, resource, sys\n"
        "resource.setrlimit(resource.RLIMIT_AS, (%d, %d))\n"
        "os.execv(sys.executable, [sys.executable] + sys.argv[1:])\n" % (MEMORY_LIMIT, MEMORY_LIMIT))


def memory_limit_works():
    if os.name != "posix" or sys.platform == "darwin":
        return False
    try:
        probe = "import resource, sys; sys.exit(resource.getrlimit(resource.RLIMIT_AS)[0] != %d)" % MEMORY_LIMIT
        return subprocess.run([sys.executable, "-c", WRAP, "-c", probe],     # asks, allocates nothing
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30).returncode == 0
    except Exception:
        return False


def run_case(n, seed, scripts, root, use_limit, show=False):
    rng = random.Random(seed * 100003 + n)
    sb = tempfile.mkdtemp(prefix="case%04d-" % n, dir=root)
    for d in ("in", "out", "tmp"):
        os.mkdir(os.path.join(sb, d))
    for name in ("in/canary.txt", "outside.txt"):
        with open(os.path.join(sb, name), "w") as fh:
            fh.write("this file must not change\n")
    try:
        argv, label = build_case(rng, scripts, sb)
    except Exception as exc:    # the generator itself: not a finding about the scripts
        return n, "generator", ["could not build the case: %r" % exc], [], None
    try:
        printable = " ".join(a if a.isprintable() and len(a) < 200 else repr(a)[:200] for a in argv)
    except Exception:
        printable = repr(argv)[:600]
    if any("\x00" in a for a in argv):      # the operating system cannot pass this: nothing to test
        shutil.rmtree(sb, ignore_errors=True)
        return n, label, [], [], None
    before = snapshot(sb)
    env = dict(os.environ, TMPDIR=os.path.join(sb, "tmp"), PYTHONDONTWRITEBYTECODE="1",
               PYTHONIOENCODING="utf-8")
    faults, code = [], None
    try:
        run = [argv[0], "-c", WRAP] + argv[1:] if use_limit else argv
        p = subprocess.run(run, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIME_LIMIT, env=env, cwd=sb,
                           stdin=subprocess.DEVNULL)
        outp = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
        code = p.returncode
        if "Traceback (most recent call last)" in outp:
            faults.append("Python traceback: " + (outp.strip().splitlines() or ["?"])[-1][:160])
        elif p.returncode not in OWN_CODES:
            faults.append("exit code %s is not one of the script's own (0-2)" % p.returncode)
        elif p.returncode != 0 and not outp.strip():
            faults.append("refused (exit %d) without saying why" % p.returncode)
    except subprocess.TimeoutExpired:
        outp = ""
        faults.append("hung: no answer in %d seconds" % TIME_LIMIT)
    after = snapshot(sb)
    for name in sorted(set(before) | set(after)):
        if name not in after:
            faults.append("deleted a file outside the result folder: " + name)
        elif name not in before:
            faults.append("wrote a file outside the result folder: " + name)
        elif before[name] != after[name]:
            faults.append("changed a file it must not touch: " + name)
    left = os.listdir(os.path.join(sb, "tmp"))
    if left:
        faults.append("left temp files behind: " + ", ".join(left[:3]))
    detail = [printable] + (outp.strip().splitlines()[-12:] if (show or faults) else [])
    shutil.rmtree(sb, ignore_errors=True)
    return n, label, faults, detail, code


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=int(os.environ.get("FUZZ_SEED") or DEFAULT_SEED))
    ap.add_argument("--count", type=int, default=int(os.environ.get("FUZZ_COUNT") or 300))
    ap.add_argument("--scripts", default=os.path.join(HERE, "..", "scripts"), help="folder of the scripts to test")
    ap.add_argument("--only", type=int, help="replay one case and show its command and output")
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 2))
    a = ap.parse_args()
    scripts = os.path.abspath(a.scripts)
    use_limit = memory_limit_works()
    print("fuzz: seed %d, %d cases, time limit %d s per case, memory limit %s"
          % (a.seed, 1 if a.only is not None else a.count, TIME_LIMIT,
             "%d MB per case" % (MEMORY_LIMIT >> 20) if use_limit else "not available on this system"))
    listing = sorted(os.listdir(scripts))
    root = tempfile.mkdtemp(prefix="skill-fuzz-")
    try:
        cases = [a.only] if a.only is not None else range(a.count)
        with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
            results = list(pool.map(lambda n: run_case(n, a.seed, scripts, root, use_limit, a.only is not None), cases))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    bad = [r for r in results if r[2]]
    by = {}
    for n, label, faults, detail, code in results:
        row = by.setdefault(label, [0, 0, 0])
        row[1 if faults else 0] += 1
        row[2] += 1 if code in (0, 1) and not faults and (code == 0 or label in ("verify", "log check")) else 0
    for label in sorted(by):
        print("  %-12s %3d passed (%d ran to the end, %d refused with a message), %d failed"
              % (label, by[label][0], by[label][2], by[label][0] - by[label][2], by[label][1]))
    for n, label, faults, detail, code in bad[:15] if a.only is None else results:
        print("case %d (%s)%s" % (n, label, ":" if faults else ": passed"))
        for f in faults:
            print("    FAULT: " + f)
        for line in detail:
            print("    | " + line[:300])
    if sorted(os.listdir(scripts)) != listing:
        print("FAULT: the scripts folder gained or lost files: %s" % sorted(set(os.listdir(scripts)) ^ set(listing)))
        bad.append(None)        # counted as one more failure
    if bad:
        print("fuzz: FAILED, %d of %d cases. Replay one with: fuzz.py --seed %d --only <case number>" % (len(bad), len(results), a.seed))
        sys.exit(1)
    print("fuzz: passed, %d cases" % len(results))


if __name__ == "__main__":
    main()
