#!/bin/sh
# Self-test for registry-ssot: proves the validator catches wiring drift.
# Expected: good registry exits 0; planted orphan subs / dead-ends / bus drift exit 1.
cd "$(dirname "$0")" || exit 2
TMP=$(mktemp -d) || exit 2   # every temporary file of this self-test lives here
trap 'rm -rf "$TMP"' EXIT
V=../scripts/validate_registry.py
fail=0

python3 "$V" registry.good.json >/dev/null 2>&1
[ $? -eq 0 ] && echo "PASS  consistent registry -> exit 0" || { echo "FAIL  good registry rejected"; fail=1; }

python3 "$V" registry.bad.json >/dev/null 2>&1
[ $? -eq 1 ] && echo "PASS  orphan subs + dead-ends + bus drift -> exit 1" || { echo "FAIL  defects not caught"; fail=1; }

# without a list of agents there is nothing to validate, and that is not "valid"
for r in '{"agents":{}}' '{"agents":null}' '{}'; do
  printf '%s' "$r" > "$TMP/registry.json"
  out=$(python3 "$V" "$TMP/registry.json" 2>&1); code=$?
  [ $code -eq 1 ] && echo "$out" | grep -q "must be a list" && echo "PASS  $r -> exit 1" || { echo "FAIL  $r (got $code)"; fail=1; }
done

[ $fail -eq 0 ] && echo "SELFTEST OK" || echo "SELFTEST FAILED"
exit $fail
