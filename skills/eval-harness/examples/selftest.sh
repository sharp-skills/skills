#!/bin/sh
# Self-test for eval-harness: exit codes, one golden per rubric dimension,
# and baseline regression detection. Stdlib only, no network.
cd "$(dirname "$0")" || exit 2
TMP=$(mktemp -d) || exit 2   # every temporary file of this self-test lives here
trap 'rm -rf "$TMP"' EXIT
E=../scripts/eval_run.py
fail=0
expect() { # expect <exit_code> <label> <args...>
  want=$1; label=$2; shift 2
  python3 "$E" "$@" >/dev/null 2>&1
  got=$?
  [ "$got" -eq "$want" ] && echo "PASS  $label -> exit $want" || { echo "FAIL  $label (want $want, got $got)"; fail=1; }
}

# exit-code paths
expect 0 "healthy trace"                  --traces-dir traces demo-run-001
expect 1 "error status + missing fields"  --traces-dir traces weak-run
expect 2 "malformed JSONL"                --traces-dir traces broken-run

# goldens: one per rubric dimension
expect 1 "confidence below threshold"     --traces-dir traces golden-low-confidence
expect 1 "blocking alert label"           --traces-dir traces golden-alert-label
expect 1 "no scorable events"             --traces-dir traces golden-no-scorable
expect 0 "contract trace, default rubric" --traces-dir traces golden-contract
expect 1 "contract trace, strict rubric"  --traces-dir traces golden-contract --rubric rubric-contract.json

# baseline regression gate
expect 0 "healthy vs own baseline"        --traces-dir traces demo-run-001 --baseline baseline-demo.json
expect 1 "weak vs healthy baseline"       --traces-dir traces weak-run --baseline baseline-demo.json
expect 2 "missing baseline fails loudly"  --traces-dir traces demo-run-001 --baseline no-such-baseline.json

# --- grounding audit (fixtures under grounding/) ---
G=../scripts/grounding_check.py
python3 "$G" --output grounding/output.good.json --context grounding/context.json >/dev/null 2>&1
[ $? -eq 0 ] && echo "PASS  grounded output -> exit 0" || { echo "FAIL  grounding good"; fail=1; }

out=$(python3 "$G" --output grounding/output.bad.json --context grounding/context.json 2>&1); code=$?
[ $code -eq 1 ] && echo "PASS  hallucinated output -> exit 1" || { echo "FAIL  grounding bad (got $code)"; fail=1; }
echo "$out" | grep -q "b1: no citation" && echo "PASS  uncited claim caught" || { echo "FAIL  grounding uncited"; fail=1; }
echo "$out" | grep -q "b2:.*doesn't substantiate" && echo "PASS  mis-citation caught" || { echo "FAIL  grounding mis-cite"; fail=1; }
echo "$out" | grep -q "b3: cites source(s) \['s9'\].*fabricated" && echo "PASS  fabricated reference caught" || { echo "FAIL  grounding fabricated"; fail=1; }

python3 "$G" --output grounding/output.good.json --context no-such.json >/dev/null 2>&1
[ $? -eq 2 ] && echo "PASS  grounding missing context -> exit 2" || { echo "FAIL  grounding input error"; fail=1; }

# --- judge seam (--judge-cmd): a real verifier CLI, advisory, fails soft ---
# stub path unchanged: --judge with no cmd stays None
out=$(python3 "$E" --traces-dir traces demo-run-001 --judge 2>&1)
echo "$out" | grep -q "JUDGE_UNAVAILABLE" && echo "PASS  --judge stub still reports unavailable" || { echo "FAIL  judge stub"; fail=1; }

# real cmd: verdict is printed AND the structural exit code is unchanged
out=$(python3 "$E" --traces-dir traces demo-run-001 --judge-cmd "python3 fake_judge.py" 2>&1); code=$?
echo "$out" | grep -q '"label": "warn"' && echo "PASS  --judge-cmd verdict surfaced" || { echo "FAIL  judge verdict"; fail=1; }
[ "$code" -eq 0 ] && echo "PASS  judge is advisory: structural exit unchanged (0)" || { echo "FAIL  judge changed exit ($code)"; fail=1; }

# dead judge cmd fails soft — structural result still stands
python3 "$E" --traces-dir traces demo-run-001 --judge-cmd "/nonexistent-judge-bin" >/dev/null 2>&1
[ $? -eq 0 ] && echo "PASS  dead --judge-cmd fails soft -> exit 0" || { echo "FAIL  judge fail-soft"; fail=1; }

# --- entailment seam (--entailment-cmd): last-mile check on survivors, advisory ---
out=$(python3 "$G" --output grounding/output.good.json --context grounding/context.json --entailment-cmd "python3 fake_entailer.py" 2>&1); code=$?
echo "$out" | grep -q "does NOT fully entail.*ADVISORY" && echo "PASS  entailment surfaces the mis-entailment overlap can't catch" || { echo "FAIL  entailment advisory"; fail=1; }
[ "$code" -eq 0 ] && echo "PASS  entailment is advisory: grounded exit unchanged (0)" || { echo "FAIL  entailment changed exit ($code)"; fail=1; }

# dead entailer fails soft; a structural violation still gates regardless
python3 "$G" --output grounding/output.good.json --context grounding/context.json --entailment-cmd "/nonexistent" >/dev/null 2>&1
[ $? -eq 0 ] && echo "PASS  dead --entailment-cmd fails soft -> exit 0" || { echo "FAIL  entailment fail-soft"; fail=1; }
python3 "$G" --output grounding/output.bad.json --context grounding/context.json --entailment-cmd "python3 fake_entailer.py" >/dev/null 2>&1
[ $? -eq 1 ] && echo "PASS  structural gate still fires under entailment layer -> exit 1" || { echo "FAIL  structural gate under entailment"; fail=1; }

# an answer inside a list is not the object that was asked for: both seams treat it as no answer
out=$(python3 "$E" --traces-dir traces demo-run-001 --judge-cmd "python3 -c 'print(\"[{\\\"label\\\": \\\"warn\\\"}]\")'" 2>&1); code=$?
[ $code -eq 0 ] && ! echo "$out" | grep -q '"label": "warn"' && echo "PASS  a judge verdict inside a list is not used" || { echo "FAIL  list taken for a judge verdict (got $code)"; fail=1; }
out=$(python3 "$G" --output grounding/output.good.json --context grounding/context.json --entailment-cmd "python3 -c 'print(\"[{\\\"entails\\\": \\\"no\\\"}]\")'" 2>&1); code=$?
[ $code -eq 0 ] && echo "$out" | grep -q "control arm" && echo "PASS  an entailment verdict inside a list is not used" || { echo "FAIL  list taken for an entailment verdict (got $code)"; fail=1; }

# a helper's answer is the one JSON object in its output, with the verdict that was asked for. Anything
# else is no answer: the seam says "unavailable", it never reports a check that did not happen
says() { printf '%s' "$1" > "$TMP/answer.txt"; }   # the helper below prints this text
entail() { # entail <label> <ran|unavailable>
  out=$(python3 "$G" --output grounding/output.good.json --context grounding/context.json --entailment-cmd "cat $TMP/answer.txt" 2>&1); code=$?
  case $2 in ran) want="entailment verifier ran on" ;; *) want="control arm" ;; esac
  [ $code -eq 0 ] && echo "$out" | grep -q "$want" && echo "PASS  entailment: $1 -> $2" || { echo "FAIL  entailment: $1 (got $code)"; fail=1; }
}
says '{}';                              entail "an empty object" unavailable
says '{"entails": "maybe"}';            entail "a verdict that is not yes, no or partial" unavailable
says '{"entails": true}';               entail "a verdict that is not text" unavailable
says '[0, {"entails": "no"}, 0]';       entail "an object between other items of a list" unavailable
says '{"entails": "no"} {"entails": "yes"}'; entail "two objects" unavailable
says 'Verdict [1]: {"entails": "Yes", "evidence": "s1"} as asked.'; entail "one object with prose around it" ran
judge() { # judge <label> <used|unavailable>
  out=$(python3 "$E" --traces-dir traces demo-run-001 --judge-cmd "cat $TMP/answer.txt" 2>&1); code=$?
  case $2 in used) want='"label": "warn"' ;; *) want="JUDGE_UNAVAILABLE" ;; esac
  [ $code -eq 0 ] && echo "$out" | grep -q "$want" && echo "PASS  judge: $1 -> $2" || { echo "FAIL  judge: $1 (got $code)"; fail=1; }
}
says '[0, {"score": 50, "label": "warn"}, 0]';  judge "an object between other items of a list" unavailable
says '{"label": "warn"}';                       judge "a verdict without a score" unavailable
says '{"score": NaN, "label": "warn"}';         judge "a score that is not a number" unavailable
says '{"score": 50, "label": "great"}';         judge "a label that is not pass, warn or fail" unavailable
says '{"score": 50, "label": "warn", "findings": "none"}'; judge "findings that are not a list" unavailable
says '```json
{"score": 50, "label": "warn", "findings": []}
```';                                           judge "one object in a code fence" used

# a threshold that is not a real number in range is bad input (2): compared with nan every score passes
for value in nan inf -inf -1 101; do
  expect 2 "--min-score $value is refused"   --traces-dir traces demo-run-001 --min-score=$value
done
expect 2 "--max-drop nan is refused"         --traces-dir traces demo-run-001 --baseline baseline-demo.json --max-drop nan
expect 1 "weak run, a real threshold"        --traces-dir traces weak-run --min-score 0
printf '{"min_score": NaN}' > "$TMP/rubric-nan.json"
printf '{"min_score": "80"}' > "$TMP/rubric-text.json"
printf '{"confidence": {"threshold": NaN}}' > "$TMP/rubric-conf.json"
for r in rubric-nan rubric-text rubric-conf; do
  expect 2 "a rubric number that is not one: $r" --traces-dir traces demo-run-001 --rubric "$TMP/$r.json"
done
# ... and so is any other rubric setting of the wrong type: read as text or dropped for a default, it
# would switch a part of the gate off (here: the error status of weak-run would no longer block)
printf '{"blocking_statuses": "error"}' > "$TMP/rubric-statuses.json"
printf '{"required_event_fields": {"agent": "strng"}}' > "$TMP/rubric-type.json"
printf '{"required_event_fields": ["agent"]}' > "$TMP/rubric-fields.json"
printf '{"alerts": ["error"]}' > "$TMP/rubric-alerts.json"
printf '{"confidence": {"required": "no"}}' > "$TMP/rubric-flag.json"
printf '{"weights": {"shap": 0}}' > "$TMP/rubric-weight.json"
for r in rubric-statuses rubric-type rubric-fields rubric-alerts rubric-flag rubric-weight; do
  expect 2 "a rubric setting of the wrong type: $r" --traces-dir traces weak-run --rubric "$TMP/$r.json"
done
sed 's/"overall": 100.0/"overall": NaN/' baseline-demo.json > "$TMP/baseline-nan.json"
expect 2 "a baseline score that is not a number" --traces-dir traces weak-run --baseline "$TMP/baseline-nan.json"
for value in nan 2 -1; do
  python3 "$G" --output grounding/output.bad.json --context grounding/context.json --min-support=$value >/dev/null 2>&1
  [ $? -eq 2 ] && echo "PASS  --min-support $value is refused -> exit 2" || { echo "FAIL  --min-support $value"; fail=1; }
done

[ $fail -eq 0 ] && echo "SELFTEST OK" || echo "SELFTEST FAILED"
exit $fail
