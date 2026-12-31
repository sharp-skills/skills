#!/bin/sh
# Self-test for task-triage: routing, force rules, safe default, anti-stall.
cd "$(dirname "$0")" || exit 2
TMP=$(mktemp -d) || exit 2   # every temporary file of this self-test lives here
trap 'rm -rf "$TMP"' EXIT
T=../scripts/triage.py
fail=0

out=$(python3 "$T" "write a blog post about our launch" --config triage-config.json --check-registry registry.json 2>/dev/null)
echo "$out" | grep -q '"template": "content"' && echo "$out" | grep -q '"n_agents": 3' \
  && echo "PASS  content goal -> short route, 3 agents, terminal reachable" \
  || { echo "FAIL  content route"; fail=1; }

out=$(python3 "$T" "add a billing endpoint with stripe" --config triage-config.json 2>/dev/null)
echo "$out" | grep -q '"legal"' && echo "PASS  billing goal -> legal group FORCED in" \
  || { echo "FAIL  force rule"; fail=1; }

out=$(python3 "$T" "сделай что-нибудь странное" --config triage-config.json 2>/dev/null)
echo "$out" | grep -q '"template": "full"' && echo "PASS  unknown goal -> full crew (safe default)" \
  || { echo "FAIL  safe default"; fail=1; }

out=$(python3 "$T" "оплата картой и персональные данные" --config triage-config.json 2>/dev/null)
echo "$out" | grep -q '"legal"' && echo "PASS  bilingual force rule (RU payments -> legal)" \
  || { echo "FAIL  bilingual rule"; fail=1; }

python3 "$T" "write a blog post" --config triage-config.stall.json --check-registry registry.json >/dev/null 2>&1
[ $? -eq 2 ] && echo "PASS  severed spine detected as stall -> exit 2" || { echo "FAIL  stall check"; fail=1; }

python3 "$T" "anything" --config triage-config.json --llm-cmd /nonexistent-classifier >/dev/null 2>&1
[ $? -eq 0 ] && echo "PASS  dead classifier fails soft to rules -> exit 0" || { echo "FAIL  fail-soft"; fail=1; }

# red fixture: fake_classifier_malformed.py — a real template name, but "extra_groups" is a number.
# fails because: without a shape check the answer crashes the resolver, and exit 2 here means
# "config error" — the caller would go looking for a mistake in a config that is fine.
out=$(python3 "$T" "anything" --config triage-config.json --llm-cmd "python3 fake_classifier_malformed.py" 2>/dev/null); code=$?
[ $code -eq 0 ] && echo "$out" | grep -q '"source": "rules"' && echo "PASS  malformed classifier answer fails soft to rules -> exit 0" || { echo "FAIL  malformed classifier (got $code)"; fail=1; }
out=$(python3 "$T" "anything" --config triage-config.json --llm-cmd "python3 fake_classifier_malformed.py 0" 2>/dev/null); code=$?
[ $code -eq 0 ] && echo "$out" | grep -q '"source": "rules"' && echo "PASS  zero is not taken for an empty list -> exit 0" || { echo "FAIL  zero taken for a list (got $code)"; fail=1; }

out=$(python3 "$T" "anything" --config triage-config.json --llm-cmd "python3 -c 'print(\"[{\\\"template\\\": \\\"content\\\"}]\")'" 2>/dev/null); code=$?
[ $code -eq 0 ] && echo "$out" | grep -q '"source": "rules"' && echo "PASS  a classifier answer inside a list fails soft to rules" || { echo "FAIL  list taken for an answer (got $code)"; fail=1; }
out=$(python3 "$T" "anything" --config triage-config.json --llm-cmd "python3 -c 'print(\"{\\\"template\\\": \\\"content\\\"}\")'" 2>/dev/null); code=$?
[ $code -eq 0 ] && echo "$out" | grep -q '"source": "llm"' && echo "PASS  the same answer without the list is used" || { echo "FAIL  plain answer (got $code)"; fail=1; }

# a rule that cannot be read is a config error (exit 2), whichever route the goal takes: skipped in
# silence, a damaged force rule would leave the legal group out
broken() { # broken <label> <python statement changing c>
  python3 -c 'import json, sys; c = json.load(open("triage-config.json", encoding="utf-8")); exec(sys.argv[1]); json.dump(c, open(sys.argv[2], "w"))' "$2" "$TMP/broken.json"
  out=$(python3 "$T" "write a blog post" --config "$TMP/broken.json" 2>&1); code=$?
  [ $code -eq 2 ] && ! echo "$out" | grep -q Traceback && echo "PASS  $1 -> exit 2" || { echo "FAIL  $1 (got $code)"; fail=1; }
}
broken "an extras pattern that is not valid"    'c["short_routes"]["content"]["extras"]["creative"] = "("'
broken "an extras pattern that overflows"       'c["short_routes"]["content"]["extras"]["creative"] = "x{999999999999}"'
broken "a force rule that is not valid"         'c["force_rules"][0][1] = "("'
broken "force_rules: false"                     'c["force_rules"] = False'
broken "a keyword pattern that is not valid"    'c["template_keywords"][-1][1] = "("'

[ $fail -eq 0 ] && echo "SELFTEST OK" || echo "SELFTEST FAILED"
exit $fail
