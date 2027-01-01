#!/bin/sh
# Self-test of the two code-safety checks: each is shown a small made-up repository with one planted
# fault and must go red for the stated reason. A check that cannot go red proves nothing when green.
#   sh scripts/ci/selftest.sh damage     # damage_cases.py (standard library only)
#   sh scripts/ci/selftest.sh semgrep   # semgrep_check.sh (needs Semgrep: SEMGREP=/path/to/semgrep)
#   sh scripts/ci/selftest.sh           # both
# Everything is written under one temporary folder that is removed at the end.
HERE=$(cd "$(dirname "$0")" && pwd) || exit 2
MODE=${1:-all}
case $MODE in damage|semgrep|all) ;; *) echo "usage: sh scripts/ci/selftest.sh [damage|semgrep|all]"; exit 2 ;; esac
T=$(mktemp -d) || exit 2
trap 'rm -rf "$T"' EXIT
fail=0

want() { # want <exit code> <text the output must contain> <label> <command...>
  code=$1; text=$2; label=$3; shift 3
  out=$("$@" 2>&1); got=$?
  if [ "$got" -eq "$code" ] && printf '%s\n' "$out" | grep -q -- "$text"; then
    echo "PASS  $label -> exit $code"
  else
    echo "FAIL  $label (want exit $code and \"$text\", got exit $got):"
    printf '%s\n' "$out" | tail -6 | sed 's/^/      /'
    fail=1
  fi
}

# -------------------------------------------------------------------------------------------- damage
skill() { # skill <repository>: a made-up repository with one sound skill, "demo"
  mkdir -p "$1/skills/demo/scripts" "$1/skills/demo/examples" "$1/scripts/shared" "$1/scripts/ci"
  cp "$HERE"/../shared/* "$1/scripts/shared/"
  cp "$HERE/../shared/strict_read.py" "$1/skills/demo/scripts/"
  cp "$HERE/../shared/run_cases.py" "$HERE/../shared/selftest.sh" "$1/skills/demo/examples/"
  cat >"$1/skills/demo/scripts/reader.py" <<'PY'
import sys

import strict_read as S

DOC = S.record({"bad": S.flag}, {"limit": S.whole(0, 10), "note": S.line})


def main():
    doc = S.json_file(sys.argv[1], DOC)
    return 1 if doc["bad"] or doc.get("limit", 0) > 5 else 0


if __name__ == "__main__":
    S.run(main)
PY
  printf '{"bad": false, "limit": 3, "note": "fine"}\n' >"$1/skills/demo/examples/good.json"
  cat >"$1/skills/demo/examples/cases.json" <<'JSON'
{"cases": [
 {"name": "a good document", "script": "reader.py", "args": ["good.json"], "exit": 0,
  "files": {"good.json": {"form": "json", "shape": "DOC"}}},
 {"name": "a bad document", "script": "reader.py", "args": ["bad.json"], "exit": 1,
  "files": {"bad.json": {"form": "json", "shape": "DOC", "text": "{\"bad\": true}"}}}
]}
JSON
}
damage() { python3 "$HERE/damage_cases.py" --root "$1"; }
edit() { # edit <file> <old text> <new text>: the old text must be there
  python3 - "$@" <<'PY'
import sys
path, old, new = sys.argv[1:]
text = open(path, encoding="utf-8").read()
assert old in text, old
open(path, "w", encoding="utf-8").write(text.replace(old, new))
PY
}

if [ "$MODE" != semgrep ]; then
  R=$T/sound; skill "$R"
  want 0 "1 skills, 2 cases, .* 0 distinct failures, 0 gaps" "a sound skill" damage "$R"
  want 0 "SELFTEST OK" "its self-test runs the same cases" sh "$R/skills/demo/examples/selftest.sh"

  R=$T/nocase; skill "$R"; cp "$R/skills/demo/scripts/reader.py" "$R/skills/demo/scripts/other.py"
  want 2 "NOT TESTED  skills/demo/scripts/other.py: no case" "a script that no case runs" damage "$R"
  printf 'no-case skills/demo/scripts/other.py -- made up for this test\n' >"$R/scripts/ci/damage-exceptions.txt"
  want 0 "EXCEPTION  no-case skills/demo/scripts/other.py" "the same script, listed with a reason" damage "$R"
  rm "$R/skills/demo/scripts/other.py"
  want 2 "does not exist; delete the line" "an exception for a script that is gone" damage "$R"

  R=$T/onlyrefusals; skill "$R"; edit "$R/skills/demo/examples/cases.json" '"exit": 0,' '"exit": 0, "damage": false,'
  edit "$R/skills/demo/examples/cases.json" '"exit": 1,' '"exit": 1, "damage": false,'
  want 2 "NOT TESTED  skills/demo/scripts/reader.py: every case of it" "a script whose cases all opt out of damage" damage "$R"

  R=$T/fixture; skill "$R"; printf '{"bad": false}\n' >"$R/skills/demo/examples/unused.json"
  want 2 "NOT TESTED  skills/demo/examples/unused.json: no case declares this fixture" "a fixture that no case declares" damage "$R"

  R=$T/undeclared; skill "$R"; printf '{}\n' >"$R/skills/demo/examples/extra.md"
  edit "$R/skills/demo/scripts/reader.py" '    return 1 if' '    open("extra.md").read()
    return 1 if'
  want 2 "it reads extra.md, which the case does not declare" "a file the script reads and the case does not declare" damage "$R"

  R=$T/unread; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"files": {"good.json"' '"files": {"more.json": {"form": "json", "shape": "DOC", "text": "{\"bad\": false}"}, "good.json"'
  want 2 "it declares more.json, but the script does not read it" "a declared file the script does not read" damage "$R"

  R=$T/outside; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"args": ["good.json"]' '"args": ["../../shared.json"]'
  edit "$R/skills/demo/examples/cases.json" '"files": {"good.json": {' '"files": {"../../shared.json": {"text": "{\"bad\": false}", '
  rm "$R/skills/demo/examples/good.json"
  want 0 "0 distinct failures, 0 gaps" "a declared file outside the skill folder is staged and damaged" damage "$R"
  edit "$R/skills/demo/scripts/reader.py" 'doc = S.json_file(sys.argv[1], DOC)' 'doc = S.json_file(sys.argv[1], S.anything)'
  want 1 "shared.json" "... and a fault in how it is read is found" damage "$R"

  R=$T/env; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"args": ["good.json"]' '"args": ["good.json"], "env": {"CONF": "conf/c.json"}'
  edit "$R/skills/demo/examples/cases.json" '"files": {"good.json": {' '"files": {"conf/c.json": {"form": "json", "shape": "DOC", "text": "{\"bad\": false}"}, "good.json": {'
  edit "$R/skills/demo/scripts/reader.py" 'import sys' 'import json, os, sys'
  edit "$R/skills/demo/scripts/reader.py" '    return 1 if' '    open(os.environ["CONF"]).read() if "CONF" in os.environ else None
    return 1 if'
  want 1 "exit 0 where a refusal (exit 2) is declared .*conf/c.json" "a file named by a variable, read without the reader" damage "$R"

  R=$T/stdin; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"args": ["good.json"], "exit": 0,' '"args": ["good.json"], "exit": 0, "stdin": {"form": "json", "shape": "DOC", "text": "{\"bad\": false}"},'
  edit "$R/skills/demo/scripts/reader.py" 'import sys' 'import json, sys'
  edit "$R/skills/demo/scripts/reader.py" '    return 1 if' '    text = sys.stdin.read()
    sys.stdin.seek(0) if sys.stdin.seekable() else None
    return 1 if'
  want 1 "exit 0 where a refusal (exit 2) is declared .*in stdin" "standard input that is read loosely and then rewound" damage "$R"

  R=$T/stdinseek; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"args": ["good.json"], "exit": 0,' '"args": ["good.json"], "exit": 0, "stdin": {"form": "json", "shape": "DOC", "text": "{\"bad\": false}"},'
  edit "$R/skills/demo/scripts/reader.py" '    return 1 if' '    sys.stdin.seek(0) if sys.stdin.seekable() else None
    text = sys.stdin.read()
    return 1 if'
  want 1 "exit 0 where a refusal (exit 2) is declared .*in stdin" "standard input that is repositioned and then read loosely" damage "$R"

  R=$T/envscripts; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"args": ["good.json"]' '"args": ["good.json"], "env": {"CONF": "../scripts/conf.json"}'
  edit "$R/skills/demo/examples/cases.json" '"files": {"good.json": {' '"files": {"../scripts/conf.json": {"form": "json", "shape": "DOC", "text": "{\"bad\": false}"}, "good.json": {'
  edit "$R/skills/demo/scripts/reader.py" 'import sys' 'import os, sys'
  edit "$R/skills/demo/scripts/reader.py" '    return 1 if' '    open(os.environ["CONF"]).read() if "CONF" in os.environ else None
    return 1 if'
  want 1 "exit 0 where a refusal (exit 2) is declared .*scripts/conf.json" "a file made inside scripts/ and named by a variable is damaged too" damage "$R"

  R=$T/comment; skill "$R"; printf '# /usr/bin/python3 -I reader.py other.json\n' >>"$R/skills/demo/scripts/reader.py"
  want 0 "0 distinct failures, 0 gaps" "a comment that looks like a command changes nothing" damage "$R"

  R=$T/loose; skill "$R"
  edit "$R/skills/demo/scripts/reader.py" 'doc = S.json_file(sys.argv[1], DOC)' 'doc = S.json_file(sys.argv[1], S.record({"bad": S.anything}, open=True))'
  want 1 "exit [01] where a refusal (exit 2) is declared" "a script that reads with a looser shape than it declares" damage "$R"

  R=$T/crash; skill "$R"
  edit "$R/skills/demo/scripts/reader.py" 'doc = S.json_file(sys.argv[1], DOC)' 'doc = S.json_file(sys.argv[1], S.anything); doc["bad"]'
  want 1 "the script crashed" "a script that crashes on a damaged input" damage "$R"

  R=$T/hang; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"exit": 0,' '"exit": 0, "seconds": 2,'
  edit "$R/skills/demo/scripts/reader.py" 'doc = S.json_file(sys.argv[1], DOC)' 'doc = S.json_file(sys.argv[1], S.anything)
    while doc != {"bad": False, "limit": 3, "note": "fine"}:
        pass'
  want 1 "no answer in time" "a script that hangs on a damaged input" damage "$R"

  R=$T/decodes; skill "$R"
  edit "$R/skills/demo/scripts/reader.py" 'import sys' 'import json, sys'
  edit "$R/skills/demo/scripts/reader.py" '    return 1 if' '    json.loads("{}")
    return 1 if'
  want 2 "DECODES INPUT ITSELF  skills/demo/scripts/reader.py line" "a script that decodes JSON itself" damage "$R"
  printf 'decodes skills/demo/scripts/reader.py -- made up for this test\n' >"$R/scripts/ci/damage-exceptions.txt"
  want 0 "EXCEPTION  decodes skills/demo/scripts/reader.py" "the same script, listed with a reason" damage "$R"
  skill "$R"
  want 2 "STALE EXCEPTION  decodes skills/demo/scripts/reader.py" "an exception the script no longer needs" damage "$R"

  R=$T/copy; skill "$R"; printf '\n# changed here\n' >>"$R/skills/demo/scripts/strict_read.py"
  want 2 "NOT THE SHARED FILE  skills/demo/scripts/strict_read.py" "a copy of the reader that differs from the shared one" damage "$R"
  R=$T/ownselftest; skill "$R"; printf 'python3 ../scripts/reader.py other.json\n' >>"$R/skills/demo/examples/selftest.sh"
  want 2 "NOT THE SHARED FILE  skills/demo/examples/selftest.sh" "a self-test with a call of its own" damage "$R"

  R=$T/wrongresult; skill "$R"; edit "$R/skills/demo/examples/cases.json" '"exit": 1,' '"exit": 0,'
  want 2 "NOT AS DECLARED  skills/demo, case 'a bad document': the case does not give its expected result" "a case whose expected result is wrong" damage "$R"
  want 1 "FAIL  a bad document" "... and the skill's self-test fails on it too" sh "$R/skills/demo/examples/selftest.sh"

  R=$T/noshape; skill "$R"; edit "$R/skills/demo/examples/cases.json" '"shape": "DOC"}}},' '"shape": "NOPE"}}},'
  want 2 "the script has no shape named NOPE" "a case that names a shape the script does not have" damage "$R"

  R=$T/badcases; skill "$R"; edit "$R/skills/demo/examples/cases.json" '"exit": 1,' '"exit": 1, "exits": 1,'
  want 2 "NOT TESTED  skills/demo: cases.json: cases\[1\].exits: is not a known key" "a misspelt key in cases.json" damage "$R"

  R=$T/pattern; skill "$R"; mkdir "$R/skills/demo/examples/data"; mv "$R/skills/demo/examples/good.json" "$R/skills/demo/examples/data/"
  edit "$R/skills/demo/examples/cases.json" '"args": ["good.json"]' '"args": ["data/good.json"]'
  edit "$R/skills/demo/examples/cases.json" '"files": {"good.json"' '"files": {"data/*.json"'
  want 0 "0 distinct failures, 0 gaps" "a fixture declared by a pattern" damage "$R"
  edit "$R/skills/demo/scripts/reader.py" 'doc = S.json_file(sys.argv[1], DOC)' 'doc = S.json_file(sys.argv[1], S.record({"bad": S.anything}, open=True))'
  want 1 "where a refusal (exit 2) is declared .*data/good.json" "... is damaged where it lies" damage "$R"

  R=$T/shown; skill "$R"
  printf 'Run `python3 scripts/reader.py examples/good.json` and read the result.\n' >"$R/skills/demo/SKILL.md"
  edit "$R/skills/demo/examples/cases.json" ']}' '], "shown": {"in": ["SKILL.md"]}}'
  want 0 "PASS  shown in SKILL.md: scripts/reader.py examples/good.json" "a command shown in the skill's text is run by its self-test" sh "$R/skills/demo/examples/selftest.sh"
  want 0 "0 distinct failures, 0 gaps" "... and the damage check takes the same cases file" damage "$R"
  edit "$R/skills/demo/SKILL.md" 'examples/good.json' 'examples/gone.json'
  want 1 "FAIL  shown in SKILL.md" "... and one that no longer runs is found" sh "$R/skills/demo/examples/selftest.sh"
  edit "$R/skills/demo/SKILL.md" 'scripts/reader.py examples/gone.json' 'scripts/reader.py'
  want 1 "show no script command" "... and so is a text that shows no command at all" sh "$R/skills/demo/examples/selftest.sh"

  R=$T/lessthan; skill "$R"
  printf 'Run `python3 scripts/reader.py examples/good.json`, then `python3 scripts/reader.py "A < B.json"`.\n' >"$R/skills/demo/SKILL.md"
  edit "$R/skills/demo/examples/cases.json" ']}' '], "shown": {"in": ["SKILL.md"]}}'
  want 1 "FAIL  shown in SKILL.md: scripts/reader.py \"A < B.json\"" "a shown command with a less-than sign is run, not passed over" sh "$R/skills/demo/examples/selftest.sh"
  cp "$R/skills/demo/examples/good.json" "$R/skills/demo/A < B.json"
  want 0 "PASS  shown in SKILL.md: scripts/reader.py \"A < B.json\"" "... and passes when it works" sh "$R/skills/demo/examples/selftest.sh"
  edit "$R/skills/demo/SKILL.md" '"A < B.json"' '<your file>'
  want 1 "FAIL  shown in SKILL.md: scripts/reader.py <your file>" "a placeholder nobody made real is run as it stands, and fails here" sh "$R/skills/demo/examples/selftest.sh"
  edit "$R/skills/demo/examples/cases.json" '"in": ["SKILL.md"]' '"in": ["SKILL.md"], "skip": ["<your file>"]'
  want 0 "SELFTEST OK" "... unless cases.json names it under skip" sh "$R/skills/demo/examples/selftest.sh"

  R=$T/links; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"args": ["bad.json"], "exit": 1,' '"args": ["link.json"], "exit": 1,'
  edit "$R/skills/demo/examples/cases.json" '"files": {"bad.json": {' '"files": {"link.json": {"link_to": "bad.json"}, "bad.json": {'
  want 0 "SELFTEST OK" "a case may lay a link to a file" sh "$R/skills/demo/examples/selftest.sh"
  edit "$R/skills/demo/examples/cases.json" '"link_to": "bad.json"' '"link_to": "../../../../../outside.json"'
  want 1 "would lie outside the temporary folder" "... but not one that leads out of the temporary folder" sh "$R/skills/demo/examples/selftest.sh"
  edit "$R/skills/demo/examples/cases.json" '"link.json": {"link_to": "../../../../../outside.json"}' '"link.json": {"pipe": true}'
  edit "$R/skills/demo/examples/cases.json" '"args": ["link.json"], "exit": 1,' '"args": ["link.json"], "exit": 1, "seconds": 2,'
  want 1 "no answer in time" "a pipe laid by a case is a pipe: a script that opens it gets no answer" sh "$R/skills/demo/examples/selftest.sh"

  R=$T/twins; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"args": ["good.json"]' '"args": ["good.json", "twin.json"]'
  edit "$R/skills/demo/examples/cases.json" '"files": {"good.json": {' '"files": {"twin.json": {"form": "json", "shape": "DOC", "text": "{\"bad\": false, \"limit\": 3, \"note\": \"fine\"}\n"}, "good.json": {'
  edit "$R/skills/demo/scripts/reader.py" '    return 1 if' '    S.json_file(sys.argv[2], DOC) if len(sys.argv) > 2 else None
    return 1 if'
  want 0 "0 distinct failures, 0 gaps" "two declared inputs with the same content, both read strictly" damage "$R"
  edit "$R/skills/demo/scripts/reader.py" 'S.json_file(sys.argv[2], DOC) if' 'S.json_file(sys.argv[2], S.record(open=True)) if'
  want 1 "where a refusal (exit 2) is declared .* in twin.json" "... and the one that is read loosely is found, though its twin is read strictly" damage "$R"

  R=$T/cells; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"args": ["good.json"]' '"args": ["good.json", "log.csv"]'
  edit "$R/skills/demo/examples/cases.json" '"files": {"good.json": {' '"files": {"log.csv": {"form": "csv", "shape": "LOG", "text": "date,query,count\n2026-12-28,amber,1\n"}, "good.json": {'
  edit "$R/skills/demo/scripts/reader.py" 'DOC = ' 'LOG = S.table(("date", "query", "count"), S.record({"date": S.line, "query": S.line, "count": S.choice("0", "1")}))
DOC = '
  edit "$R/skills/demo/scripts/reader.py" '    return 1 if' '    S.csv_file(sys.argv[2], LOG) if len(sys.argv) > 2 else None
    return 1 if'
  want 0 "0 distinct failures, 0 gaps" "a CSV input whose rows are read by the declared table" damage "$R"
  edit "$R/skills/demo/scripts/reader.py" 'S.csv_file(sys.argv[2], LOG) if' 'S.csv_file(sys.argv[2], LOG.columns) if'
  want 1 "where a refusal (exit 2) is declared .*row 1, cell" "... and a script that no longer checks a cell is found" damage "$R"

  R=$T/refused; skill "$R"
  edit "$R/skills/demo/examples/cases.json" '"shape": "DOC"' '"shape": "DOC", "refused": {"exit": 0, "out": "WARNING: "}'
  want 1 "exit 2 where a refusal (exit 0) is declared" "a declared fail-open refusal that the script does not give" damage "$R"
  edit "$R/skills/demo/scripts/reader.py" 'doc = S.json_file(sys.argv[1], DOC)' 'try:
        doc = S.json_file(sys.argv[1], DOC)
    except S.Damaged as exc:
        print("WARNING: %s" % exc, file=sys.stderr)
        return 0'
  want 0 "0 distinct failures, 0 gaps" "the same refusal, given with its warning" damage "$R"
  edit "$R/skills/demo/scripts/reader.py" 'print("WARNING: %s" % exc, file=sys.stderr)' 'pass'
  want 1 "but the output lacks 'WARNING: '" "... and required to say so" damage "$R"
fi

# ------------------------------------------------------------------------------------------- semgrep
repo() { # repo <folder>: a git repository with one clean program of every kind
  mkdir -p "$1/.github/workflows" "$1/hidden"
  printf 'import sys\nprint(sys.argv[1:])\n' >"$1/a.py"
  printf '#!/bin/sh\necho "$1"\n' >"$1/run.sh"
  printf '#!/bin/sh\necho tool\n' >"$1/tool"; chmod +x "$1/tool"
  printf 'console.log("x");\n' >"$1/lib.js"
  printf 'import sys\nprint(len(sys.argv))\n' >"$1/hidden/x.py"
  printf 'name: w\non: push\npermissions:\n  contents: read\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n' >"$1/.github/workflows/w.yml"
  printf '# notes\n' >"$1/README.md"
  git -C "$1" init -q && git -C "$1" add -A
}

if [ "$MODE" != damage ]; then
  SEMGREP=${SEMGREP:-semgrep}; export SEMGREP
  if ! "$SEMGREP" --version >/dev/null 2>&1; then
    echo "FAIL  Semgrep is not available (set SEMGREP=/path/to/semgrep); the semgrep half was NOT tested"; fail=1
  else
    R=$T/sg-clean; repo "$R"
    want 0 "6 of 6 program files scanned, 0 findings" "a clean repository, every program file scanned" sh "$HERE/semgrep_check.sh" "$R"

    R=$T/sg-ignored; repo "$R"; printf 'hidden/\n' >"$R/.semgrepignore"; git -C "$R" add -A
    want 2 "  hidden/x.py" "a file hidden by .semgrepignore" sh "$HERE/semgrep_check.sh" "$R"

    R=$T/sg-finding; repo "$R"; printf 'import subprocess, sys\nsubprocess.run(sys.argv[1], shell=True)\n' >"$R/hidden/x.py"
    want 1 "hidden/x.py:2" "a dangerous line" sh "$HERE/semgrep_check.sh" "$R"

    R=$T/sg-nogit; mkdir "$R"; printf 'print(1)\n' >"$R/a.py"
    RB=$T/sg-ruby; repo "$RB"; echo 'puts 1' >"$RB/check.rb"; git -C "$RB" add -A
    want 2 "  check.rb" "a language the rules do not cover" sh "$HERE/semgrep_check.sh" "$RB"

    RL=$T/sg-license; repo "$RL"; echo 'terms' >"$RL/LICENSE"; echo 'puts 1' >"$RL/run.LICENSE"; git -C "$RL" add -A
    want 2 "  run.LICENSE" "a file whose name only ends in LICENSE" sh "$HERE/semgrep_check.sh" "$RL"

    want 2 "Not a git checkout" "a folder that is not a git checkout" env GIT_CEILING_DIRECTORIES="$T" sh "$HERE/semgrep_check.sh" "$R"

    want 2 "Semgrep itself failed" "a Semgrep that cannot run" env SEMGREP=/nonexistent/semgrep sh "$HERE/semgrep_check.sh" "$T/sg-clean"
  fi
fi

[ $fail -eq 0 ] && echo "SELFTEST OK" || echo "SELFTEST FAILED"
exit $fail
