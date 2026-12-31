#!/bin/sh
# Self-test for cross-model-verification: floor, wiring, fail-soft.
cd "$(dirname "$0")" || exit 2
V=../scripts/verify_handoff.py
fail=0

python3 "$V" handoff.good.json --spec handoff-spec.json >/dev/null 2>&1
[ $? -eq 0 ] && echo "PASS  complete hand-off -> exit 0" || { echo "FAIL  good"; fail=1; }

out=$(python3 "$V" handoff.bad.json --spec handoff-spec.json 2>&1); code=$?
[ $code -eq 1 ] && echo "PASS  broken hand-off -> exit 1" || { echo "FAIL  bad (got $code)"; fail=1; }
echo "$out" | grep -q "acceptance_criteria' is empty" && echo "PASS  empty required field caught" || { echo "FAIL  empty field"; fail=1; }
echo "$out" | grep -q "appears in both" && echo "PASS  no-touch/modify contradiction caught" || { echo "FAIL  contradiction"; fail=1; }

out=$(python3 "$V" handoff.good.json --spec handoff-spec.json --upstream blueprint.json --verifier-cmd "python3 fake_verifier.py" 2>&1); code=$?
[ $code -eq 1 ] && echo "$out" | grep -q "cross-model" && echo "PASS  cross-model verifier wired, its gap surfaces -> exit 1" || { echo "FAIL  verifier wiring (got $code)"; fail=1; }

out=$(python3 "$V" handoff.good.json --spec handoff-spec.json --upstream blueprint.json --verifier-cmd "/nonexistent-model-cli" 2>&1); code=$?
[ $code -eq 0 ] && echo "$out" | grep -q "control arm" && echo "PASS  dead verifier fails SOFT -> exit 0 with note" || { echo "FAIL  fail-soft (got $code)"; fail=1; }

# red fixture: fake_verifier_malformed.py — valid JSON of the wrong shape ("gaps" is a number).
# fails because: without a shape check the verdict crashes the checker, and a crash ends the pipeline
# that the verifier is never allowed to end.
out=$(python3 "$V" handoff.good.json --spec handoff-spec.json --upstream blueprint.json --verifier-cmd "python3 fake_verifier_malformed.py" 2>&1); code=$?
[ $code -eq 0 ] && echo "$out" | grep -q "control arm" && echo "PASS  malformed verdict fails SOFT -> exit 0 with note" || { echo "FAIL  malformed verdict (got $code)"; fail=1; }

# an empty or falsy verdict is not "ran and found nothing"
for verdict in '{}' '{"gaps":false,"contradictions":0}'; do
  out=$(python3 "$V" handoff.good.json --spec handoff-spec.json --upstream blueprint.json --verifier-cmd "python3 fake_verifier_malformed.py '$verdict'" 2>&1); code=$?
  [ $code -eq 0 ] && echo "$out" | grep -q "control arm" && echo "PASS  not taken for a clean verdict: $verdict" || { echo "FAIL  taken for a clean verdict: $verdict (got $code)"; fail=1; }
done

python3 "$V" no-such.json --spec handoff-spec.json >/dev/null 2>&1
[ $? -eq 2 ] && echo "PASS  missing input fails loudly -> exit 2" || { echo "FAIL  input error"; fail=1; }

# a verdict inside a list is not the object that was asked for; prose or a code fence around the object is fine
out=$(python3 "$V" handoff.good.json --spec handoff-spec.json --upstream blueprint.json --verifier-cmd "python3 fake_verifier_malformed.py '[{\"gaps\":[],\"contradictions\":[]}]'" 2>&1); code=$?
[ $code -eq 0 ] && echo "$out" | grep -q "control arm" && echo "PASS  a verdict inside a list is refused" || { echo "FAIL  list taken for a verdict (got $code)"; fail=1; }
out=$(python3 "$V" handoff.good.json --spec handoff-spec.json --upstream blueprint.json --verifier-cmd "python3 fake_verifier_malformed.py 'Here [1]: {\"gaps\":[\"g\"],\"contradictions\":[]} Done.'" 2>&1); code=$?
[ $code -eq 1 ] && echo "$out" | grep -q "cross-model" && echo "PASS  a verdict with prose around it is read" || { echo "FAIL  prose around the verdict (got $code)"; fail=1; }

# the verdict is the one JSON object in the answer, whatever else stands around it in a list, and its
# two lists hold text: anything else is no verdict, and the check falls back to the floor
soft() { # soft <label> <verdict text>
  out=$(python3 "$V" handoff.good.json --spec handoff-spec.json --upstream blueprint.json --verifier-cmd "python3 fake_verifier_malformed.py '$2'" 2>&1); code=$?
  [ $code -eq 0 ] && echo "$out" | grep -q "control arm" && echo "PASS  $1 is no verdict -> floor, exit 0" || { echo "FAIL  $1 taken for a verdict (got $code)"; fail=1; }
}
soft "an object between other items of a list" '[0,{"gaps":["x"],"contradictions":[]},0]'
soft "an object inside a list that is cut off" '[0,{"gaps":["x"],"contradictions":[]},'
soft "two objects"                             '{"gaps":[],"contradictions":[]} {"gaps":["x"],"contradictions":[]}'
soft "a gap that is not text"                  '{"gaps":[null],"contradictions":[]}'
soft "a verdict that gives a key twice"        '{"gaps":["x"],"gaps":[],"contradictions":[]}'
soft "a verdict that is cut off"               '{"gaps":["x"],"contradictions":[]'

[ $fail -eq 0 ] && echo "SELFTEST OK" || echo "SELFTEST FAILED"
exit $fail
