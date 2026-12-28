#!/usr/bin/env python3
"""Damaged and random inputs for every script of this skill. Standard library only, no network.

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
import struct
import subprocess
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SEED = 20261228
TIME_LIMIT = 20             # seconds per case
MEMORY_LIMIT = 1536 << 20   # bytes of address space per case, where the system can enforce it
OWN_CODES = (0, 1, 2, 3)

NASTY_TEXT = ["", " ", "!!!", "a", "A" * 81, "A" * 5000, "Caf\u00e9 Luna", "\u0421\u043e\u043a\u043e\u043b", "\u6771\u4eac \u8336",
              "\u0645\u0631\u062d\u0628\u0627", "na\u0308ive", "\U0001f600 smile", "a|b", 'a"b', "a\nb", "a\x00b", "a\tb", "x" + "\u0301" * 40,
              "-", "--", "-x", "--out", "..", "../../x", "/", "%s%s%n", "{0}{j}{cc}", "\u202eevil", "\ufeffbom", "a b c d e f g",
              "O'Neil & Sons", "100%", "<svg>", "\\", "name;rm -rf", "$(id)", "\u00df\u00f8\u00e6", "\ud800".encode("utf-8", "surrogatepass").decode("utf-8", "replace")]
NASTY_NUM = ["0", "-1", "1", "45", "46", "5", "6", "999999999999999999999", "-999999999999", "1e9", "nan", "inf", "", "x",
             "1.5", "0x10", "\u0663", "+3", " 2 ", "9,42", "9;42", "4096", "4097", "65536"]
SVG_BITS = [
    '<use href="#a"/>', '<use xlink:href="#a" x="1e999"/>', '<g id="a"><use href="#a"/></g>',
    '<rect width="1e999" height="nan"/>', '<circle r="-5"/>', '<path d="M0 0L1e308 1e308Z"/>', '<path d="M"/>',
    '<path d="M0 0 A 0 0 0 1 1 5 5 C"/>', '<path d="' + "L1 1" * 3000 + '"/>', '<rect fill="#00000000" width="5" height="5"/>',
    '<rect fill="rgba(0,0,0,0)" width="5" height="5"/>', '<rect fill="rgba(1,2)" width="5" height="5"/>',
    '<rect fill="url(#g)" width="5" height="5"/>', '<image href="file:///etc/passwd"/>', '<image href="http://example.invalid/x.png"/>',
    '<text>hi</text>', '<style>*{fill:red}</style>', '<script>alert(1)</script>', '<foreignObject/>',
    '<rect style="fill:#12345678;stroke:rgba(9,9,9,.5)" width="3" height="3"/>', '<g transform="scale(1e200)"><rect width="1" height="1"/></g>',
    '<g transform="matrix(0 0 0 0 0 0)"><rect width="1" height="1"/></g>', '<g transform="rotate(nan)"><rect width="1" height="1"/></g>',
    '<polygon points="1,2 3"/>', '<ellipse rx="1e300" ry="1e300"/>', '<rect opacity="-3" fill-opacity="900%" width="2" height="2"/>',
    "<g>" * 150 + "<rect width='1' height='1'/>" + "</g>" * 150, '<svg viewBox="0 0 0 0"/>', '<rect stroke="red" stroke-width="1e99" width="2" height="2"/>',
]
VIEWBOXES = ['0 0 10 10', '0 0 0 0', '0 0 -5 5', '0 0 1e999 1', 'a b c d', '', '0 0 1e-320 1e-320', '0 0 100000 100000', '5']


def bomb_svg(levels, fan):
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><defs><rect id="a0" width="1" height="1"/>']
    for i in range(1, levels + 1):
        out.append('<g id="a%d">%s</g>' % (i, ('<use href="#a%d"/>' % (i - 1)) * fan))
    out.append('</defs><use href="#a%d"/></svg>' % levels)
    return "".join(out).encode()


def png(w, h, rgba=None, claim=None, extra=b"", colour=6, depth=8, raw=None):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    if raw is None:
        px = rgba or bytes([200, 30, 30, 255]) * (w * h)
        raw = b"".join(b"\x00" + px[y * w * 4:(y + 1) * w * 4] for y in range(h))
    cw, ch = claim or (w, h)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", cw, ch, depth, colour, 0, 0, 0)) + extra +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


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


def random_svg(rng, base):
    kind = rng.randrange(8)
    if kind == 0:
        return mutate(rng, base)
    if kind == 1:
        return bomb_svg(rng.choice([12, 22, 40, 90, 140]), rng.choice([2, 3, 10]))
    if kind == 2:
        return b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><svg xmlns="http://www.w3.org/2000/svg"><title>&b;</title></svg>'
    if kind == 3:
        return rng.choice([b"", b"<svg", b"not svg at all", b"\x00" * 100, b"<html/>", b"<svg/>", "<svg xmlns='http://www.w3.org/2000/svg'/>".encode("utf-16")])
    body = "".join(rng.choice(SVG_BITS) for _ in range(rng.randint(1, 6)))
    return ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="%s" width="%s" height="%s">'
            '<g id="a">%s</g></svg>' % (rng.choice(VIEWBOXES), rng.choice(NASTY_NUM), rng.choice(NASTY_NUM), body)).encode("utf-8", "replace")


def random_png(rng):
    kind = rng.randrange(8)
    good = png(12, 9)
    if kind == 0:
        return mutate(rng, good)
    if kind == 1:                                       # a header that promises little, a stream that holds a lot
        return png(2, 2, raw=b"\x00" * (60 << 20))
    if kind == 2:                                       # a header that promises a lot
        return png(2, 2, claim=(rng.choice([0, 1, 5000, 70000, 2 ** 31 - 1]), rng.choice([0, 1, 5000, 2 ** 31 - 1])))
    if kind == 3:
        return png(4, 4, colour=rng.choice([0, 2, 3, 4, 5, 7]), depth=rng.choice([1, 2, 4, 8, 16, 3]))
    if kind == 4:
        return good[:rng.randrange(len(good))]
    if kind == 5:
        return png(3, 3, colour=3, raw=b"\x00\xff\xff\xff" * 3)       # palette image without a palette
    if kind == 6:
        return png(300, 300)
    return good


def ledger(rng, scripts, sb):
    """A ledger as the plan writes it, filled in at random and then sometimes damaged."""
    path = os.path.join(sb, "in", "ledger.txt")
    name = rng.choice(["Bright Harbour", "Kwikfix", "Caf\u00e9 Luna", "\u0421\u043e\u043a\u043e\u043b", "a"])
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
              "na\u00efve-labs", "A1", "\u00d8ster\u00dfen", "\u0645\u0631\u062d\u0628\u0627", "x" * 80]


def build_case(rng, scripts, sb):
    """Returns (argv, human label). Inputs go to sb/in, results may only go to sb/out.

    About half the values are sound, so that the scripts get past their argument checks and
    the damaged part reaches the code behind them."""
    ind, out = os.path.join(sb, "in"), os.path.join(sb, "out")
    py = [sys.executable]
    mark_svg = open(os.path.join(HERE, "mark.svg"), "rb").read()
    other_svg = open(os.path.join(HERE, "other-mark.svg"), "rb").read()

    def pick(good, bad, p=0.15):
        return rng.choice(bad) if rng.random() < p else rng.choice(good)

    def put(name, data):
        path = os.path.join(ind, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def image(name="m", p_bad=0.6):
        if rng.random() > p_bad:
            return put(name + ".svg", rng.choice([mark_svg, other_svg])) if rng.random() < 0.7 else put(name + ".png", png(rng.randint(1, 40), rng.randint(1, 40)))
        roll = rng.random()
        if roll < 0.55:
            return put(name + rng.choice([".svg", ".svg", ".SVG"]), random_svg(rng, mark_svg))
        if roll < 0.9:
            return put(name + ".png", random_png(rng))
        return put(name + rng.choice([".jpg", ".gif", ".txt", ""]), mutate(rng, mark_svg))

    def trap(name):
        """A link in the result folder, named like a result, pointing at something that must survive."""
        target = rng.choice([os.path.join(ind, "canary.txt"), os.path.join(sb, "outside.txt")])
        if not os.path.lexists(os.path.join(out, name)):
            os.symlink(target, os.path.join(out, name))

    kind = rng.randrange(12)
    if kind in (0, 1):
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
            argv += [rng.choice(["--ledger", "--log"]), os.path.join(out, name)] + (["--force"] if rng.random() < 0.7 else [])
        if rng.random() < 0.1:
            # an existing file named without --force must be left alone (with --force the person asked for it)
            argv = [x for x in argv if x != "--force"] + [rng.choice(["--ledger", "--log"]), os.path.join(ind, "canary.txt")]
        return argv, "plan"
    if kind in (2, 3):
        led = ledger(rng, scripts, sb)
        argv = py + [os.path.join(scripts, "variants.py"), "--verify", led]
        if rng.random() < 0.8:
            body = rng.choice(["nothing was found.", "No namesake exists. https://example.com/acme", "## 4. Not checked\n- Product Hunt\n",
                               "Found: Acme Ltd https://example.com/acme. None in the results read at 9 places.",
                               rng.choice(NASTY_TEXT) * 50, "x" * 200000])
            rep = put("report.md", mutate(rng, body.encode("utf-8", "replace")) if rng.random() < 0.3 else body.encode("utf-8", "replace"))
            argv.append(pick([rep], [ind, os.path.join(ind, "missing.md")], 0.1))
        return argv, "verify"
    if kind == 4:
        rows = "date_run,source,query_or_image,filters,total_results,results_opened,status,notes\n" + "".join(
            "%s,%s,q,,%s,%s,%s,%s\n" % (pick(["2026-12-28"], ["", "x"]), rng.choice(["web", ""]), pick(["12", "0", ""], NASTY_NUM),
                                        pick(["5", "0", ""], NASTY_NUM), pick(["run", "not run", "failed", "cut off", "refused by site"], ["RUN", ""], 0.05),
                                        rng.choice(["", "n"]))
            for _ in range(rng.randint(0, 6)))
        data = rows.encode("utf-8", "replace")
        log = put("log.csv", mutate(rng, data) if rng.random() < 0.4 else data + (b"a,b\n" if rng.random() < 0.2 else b""))
        return py + [os.path.join(scripts, "variants.py"), "--check", log], "log check"
    if kind == 5:
        argv = py + [os.path.join(scripts, "fees.py"), "--classes", pick(["1", "2", "3", "45"], NASTY_NUM)]
        for flag, good in (("--us-freeform", ["0", "1"]), ("--us-insufficient", ["0", "1"]), ("--us-extra-1000", ["0", "2"]),
                           ("--us-extensions", ["0", "1", "5"]), ("--uk-series", ["0", "2", "6"])):
            if rng.random() < 0.4:
                argv += [flag, pick(good, NASTY_NUM)]
        argv += [f for f in ("--uk-right-start", "--uk-paper", "--us-intent-to-use", "--eu-paper") if rng.random() < 0.4]
        return argv, "fees"
    if kind in (6, 7):
        table = {"us": ["first_filing_abroad", "office_action", "office_action_madrid", "published", "notice_of_allowance", "abandoned",
                        "notice_of_abandonment", "registered", "registered_madrid"],
                 "uk": ["first_filing_abroad", "right_start_report", "examination_report", "published", "registered", "expires"],
                 "eu": ["first_filing_abroad", "filed", "published", "registered"],
                 "madrid": ["designation_notified", "international_registration"]}
        dates = ["2027-01-31", "2028-02-29", "2027-08-31", "1900-01-01", "2200-12-31", "2027-12-31"]
        bad_dates = ["2027-02-30", "0001-01-01", "9999-12-31", "9990-06-15", "1899-12-31", "2027-13-01", "27-1-1", "today", "",
                     "2027-01-31 ", "2027/01/31", "\u0662\u0660\u0662\u0667-01-01", "2027-01-31=x"]
        office = pick(sorted(table), ["zz", ""], 0.05)
        argv = py + [os.path.join(scripts, "deadlines.py")]
        if rng.random() < 0.95:
            argv += ["--office", office]
        for _ in range(rng.randint(1, 4)):
            argv += ["--event", "%s=%s" % (pick(table.get(office, table["us"]), ["nonsense", "", "registered_madrid"], 0.1), pick(dates, bad_dates))]
        if rng.random() < 0.3:
            argv += ["--mark", rng.choice(GOOD_NAMES + NASTY_TEXT)]
        if rng.random() < 0.6:
            name = pick(["d.ics"], ["d.txt", "sub/d.ics"], 0.15)
            if rng.random() < 0.4 and "/" not in name:
                trap(name)
            argv += ["--ics", os.path.join(out, name)] + (["--force"] if rng.random() < 0.7 else [])
        if rng.random() < 0.05:
            argv += ["--list"]
        return argv, "deadlines"
    if kind in (8, 9):
        src = image()
        for name in ("mark-on-white.png", "mark-on-white.jpg", "mark-black.svg", "mark-on-white.png.tmp.png"):
            if rng.random() < 0.3:
                trap(name)
        if rng.random() < 0.15 and not os.path.lexists(os.path.join(out, "mark-on-white.png")):
            os.symlink(src, os.path.join(out, "mark-on-white.png"))
        dest = pick([out], [ind, os.path.join(out, "new"), src], 0.12)
        return (py + [os.path.join(scripts, "mark_image.py"), src, "--out", dest] + (["--black"] if rng.random() < 0.5 else []) +
                (["--force"] if rng.random() < 0.9 else [])), "mark image"
    if kind == 10:
        a, b = image("a", 0.35), image("b", 0.35)
        argv = py + [os.path.join(scripts, "silhouette.py"), a, b] + ([image("c", 0.3)] if rng.random() < 0.3 else [])
        if rng.random() < 0.6:
            argv.append("--json")
        if rng.random() < 0.3:
            argv += ["--threshold", pick(["0.5", "0", "1"], NASTY_NUM, 0.3)]
        return argv, "silhouette"
    src = image()
    name = pick(["r.png"], ["sub/r.png"], 0.1)
    if rng.random() < 0.4 and "/" not in name:
        trap(name)
    dest = pick([os.path.join(out, name)], [src], 0.1)
    argv = py + [os.path.join(scripts, "render.py"), src, "--out", dest, "--size", pick(["64", "16", "200", "1"], NASTY_NUM)]
    if rng.random() < 0.5:
        argv += ["--bg", pick(["#fff", "red", "#112233"], ["#11223344", "rgba(0,0,0,0)", "none", "", "url(#x)", "1e999"], 0.3)]
    if rng.random() < 0.1:
        argv += [rng.choice(["--height", "--pad", "--circle"]), rng.choice(NASTY_NUM)]
    return argv + (["--force"] if rng.random() < 0.85 else []), "render"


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


def limits():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    except Exception:           # no such limit on this system (macOS refuses it): the time limit still applies
        pass


def memory_limit_works():
    if os.name != "posix" or sys.platform == "darwin":
        return False
    try:
        return subprocess.run([sys.executable, "-c", "x = bytearray(%d)" % (MEMORY_LIMIT * 2)], preexec_fn=limits,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30).returncode != 0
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
    env = dict(os.environ, LOGO_RENDERER="builtin", TMPDIR=os.path.join(sb, "tmp"), PYTHONDONTWRITEBYTECODE="1",
               PYTHONIOENCODING="utf-8")
    faults, code = [], None
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIME_LIMIT, env=env, cwd=sb,
                           preexec_fn=limits if use_limit else None)
        outp = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
        code = p.returncode
        if "Traceback (most recent call last)" in outp:
            faults.append("Python traceback: " + (outp.strip().splitlines() or ["?"])[-1][:160])
        elif p.returncode not in OWN_CODES:
            faults.append("exit code %s is not one of the script's own (0-3)" % p.returncode)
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
    ap.add_argument("--count", type=int, default=int(os.environ.get("FUZZ_COUNT") or 240))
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
