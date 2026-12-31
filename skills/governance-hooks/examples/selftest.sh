#!/bin/sh
# Self-test for governance-hooks: blocks, allows, override, hook adapter, drift.
cd "$(dirname "$0")" || exit 2
TMP=$(mktemp -d) || exit 2   # every temporary file of this self-test lives here
trap 'rm -rf "$TMP"' EXIT
G=../scripts/governance_check.py
fail=0
expect() { want=$1; label=$2; shift 2
  "$@" >/dev/null 2>&1; got=$?
  [ "$got" -eq "$want" ] && echo "PASS  $label -> exit $want" || { echo "FAIL  $label (want $want, got $got)"; fail=1; }
}

expect 0 "normal file edit allowed"      python3 "$G" no-touch src/main.py --config zones.json
expect 2 "no-touch zone blocked"         python3 "$G" no-touch config/registry.json --config zones.json
expect 2 "migrations glob blocked"       python3 "$G" no-touch migrations/001_init.sql --config zones.json
expect 2 "secret path read blocked"      python3 "$G" secret-read .env --config zones.json
expect 2 "secret-dumping command"        python3 "$G" secret-cmd "cat .env" --config zones.json
expect 0 "harmless command allowed"      python3 "$G" secret-cmd "ls -la" --config zones.json

GOVERNANCE_OVERRIDE=1 python3 "$G" no-touch config/registry.json --config zones.json >/dev/null 2>&1
[ $? -eq 0 ] && echo "PASS  named override honored -> exit 0" || { echo "FAIL  override"; fail=1; }

# hook adapter: JSON on stdin
printf '{"tool_name":"Edit","tool_input":{"file_path":"config/registry.json"}}' | python3 "$G" hook --config zones.json 2>/dev/null
[ $? -eq 2 ] && echo "PASS  hook blocks protected edit -> exit 2" || { echo "FAIL  hook block"; fail=1; }
printf '{"tool_name":"Edit","tool_input":{"file_path":"src/ok.py"}}' | python3 "$G" hook --config zones.json 2>/dev/null
[ $? -eq 0 ] && echo "PASS  hook allows normal edit -> exit 0" || { echo "FAIL  hook allow"; fail=1; }
printf 'not json' | python3 "$G" hook --config zones.json 2>/dev/null
[ $? -eq 0 ] && echo "PASS  unparseable hook input fails open -> exit 0" || { echo "FAIL  fail-open"; fail=1; }

# drift: snapshot, clean check, mutate, dirty check, restore
python3 "$G" drift-snapshot --config zones.json --lock "$TMP"/gov-demo.lock.json >/dev/null 2>&1 || { echo "FAIL  snapshot"; fail=1; }
expect 0 "drift clean after snapshot"    python3 "$G" drift-check --config zones.json --lock "$TMP"/gov-demo.lock.json
echo '{"setting": 2}' > demo/config/app.json
expect 2 "drift detected after edit"     python3 "$G" drift-check --config zones.json --lock "$TMP"/gov-demo.lock.json
echo '{"setting": 1}' > demo/config/app.json
rm -f "$TMP"/gov-demo.lock.json

# hook adapter: its own failure (a damaged rule, a bug) fails open, because a guard that blocks on its own
# bug wedges every session. A config that is missing or is not a JSON object blocks: without rules nothing
# is guarded, and that must not pass quietly.
EDIT='{"tool_name":"Edit","tool_input":{"file_path":"config/registry.json"}}'
printf 'not a config' > "$TMP/unreadable.json"
printf '[1]' > "$TMP/not-an-object.json"
printf '%s' '{"override_env":"\ud800"}' > "$TMP/bad-value.json"
printf '%s' '{"no_touch":[5]}' > "$TMP/bad-rule.json"
for c in bad-rule; do
  printf '%s' "$EDIT" | python3 "$G" hook --config "$TMP/$c.json" 2>/dev/null
  [ $? -eq 0 ] && echo "PASS  hook fails open on config: $c -> exit 0" || { echo "FAIL  hook must fail open on config: $c"; fail=1; }
done
# a damaged part must not cancel a block that a healthy rule calls for
printf '%s' '{"no_touch":[{"path":"config/registry.json"}],"secret_globs":5}' > "$TMP/bad-other-list.json"
printf '%s' '{"no_touch":[5,{"path":"config/registry.json"}]}' > "$TMP/bad-first-rule.json"
printf '%s' '{"write_tools":["Edit"],"read_tools":7,"no_touch":[{"path":"config/registry.json"}]}' > "$TMP/bad-tools.json"
for c in bad-value bad-other-list bad-first-rule bad-tools; do
  printf '%s' "$EDIT" | python3 "$G" hook --config "$TMP/$c.json" 2>/dev/null
  [ $? -eq 2 ] && echo "PASS  a damaged part does not cancel a block: $c -> exit 2" || { echo "FAIL  block lost: $c"; fail=1; }
  printf '%s' '{"tool_name":"Edit","tool_input":{"file_path":"src/main.py"}}' | python3 "$G" hook --config "$TMP/$c.json" 2>/dev/null
  [ $? -eq 0 ] && echo "PASS  ... and does not block other work: $c -> exit 0" || { echo "FAIL  harmless edit blocked: $c"; fail=1; }
done
for c in unreadable not-an-object no-such-file; do
  printf '%s' "$EDIT" | python3 "$G" hook --config "$TMP/$c.json" 2>/dev/null
  [ $? -eq 2 ] && echo "PASS  hook blocks without a usable config: $c -> exit 2" || { echo "FAIL  hook must block without a usable config: $c"; fail=1; }
done
out=$(printf '%s' "$EDIT" | python3 "$G" hook --config "$TMP/bad-value.json" 2>&1)
[ -n "$out" ] && echo "PASS  failing open is announced on stderr" || { echo "FAIL  hook failed open without a word"; fail=1; }
expect 2 "direct command fails closed on unreadable config" python3 "$G" no-touch src/main.py --config "$TMP/unreadable.json"
expect 2 "direct command fails closed on damaged config"    python3 "$G" no-touch src/main.py --config "$TMP/bad-value.json"

# a rule that cannot be read: a direct command says so and exits 2, but a block by a healthy rule stands;
# the hook warns and goes on
printf '%s' '{"secret_cmd_patterns":["x{999999999999}","printenv"]}' > "$TMP/overflow.json"
printf '%s' '{"secret_cmd_patterns":["("]}' > "$TMP/bad-regex.json"
printf '%s' '{"no_touch":false}' > "$TMP/no-touch-false.json"
printf '%s' '{"no_touch":[{"pth":"config/registry.json"}]}' > "$TMP/no-path.json"
says() { want=$1; text=$2; label=$3; shift 3
  out=$("$@" 2>&1); got=$?
  [ "$got" -eq "$want" ] && echo "$out" | grep -q "$text" && ! echo "$out" | grep -q Traceback \
    && echo "PASS  $label -> exit $want" || { echo "FAIL  $label (want $want and \"$text\", got $got)"; fail=1; }
}
says 2 "BLOCKED"        "a healthy pattern after a damaged one still blocks" python3 "$G" secret-cmd "printenv" --config "$TMP/overflow.json"
says 2 "damaged rules"  "a pattern that overflows is reported"               python3 "$G" secret-cmd "ls" --config "$TMP/overflow.json"
says 2 "damaged rules"  "a pattern that is not valid is reported"            python3 "$G" secret-cmd "ls" --config "$TMP/bad-regex.json"
says 2 "not a list"     "no_touch: false is reported"                        python3 "$G" no-touch src/main.py --config "$TMP/no-touch-false.json"
says 2 "damaged rules"  "a no-touch rule without a path is reported"         python3 "$G" no-touch src/main.py --config "$TMP/no-path.json"
hook() { printf '%s' "$1" | python3 "$G" hook --config "$2"; }
says 0 "damaged part"   "the hook warns about a pattern that is not valid"   hook '{"tool_name":"Bash","tool_input":{"command":"ls"}}' "$TMP/bad-regex.json"
says 0 "damaged part"   "the hook warns about no_touch: false"               hook '{"tool_name":"Edit","tool_input":{"file_path":"src/main.py"}}' "$TMP/no-touch-false.json"

[ $fail -eq 0 ] && echo "SELFTEST OK" || echo "SELFTEST FAILED"
exit $fail
