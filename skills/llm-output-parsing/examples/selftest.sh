#!/bin/sh
# Self-test for llm-output-parsing: clean labeled prose extracts; conflicting
# values are flagged ambiguous (not guessed); missing/out-of-range are caught.
cd "$(dirname "$0")" || exit 2
P=../scripts/parse_output.py
fail=0

python3 "$P" --spec spec.json --output out.clean.txt >/dev/null 2>&1
[ $? -eq 0 ] && echo "PASS  clean labeled output -> exit 0" || { echo "FAIL  clean"; fail=1; }

out=$(python3 "$P" --spec spec.json --output out.ambiguous.txt 2>&1); code=$?
[ $code -eq 1 ] && echo "PASS  ambiguous output -> exit 1" || { echo "FAIL  ambiguous (got $code)"; fail=1; }
echo "$out" | grep -q "verdict: ambiguous (\['approve', 'reject'\])" && echo "PASS  conflicting verdict flagged, not guessed" || { echo "FAIL  ambiguity"; fail=1; }

out=$(python3 "$P" --spec spec.json --output out.problem.txt 2>&1); code=$?
[ $code -eq 1 ] && echo "PASS  problem output -> exit 1" || { echo "FAIL  problem (got $code)"; fail=1; }
echo "$out" | grep -q "verdict: not_found" && echo "PASS  missing verdict caught" || { echo "FAIL  not_found"; fail=1; }
echo "$out" | grep -q "score: invalid (150)" && echo "PASS  out-of-range number caught" || { echo "FAIL  invalid number"; fail=1; }
echo "$out" | grep -q "blocking = False" && echo "PASS  labeled boolean still extracted" || { echo "FAIL  boolean"; fail=1; }

python3 "$P" --spec no-such.json --output out.clean.txt >/dev/null 2>&1
[ $? -eq 2 ] && echo "PASS  missing spec -> exit 2" || { echo "FAIL  input error"; fail=1; }

# --- Half 2: mostly-JSON extract + validate (fixtures under json-validation/) ---
V=../scripts/output_validate.py
JV=json-validation
for f in out.clean.txt out.fenced.txt out.prose.txt out.trailingcomma.txt; do
  python3 "$V" --schema "$JV/out.schema.json" --output "$JV/$f" >/dev/null 2>&1
  [ $? -eq 0 ] && echo "PASS  json $f -> valid (0)" || { echo "FAIL  json $f should be valid"; fail=1; }
done

out=$(python3 "$V" --schema "$JV/out.schema.json" --output "$JV/out.badenum.txt" 2>&1); code=$?
[ $code -eq 1 ] && echo "PASS  json bad enum/bounds -> exit 1" || { echo "FAIL  json badenum (got $code)"; fail=1; }
echo "$out" | grep -q "not in enum" && echo "PASS  json enum violation reported" || { echo "FAIL  json enum detail"; fail=1; }
echo "$out" | grep -q "above maximum" && echo "PASS  json bound violation reported" || { echo "FAIL  json bound detail"; fail=1; }

out=$(python3 "$V" --schema "$JV/out.schema.json" --output "$JV/out.notjson.txt" 2>&1); code=$?
[ $code -eq 1 ] && echo "PASS  json prose (no JSON) -> exit 1" || { echo "FAIL  json notjson (got $code)"; fail=1; }
echo "$out" | grep -q "no JSON found" && echo "PASS  json re-ask cue given" || { echo "FAIL  json notjson detail"; fail=1; }

python3 "$V" --schema no-such.json --output "$JV/out.clean.txt" >/dev/null 2>&1
[ $? -eq 2 ] && echo "PASS  json missing schema -> exit 2" || { echo "FAIL  json input error"; fail=1; }

# The exit code tells the caller whom to blame. Whatever is wrong with the MODEL'S OUTPUT is exit 1
# (re-ask), also when the parser itself gives up: a number too long to read, nesting too deep, bytes
# that are not UTF-8. Exit 2 stays reserved for the caller's own files (schema, spec).
T=$(mktemp -d) || exit 2
trap 'rm -rf "$T"' EXIT
python3 -c "import sys; sys.stdout.write('{\"verdict\": \"approve\", \"score\": ' + '9' * 5000 + '}')" > "$T/huge-number.txt"
python3 -c "import sys; sys.stdout.write('[' * 100000 + ']' * 100000)" > "$T/deep-nesting.txt"
printf '{"verdict": "approve\377\376"}' > "$T/not-utf8.txt"
for f in huge-number deep-nesting not-utf8; do
  python3 "$V" --schema "$JV/out.schema.json" --output "$T/$f.txt" >/dev/null 2>&1; code=$?
  [ $code -eq 1 ] && echo "PASS  json $f in the model's output -> exit 1 (re-ask)" || { echo "FAIL  json $f (got $code, want 1)"; fail=1; }
done
python3 "$P" --spec spec.json --output "$T/not-utf8.txt" >/dev/null 2>&1; code=$?
[ $code -eq 1 ] && echo "PASS  prose not-utf8 in the model's output -> exit 1 (re-ask)" || { echo "FAIL  prose not-utf8 (got $code, want 1)"; fail=1; }
for s in '{"properties": []}' '{"required": "verdict"}' '{"required": [], "properties": {}}' '{"title": "checks nothing"}' \
    '{"properties": {"verdict": "string"}}' '{"properties": {"verdict": {"type": "text"}}}' \
    '{"properties": {"verdict": {"type": ["string"]}}}' '{"properties": {"verdict": {"enum": "approve"}}}' \
    '{"properties": {"verdict": {"type": "string", "minimum": "0"}}}'; do
  printf '%s' "$s" > "$T/odd.schema.json"
  python3 "$V" --schema "$T/odd.schema.json" --output "$JV/out.clean.txt" >/dev/null 2>&1; code=$?
  [ $code -eq 2 ] && echo "PASS  json a schema the check cannot apply: $s -> exit 2" || { echo "FAIL  json schema $s (got $code, want 2)"; fail=1; }
done
printf '{"required": ["action"], "properties": {"note": {"type": "null"}}, "title": "kept"}' > "$T/odd.schema.json"
python3 "$V" --schema "$T/odd.schema.json" --output "$JV/out.clean.txt" >/dev/null 2>&1; code=$?
[ $code -eq 0 ] && echo "PASS  json a schema with a title and a null type still works -> exit 0" || { echo "FAIL  json plain schema refused (got $code, want 0)"; fail=1; }
python3 "$V" --schema "$T/huge-number.txt" --output "$JV/out.clean.txt" >/dev/null 2>&1; code=$?
[ $code -eq 2 ] && echo "PASS  json the same damage in the schema -> exit 2 (caller's input)" || { echo "FAIL  json damaged schema (got $code, want 2)"; fail=1; }

# a number that is nan or infinity passes every comparison: in the model's output it is a problem (1),
# as a bound in the caller's schema it is bad input (2)
for value in NaN 1e999 -Infinity; do
  printf '{"action": "approve", "confidence": %s}' "$value" > "$T/odd-number.txt"
  out=$(python3 "$V" --schema "$JV/out.schema.json" --output "$T/odd-number.txt" 2>&1); code=$?
  [ $code -eq 1 ] && echo "$out" | grep -q "not a finite number" && echo "PASS  json confidence $value in the output -> exit 1" || { echo "FAIL  json confidence $value (got $code, want 1)"; fail=1; }
done
for value in NaN 1e999 '"100"' true; do
  printf '{"properties": {"confidence": {"type": "number", "minimum": 0, "maximum": %s}}}' "$value" > "$T/odd-schema.json"
  python3 "$V" --schema "$T/odd-schema.json" --output "$JV/out.badenum.txt" >/dev/null 2>&1; code=$?
  [ $code -eq 2 ] && echo "PASS  json maximum $value in the schema -> exit 2" || { echo "FAIL  json maximum $value (got $code, want 2)"; fail=1; }
done

[ $fail -eq 0 ] && echo "SELFTEST OK" || echo "SELFTEST FAILED"
exit $fail
