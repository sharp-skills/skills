#!/bin/sh
# Self-test of the two code-safety checks: each is shown a small made-up repository with one planted
# fault and must go red for the stated reason. A check that cannot go red proves nothing when green.
#   sh scripts/ci/selftest.sh fuzz      # fuzz_skills.py (standard library only)
#   sh scripts/ci/selftest.sh semgrep   # semgrep_check.sh (needs Semgrep: SEMGREP=/path/to/semgrep)
#   sh scripts/ci/selftest.sh           # both
# Everything is written under one temporary folder that is removed at the end.
HERE=$(cd "$(dirname "$0")" && pwd) || exit 2
MODE=${1:-all}
case $MODE in fuzz|semgrep|all) ;; *) echo "usage: sh scripts/ci/selftest.sh [fuzz|semgrep|all]"; exit 2 ;; esac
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

# ---------------------------------------------------------------------------------------------- fuzz
skill() { # skill <repository> <name>: a skill whose script reads JSON from a file or from stdin, properly
  mkdir -p "$1/skills/$2/scripts" "$1/skills/$2/examples"
  cat >"$1/skills/$2/scripts/reader.py" <<'PY'
import json, sys


def main():
    data = sys.stdin.read() if sys.argv[1] == "-" else open(sys.argv[1], encoding="utf-8").read()
    try:
        doc = json.loads(data)
    except ValueError as exc:
        print("cannot read input:", str(exc)[:100], file=sys.stderr)
        return 2
    if not isinstance(doc, dict):
        return 2
    return 1 if doc.get("bad") else 0


try:
    sys.exit(main())
except (ValueError, RecursionError, OSError):
    sys.exit(2)
PY
  printf '{"bad": false}\n' >"$1/skills/$2/examples/good.json"
  cat >"$1/skills/$2/examples/selftest.sh" <<'SH'
cd "$(dirname "$0")" || exit 2
python3 ../scripts/reader.py good.json || exit 1
printf '{"bad": false}' | python3 ../scripts/reader.py - || exit 1
F=$(mktemp) || exit 2
printf '{"bad": true}' >"$F"
python3 ../scripts/reader.py "$F"; code=$?
rm -f "$F"
[ "$code" -eq 1 ]
SH
}

script() { # script <repository> <skill> <file name> <python source reading sys.argv[1]>
  printf '%s\n' "$4" >"$1/skills/$2/scripts/$3"
}

# First lines of a script that reads its first argument as JSON and refuses damage properly (exit 2), so
# that whatever the check finds comes from the lines added after them.
SOUND='import json, os, sys
try:
    json.load(open(sys.argv[1], "rb"))
except (ValueError, RecursionError):
    sys.exit(2)'

fuzz() { # fuzz <repository> [options]
  repo=$1; shift
  python3 "$HERE/fuzz_skills.py" --root "$repo" --rounds 30 "$@"
}

if [ "$MODE" != semgrep ]; then
  R=$T/covered; skill "$R" demo
  want 0 "1 of 1 scripts covered, 0 exceptions, 3 calls" "file, stdin and temporary-file calls are all replayed" fuzz "$R"

  # --- coverage: green only when every program was actually tested ---
  R=$T/second; skill "$R" demo
  script "$R" demo extra.py 'import json, sys; json.load(open(sys.argv[1]))'
  want 2 "NOT COVERED  skills/demo/scripts/extra.py: the self-test never runs it" "a second script the self-test never runs" fuzz "$R"
  printf 'not-fuzzed skills/demo/scripts/extra.py -- made up for this test\n' >"$T/line"
  mkdir -p "$R/scripts/ci"; cp "$T/line" "$R/scripts/ci/fuzz-exceptions.txt"
  want 0 "EXCEPTION  not-fuzzed skills/demo/scripts/extra.py" "the same script, listed as an exception with a reason" fuzz "$R"
  printf 'not-fuzzed skills/demo/scripts/extra.py\n' >"$R/scripts/ci/fuzz-exceptions.txt"
  want 2 "kind one of" "an exception without a reason" fuzz "$R"
  printf 'not-fuzzed skills/demo/scripts/reader.py -- made up for this test\n' >>"$T/line"
  cp "$T/line" "$R/scripts/ci/fuzz-exceptions.txt"
  want 2 "STALE EXCEPTION  skills/demo/scripts/reader.py" "an exception for a script that is tested" fuzz "$R"
  printf 'not-fuzzed skills/demo/scripts/gone.py -- made up for this test\n' >"$R/scripts/ci/fuzz-exceptions.txt"
  want 2 "skills/demo/scripts/gone.py does not exist" "an exception for a script that does not exist" fuzz "$R"

  R=$T/noselftest; skill "$R" demo; rm "$R/skills/demo/examples/selftest.sh"
  want 2 "the skill has no examples/selftest.sh" "a skill with a script and no self-test" fuzz "$R"

  R=$T/shell; skill "$R" demo; printf '#!/bin/sh\ncat "$1"\n' >"$R/skills/demo/scripts/tool.sh"
  want 2 "skills/demo/scripts/tool.sh: only Python scripts can be tested" "a program that is not Python" fuzz "$R"

  R=$T/redselftest; skill "$R" demo; echo 'exit 1' >>"$R/skills/demo/examples/selftest.sh"
  want 2 "its self-test failed (exit 1)" "a self-test that fails" fuzz "$R"

  R=$T/noinput; skill "$R" demo
  script "$R" demo hello.py 'print("hello")'
  echo 'python3 ../scripts/hello.py' >>"$R/skills/demo/examples/selftest.sh"
  want 2 "hello.py: it reads no file and no standard input" "a script that is run without any input" fuzz "$R"

  R=$T/drift; skill "$R" demo
  script "$R" demo flag.py 'import os, sys; open(sys.argv[1]).read(); sys.exit(0 if os.path.exists(os.environ["FLAG"]) else 3)'
  printf 'FLAG=$(mktemp -d) || exit 2\nexport FLAG\npython3 ../scripts/flag.py good.json; code=$?\nrm -rf "$FLAG"\n[ "$code" -eq 0 ]\n' >>"$R/skills/demo/examples/selftest.sh"
  want 2 "REPLAY DIFFERS  skills/demo/scripts/flag.py" "a call that cannot be repeated faithfully" fuzz "$R"

  # --- exact replay: damage reaches standard input and temporary files outside the skill ---
  R=$T/stdin; skill "$R" demo
  script "$R" demo crash.py 'import json, sys; json.load(sys.stdin)'
  echo 'printf "{}" | python3 ../scripts/crash.py' >>"$R/skills/demo/examples/selftest.sh"
  want 1 "demo/crash.py: .* in stdin" "a script that crashes only on damaged standard input" fuzz "$R"

  R=$T/unread; skill "$R" demo
  script "$R" demo deaf.py 'print("ok")'
  echo 'printf hello | python3 ../scripts/deaf.py' >>"$R/skills/demo/examples/selftest.sh"
  want 2 "demo/scripts/deaf.py: it reads no file and no standard input" "standard input that the script never reads" fuzz "$R"

  R=$T/environment; skill "$R" demo
  script "$R" demo mode.py 'import json, os, sys; f = open(sys.argv[1], "rb").read(); os.environ.get("MODE") and json.loads(f)'
  printf 'python3 ../scripts/mode.py good.json || exit 1\nMODE=1 python3 ../scripts/mode.py good.json\n' >>"$R/skills/demo/examples/selftest.sh"
  want 1 "demo/mode.py: .*Error" "a crash only in a call that differs by an environment variable" fuzz "$R"

  R=$T/outside; skill "$R" demo
  script "$R" demo crash.py 'import json, sys; json.load(open(sys.argv[1], "rb"))'
  printf 'D=$(pwd); G=$(mktemp -d) || exit 2\n(cd "$G" && python3 "$D/../scripts/crash.py" "$D/good.json"); code=$?\nrm -rf "$G"\n[ "$code" -eq 0 ]\n' >>"$R/skills/demo/examples/selftest.sh"
  want 1 "demo/crash.py: .* in examples/good.json" "a call made from a folder outside the skill is repeated too" fuzz "$R"

  R=$T/tempfile; skill "$R" demo
  script "$R" demo crash.py 'import json, sys; json.load(open(sys.argv[1], "rb"))'
  printf 'G=$(mktemp) || exit 2\nprintf "{}" >"$G"\npython3 ../scripts/crash.py "$G"; code=$?\nrm -f "$G"\n[ "$code" -eq 0 ]\n' >>"$R/skills/demo/examples/selftest.sh"
  want 1 "demo/crash.py: .* in temporary file" "a script that crashes only on a damaged temporary file" fuzz "$R"

  R=$T/seekonly; skill "$R" demo
  script "$R" demo seek.py 'import sys; sys.stdin.seek(0, 2); print("ok")'
  printf 'printf hello >f.txt\npython3 ../scripts/seek.py <f.txt\n' >>"$R/skills/demo/examples/selftest.sh"
  want 2 "demo/scripts/seek.py : it repositions its standard input, so whether it reads it cannot be told" "standard input that is only repositioned gives no coverage" fuzz "$R"

  # a script that repositions standard input and then reads it: the input is still damaged, not dropped
  R=$T/seekread; skill "$R" demo
  script "$R" demo seekread.py "$SOUND
sys.stdin.seek(0)
json.load(sys.stdin)"
  printf 'printf "{}" >"$F"\npython3 ../scripts/seekread.py good.json <"$F"; code=$?\nrm -f "$F"\n[ "$code" -eq 0 ]\n' >>"$R/skills/demo/examples/selftest.sh"
  want 1 "demo/seekread.py: .* in stdin" "standard input that is repositioned and then read is damaged too" fuzz "$R"
  R=$T/seeksafe; skill "$R" demo
  script "$R" demo seeksafe.py "$SOUND
sys.stdin.seek(0)
try:
    json.load(sys.stdin)
except (ValueError, RecursionError):
    sys.exit(2)"
  printf 'printf "{}" >"$F"\npython3 ../scripts/seeksafe.py good.json <"$F"; code=$?\nrm -f "$F"\n[ "$code" -eq 0 ]\n' >>"$R/skills/demo/examples/selftest.sh"
  want 2 "demo/scripts/seeksafe.py good.json: it repositions its standard input" "... and the call is reported even when another input covers the script" fuzz "$R"

  R=$T/envfile; skill "$R" demo
  script "$R" demo crash.py 'import json, os; json.load(open(os.environ["CONF"], "rb"))'
  printf 'G=$(mktemp) || exit 2\nprintf "{}" >"$G"\nCONF=$G python3 ../scripts/crash.py; code=$?\nrm -f "$G"\n[ "$code" -eq 0 ]\n' >>"$R/skills/demo/examples/selftest.sh"
  want 1 "demo/crash.py: .* in temporary file" "a temporary file named only in a variable" fuzz "$R"

  # --- inputs outside the skill that only a relative path or the working folder leads to ---
  R=$T/relative; skill "$R" demo
  script "$R" demo crash.py "$SOUND
conf = os.environ.get('CONF', '')
os.path.exists(conf) and json.load(open(conf, 'rb'))"
  printf 'D=$(pwd); G=$(mktemp -d) || exit 2\nmkdir "$G/sub"; printf "{}" >"$G/config.json"\n(cd "$G/sub" && CONF=../config.json python3 "$D/../scripts/crash.py" "$D/good.json"); code=$?\nrm -rf "$G"\n[ "$code" -eq 0 ]\n' >>"$R/skills/demo/examples/selftest.sh"
  want 1 "demo/crash.py: .* in temporary file config.json" "a file outside the skill named by a relative path in a variable" fuzz "$R"

  R=$T/unnamed; skill "$R" demo
  script "$R" demo quiet.py "$SOUND
try:
    os.path.exists('conf.json') and json.load(open('conf.json', 'rb'))
except (ValueError, RecursionError):
    sys.exit(2)"
  printf 'D=$(pwd); G=$(mktemp -d) || exit 2\nprintf "{}" >"$G/conf.json"\n(cd "$G" && python3 "$D/../scripts/quiet.py" "$D/good.json"); code=$?\nrm -rf "$G"\n[ "$code" -eq 0 ]\n' >>"$R/skills/demo/examples/selftest.sh"
  want 2 "NOT RECORDED  skills/demo: scripts/quiet.py read conf.json, a file outside the skill" "a file outside the skill that nothing names is reported, not skipped" fuzz "$R"

  R=$T/ownoutput; skill "$R" demo
  script "$R" demo twice.py 'import json, sys
try:
    doc = json.load(open(sys.argv[1], "rb"))
except (ValueError, RecursionError):
    sys.exit(2)
json.dump(doc, open(sys.argv[2], "w"))
json.load(open(sys.argv[2]))'
  printf 'G=$(mktemp -d) || exit 2\npython3 ../scripts/twice.py good.json "$G/out.json"; code=$?\nrm -rf "$G"\n[ "$code" -eq 0 ]\n' >>"$R/skills/demo/examples/selftest.sh"
  want 0 "2 of 2 scripts covered" "a file the script wrote itself and read back is not taken for an input" fuzz "$R"

  R=$T/unset; skill "$R" demo
  script "$R" demo unset.py 'import json, os, sys; f = open(sys.argv[1], "rb").read(); "FUZZ_TEST_VAR" in os.environ or json.loads(f)'
  echo 'env -u FUZZ_TEST_VAR python3 ../scripts/unset.py good.json' >>"$R/skills/demo/examples/selftest.sh"
  want 1 "demo/unset.py: .*Error" "a crash only in a call with a variable removed" env FUZZ_TEST_VAR=1 python3 "$HERE/fuzz_skills.py" --root "$R" --rounds 30

  R=$T/isolated; skill "$R" demo
  echo 'python3 -I ../scripts/reader.py good.json' >>"$R/skills/demo/examples/selftest.sh"
  want 2 "NOT RECORDED  skills/demo: .*-I ../scripts/reader.py good.json" "a call with python3 -I is reported, not passed over" fuzz "$R"

  # --- Python started in a way that goes round the recorder: reported by reading the self-test ---
  REAL=$(python3 -c 'import sys; print(sys.executable)')
  R=$T/roundabout; skill "$R" demo
  printf '{"bad": false}\n' >"$R/skills/demo/examples/other.json"
  printf '%s -I ../scripts/reader.py other.json\n' "$REAL" >>"$R/skills/demo/examples/selftest.sh"
  want 2 "NOT RECORDED  skills/demo: examples/selftest.sh line .* goes round the recorder" "an isolated call through a path to the interpreter" fuzz "$R"

  # an interpreter path worked out while the self-test runs is not found by reading it; the fixture that
  # only this call reads is what gives it away
  R=$T/computed; skill "$R" demo
  printf '{"bad": false}\n' >"$R/skills/demo/examples/other.json"
  printf '"$(python3 -c "import sys; print(sys.executable)")" -I ../scripts/reader.py other.json\n' >>"$R/skills/demo/examples/selftest.sh"
  want 2 "NOT COVERED  skills/demo/examples/other.json: no repeated call reads this fixture" "a fixture read only by a call that went round the recorder" fuzz "$R"
  mkdir -p "$R/scripts/ci"
  printf 'not-fuzzed skills/demo/examples/other.json -- made up for this test\n' >"$R/scripts/ci/fuzz-exceptions.txt"
  want 0 "EXCEPTION  not-fuzzed skills/demo/examples/other.json" "the same fixture, listed as an exception with a reason" fuzz "$R"
  printf 'not-fuzzed skills/demo/examples/good.json -- made up for this test\n' >"$R/scripts/ci/fuzz-exceptions.txt"
  want 2 "STALE EXCEPTION  skills/demo/examples/good.json is read by a repeated call now" "an exception for a fixture that is read" fuzz "$R"

  R=$T/path; skill "$R" demo
  printf 'PATH=%s:$PATH python3 ../scripts/reader.py good.json\n' "$(dirname "$REAL")" >>"$R/skills/demo/examples/selftest.sh"
  want 2 "NOT RECORDED  skills/demo: examples/selftest.sh line .* sets PATH" "a self-test that changes PATH" fuzz "$R"

  R=$T/shebang; skill "$R" demo
  { printf '#!%s -I\n' "$REAL"; cat "$R/skills/demo/scripts/reader.py"; } >"$T/reader.py"; cp "$T/reader.py" "$R/skills/demo/scripts/reader.py"
  want 2 "NOT RECORDED  skills/demo: scripts/reader.py begins with" "a script whose first line names an interpreter by path" fuzz "$R"

  # --- silent pass: judged by parsing the damaged input, not by words in the output ---
  R=$T/silent; skill "$R" demo
  script "$R" demo swallow.py 'import json, sys
try:
    json.load(open(sys.argv[1], "rb"))
except Exception:
    print("warning: malformed input skipped, cannot read, corrupt")'
  echo 'python3 ../scripts/swallow.py good.json' >>"$R/skills/demo/examples/selftest.sh"
  want 1 "demo/swallow.py: exit 0 on input that cannot be parsed" "exit 0 on unreadable input, with a warning in the output" fuzz "$R"
  mkdir -p "$R/scripts/ci"
  printf 'accepts-unreadable skills/demo/scripts/swallow.py -- made up for this test\n' >"$R/scripts/ci/fuzz-exceptions.txt"
  want 0 "EXCEPTION  accepts-unreadable" "the same script, listed as accepts-unreadable" fuzz "$R"
  printf 'accepts-unreadable skills/demo/scripts/swallow.py input=examples/other.json -- made up for this test\n' >"$R/scripts/ci/fuzz-exceptions.txt"
  want 1 "demo/swallow.py: exit 0 on input that cannot be parsed" "the same exception narrowed to another input" fuzz "$R"

  R=$T/failopen; skill "$R" demo; mkdir -p "$R/scripts/ci"
  printf 'fail-open skills/demo/scripts/reader.py -- made up for this test\n' >"$R/scripts/ci/fuzz-exceptions.txt"
  want 1 "listed as fail-open (must exit 0)" "a fail-open script that refuses unreadable input" fuzz "$R"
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

if [ "$MODE" != fuzz ]; then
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
