#!/usr/bin/env python3
"""Self-test of strict_read.py and ask_helper.py: what must be read, and what must be refused and how.

    python3 scripts/shared/test_shared.py        exit 0 = every line behaved as stated
"""
import os
import shlex
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ask_helper   # noqa: E402
import strict_read as S     # noqa: E402

failed = 0


def check(label, got, want):
    """`want` is the value to get, or, for a refusal, a text the message must contain."""
    global failed
    refusal = isinstance(got, Exception) or (isinstance(got, str) and isinstance(want, str))
    ok = (isinstance(want, str) and want in str(got)) if refusal else got == want
    failed += not ok
    print("%s  %s" % ("PASS" if ok else "FAIL", label) + ("" if ok else "\n      got %r, wanted %r" % (got, want)))


class Faulty(S.Shape):
    def __call__(self, value, place=""):
        return {}[value["count"]]


def read(text, shape):
    try:
        return S.json_text(text, shape, "f.json")
    except S.Damaged as exc:
        return exc


CONFIG = S.record({"name": S.line}, {"limit": S.whole(0, 10), "share": S.number(0, 1), "on": S.flag,
                                     "mode": S.choice("fast", "slow"), "rules": S.list_of(S.pair(S.line, S.pattern)),
                                     "agents": S.mapping(S.record(optional={"parent": S.nullable(S.line)})),
                                     "files": S.list_of(S.relative_glob), "note": S.document,
                                     "ids": S.one_of(S.list_of(S.line), S.mapping(S.flag))})
EVENT = S.record({"type": S.line}, {"tokens": S.whole(0)}, open=True)

# what is read
check("a full config", read('{"name": "a", "limit": 10, "share": 0.5, "on": true, "mode": "fast", "rules": [["legal", "pay"]], '
                            '"agents": {"root": {"parent": null}}, "files": ["config/*.json"], "note": "two\\nlines", "ids": ["a"]}', CONFIG),
      {"name": "a", "limit": 10, "share": 0.5, "on": True, "mode": "fast", "rules": [["legal", "pay"]],
       "agents": {"root": {"parent": None}}, "files": ["config/*.json"], "note": "two\nlines", "ids": ["a"]})
check("the second allowed form", read('{"name": "a", "ids": {"a": true}}', CONFIG), {"name": "a", "ids": {"a": True}})
check("an open record keeps keys it does not declare", read('{"type": "x", "extra": [1]}', EVENT), {"type": "x", "extra": [1]})

# what is refused, with the place and the reason
for label, text, shape, want in [
        ("a key given twice", '{"name": "a", "name": "b"}', CONFIG, 'f.json: the key "name" is given twice'),
        ("NaN", '{"name": "a", "share": NaN}', CONFIG, "f.json: NaN is not a number"),
        ("Infinity", '{"name": "a", "share": -Infinity}', CONFIG, "-Infinity is not a number"),
        ("a number that overflows", '{"name": "a", "share": 1e999}', CONFIG, "the number 1e999 is too large"),
        ("a number too long to read", '{"name": "a", "limit": %s}' % ("9" * 5000), CONFIG, "is too long to be read"),
        ("nesting too deep", "[" * 100000 + "]" * 100000, S.anything, "f.json: nested too deep"),
        ("a cut document", '{"name": "a"', CONFIG, "f.json: not valid JSON"),
        ("an empty document", "", CONFIG, "f.json: not valid JSON"),
        ("a list where an object is declared", "[]", CONFIG, "f.json: must be an object"),
        ("a missing key", "{}", CONFIG, "f.json: name: is missing"),
        ("an unknown key", '{"name": "a", "limt": 1}', CONFIG, "f.json: limt: is not a known key"),
        ("empty text", '{"name": ""}', CONFIG, "f.json: name: must be non-empty text on one line"),
        ("a name of spaces only", '{"name": "   "}', CONFIG, "f.json: name: must be non-empty text"),
        ("a pattern too big to build", '{"name": "a", "rules": [["legal", "a{%s}"]]}' % ("9" * 5000), CONFIG,
         "rules[0][1]: is not a pattern that compiles"),
        ("a control character in a name", '{"name": "a\\u0000"}', CONFIG, "f.json: name: must be non-empty text"),
        ("half a character", '{"name": "\\ud800"}', CONFIG, "f.json: name: must be non-empty text"),
        ("a line break in a name", '{"name": "a\\nb"}', CONFIG, "f.json: name: must be non-empty text"),
        ("a number as text", '{"name": "a", "limit": "3"}', CONFIG, "f.json: limit: must be a whole number"),
        ("a fraction where a whole number is declared", '{"name": "a", "limit": 1.9}', CONFIG, "limit: must be a whole number"),
        ("true where a number is declared", '{"name": "a", "share": true}', CONFIG, "share: must be a finite number"),
        ("a number below its range", '{"name": "a", "limit": -1}', CONFIG, "limit: must be at least 0 and at most 10"),
        ("a number above its range", '{"name": "a", "share": 1.5}', CONFIG, "share: must be at least 0 and at most 1"),
        ("1 where true is declared", '{"name": "a", "on": 1}', CONFIG, "on: must be true or false"),
        ("a value outside the choice", '{"name": "a", "mode": "quick"}', CONFIG, 'mode: is "quick", which is not one of: "fast", "slow"'),
        ("a pattern that does not compile", '{"name": "a", "rules": [["legal", "("]]}', CONFIG, "rules[0][1]: is not a pattern"),
        ("a rule written as an object", '{"name": "a", "rules": [{"name": "legal", "pattern": "pay"}]}', CONFIG,
         "rules[0]: must be a list of exactly two"),
        ("a rule of three parts", '{"name": "a", "rules": [["a", "b", "c"]]}', CONFIG, "rules[0]: must be a list of exactly two"),
        ("null where it is not allowed", '{"name": null}', CONFIG, "name: must be non-empty text"),
        ("an absolute path", '{"name": "a", "files": ["/etc/x"]}', CONFIG, "files[0]: must be a relative path"),
        ("a path that climbs out", '{"name": "a", "files": ["../x"]}', CONFIG, "files[0]: must be a relative path"),
        ("a value that fits neither form", '{"name": "a", "ids": [1]}', CONFIG, "ids: matches none of the 2 allowed forms"),
        ("a wrong declared key of an open record", '{"type": "x", "tokens": 1.9}', EVENT, "tokens: must be a whole number"),
        ("a number where text is declared", '{"name": "a", "note": 5}', CONFIG, "note: must be text")]:
    check("refused: " + label, read(text, shape), want)

with tempfile.TemporaryDirectory() as tmp:
    def file(name, data):
        path = os.path.join(tmp, name)
        open(path, "wb").write(data)
        return path

    def got(call, *args):
        try:
            return call(*args)
        except S.Damaged as exc:
            return exc

    check("a file that is not UTF-8", got(S.json_file, file("a.json", b'{"name": "\xff"}'), CONFIG), "a.json: not UTF-8 text")
    check("a file that is missing", got(S.json_file, os.path.join(tmp, "none.json"), CONFIG), "none.json: cannot be read")
    check("lines: blank ones are skipped", got(S.json_lines, file("t.jsonl", b'{"type": "a"}\n\n{"type": "b", "tokens": 2}\n'), EVENT),
          [{"type": "a"}, {"type": "b", "tokens": 2}])
    check("lines: # comments only where asked for", got(S.json_lines, file("t.jsonl", b'# note\n{"type": "a"}\n'), EVENT, None, True),
          [{"type": "a"}])
    check("lines: a # line is damage otherwise", got(S.json_lines, file("t.jsonl", b'# note\n{"type": "a"}\n'), EVENT),
          "t.jsonl: line 1: not valid JSON")
    check("lines: the damaged line is named", got(S.json_lines, file("t.jsonl", b'{"type": "a"}\n[1]\n'), EVENT),
          "t.jsonl: line 2: must be an object")
    COLUMNS = ("date", "source", "count")
    check("csv: rows under the exact heading", got(S.csv_file, file("l.csv", b'date,source,count\n2026-01-01,"a, b",3\n'), COLUMNS),
          [{"date": "2026-01-01", "source": "a, b", "count": "3", "line": 2}])
    for label, data, want in [
            ("another heading", b"date,source\n", "line 1: the heading must be exactly: date,source,count"),
            ("no heading", b"", "the heading is missing"),
            ("a cell too many", b"date,source,count\na,b,1,2\n", "line 2: 4 cells where 3 are expected"),
            ("a cell too few", b"date,source,count\na,b\n", "line 2: 2 cells where 3 are expected"),
            ("a quote left open", b'date,source,count\na,b,"1\nc,d,2\n', "l.csv: line"),
            ("a line break inside a cell", b'date,source,count\na,b,"1\n2"\n', "a cell holds a line break")]:
        check("refused: csv with " + label, got(S.csv_file, file("l.csv", data), COLUMNS), want)

    TABLE = S.table(COLUMNS, S.record({"date": S.line, "source": S.line, "count": S.choice("1", "2")}))
    check("csv: rows that match the row shape", got(S.csv_file, file("l.csv", b"date,source,count\na,b,1\n"), TABLE),
          [{"date": "a", "source": "b", "count": "1", "line": 2}])
    check("refused: csv with a cell its row shape refuses", got(S.csv_file, file("l.csv", b"date,source,count\na,b,1\na,,2\n"), TABLE),
          "l.csv: line 3: source: must be non-empty text")
    check("refused: a row shape that raises something else gives damage, not a crash",
          got(S.csv_file, file("l.csv", b"date,source,count\na,b,1\n"), S.table(COLUMNS, Faulty())), "l.csv: line 2: cannot be read: KeyError")
    check("refused: so does a shape for JSON", got(S.json_text, '{"count": 1}', Faulty(), "f.json"), "f.json: cannot be read: KeyError")
    check("refused: a file name no file can have", got(S.text_file, "a\x00b"), "cannot be read")

check("a space is a pattern", read('{"name": "a", "rules": [["legal", " "]]}', CONFIG), {"name": "a", "rules": [["legal", " "]]})
try:
    result = S.pattern("a{%s}" % ("9" * 5000), "rule")
except Exception as exc:
    result = exc
check("a pattern too big to build is damage when the shape is used by itself", type(result).__name__ + ": " + str(result),
      "Damaged: rule: is not a pattern that compiles")

for text, want in [("3", 3), ("0.5", "must be a whole number"), ("nan", "not valid JSON"), ("1e999", "too large"), ("11", "at most 10")]:
    try:
        result = S.option(S.whole(0, 10))(text)
    except Exception as exc:        # argparse's own error type
        result = exc
    check("a command-line number %s" % text, result, want)

# answers of a helper model
ANSWER = S.record({"gaps": S.list_of(S.line), "template": S.choice("feature", "content")})
GOOD = '{"gaps": ["x"], "template": "feature"}'


def helper(output, code=0):
    return ask_helper.ask("%s -c %s" % (shlex.quote(sys.executable), shlex.quote(
        "import sys; sys.stdout.write(sys.argv[1]); sys.exit(%d)" % code)) + " " + shlex.quote(output), "the prompt", ANSWER, 20)


for label, output, want in [
        ("the object alone", GOOD, None),
        ("prose around the object", "Here it is:\n%s\nDone." % GOOD, None),
        ("a code fence around it", "```json\n%s\n```" % GOOD, None),
        ("a label in brackets before it", "[INFO] done\n%s" % GOOD, None),
        ("a markdown link before it", "see [the notes](http://example.org) %s" % GOOD, None),
        ("a JSON list before it", "[1, 2] %s" % GOOD, None),
        ("an object inside a list", "[0, %s, 0]" % GOOD, "holds no JSON object"),
        ("two objects", GOOD + GOOD, "holds 2 JSON objects"),
        ("a cut object", GOOD[:-1], "a bracket or brace that is not JSON"),
        ("a bracket that is not JSON and holds a brace", "[INFO {] %s" % GOOD, "a bracket or brace that is not JSON"),
        ("a stray closing bracket", "] %s" % GOOD, "a closing bracket or brace with no opening one"),
        ("no object", "I cannot say.", "holds no JSON object"),
        ("a key given twice", '{"gaps": [], "gaps": ["x"], "template": "feature"}', 'the answer: the key "gaps" is given twice'),
        ("a name that is not known", '{"gaps": [], "template": "leagl"}', 'the answer: template: is "leagl", which is not one of'),
        ("an unknown key", '{"gaps": [], "template": "feature", "more": 1}', "the answer: more: is not a known key"),
        ("a missing key", '{"gaps": []}', "the answer: template: is missing")]:
    answer, why = helper(output)
    check("helper: " + label, why if why else answer, want if want else {"gaps": ["x"], "template": "feature"})
check("helper: exit 2 with a good answer", helper(GOOD, 2), (None, "the command ended with exit 2"))
check("helper: a command that does not exist", ask_helper.ask("/no/such/command", "p", ANSWER)[1][:34], "the command could not be started: ")
check("helper: no answer in time", ask_helper.ask("%s -c 'import time; time.sleep(30)'" % shlex.quote(sys.executable), "p", ANSWER, 1),
      (None, "the command did not end within 1 s"))

print("SELFTEST FAILED (%d)" % failed if failed else "SELFTEST OK")
sys.exit(1 if failed else 0)
