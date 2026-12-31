#!/bin/bash
# Self-test for the trademark-screening scripts.
# Each check runs a script on a good input (must pass) and a bad one (must fail).
# Usage: bash examples/selftest.sh        Exit 0 = all checks behaved as expected.
set -u
export PYTHONDONTWRITEBYTECODE=1
HERE="$(cd "$(dirname "$0")" && pwd)"
# SKILL_ROOT points the same checks at another copy of the skill (used to show that a check
# added for a finding fails on the version that had the fault). Example inputs stay here.
ROOT="${SKILL_ROOT:-$HERE/..}"
S="$ROOT/scripts"
PY="${PYTHON:-python3}"
# Without a temp folder of its own the test stops: an empty $TMP would send its files to "/".
TMP="$(mktemp -d "${TMPDIR:-/tmp}/tm-selftest.XXXXXX")" || { echo "selftest: cannot create a temp folder (TMPDIR=${TMPDIR:-/tmp})"; exit 2; }
[ -n "$TMP" ] && [ -d "$TMP" ] || { echo "selftest: no temp folder"; exit 2; }
trap 'rm -rf "$TMP"' EXIT
pass=0; fail=0; skip=0

expect() { # expect <wanted exit code> <label> <command...>
  local want="$1" label="$2"; shift 2
  "$@" >"$TMP/out.txt" 2>&1; local got=$?
  if [ "$got" = "$want" ]; then pass=$((pass+1)); echo "ok    $label (exit $got)"
  else fail=$((fail+1)); echo "WRONG $label: wanted exit $want, got $got"; sed 's/^/        /' "$TMP/out.txt" | head -8; fi
}
within() { # within <seconds> <command...> : exit 124 if it does not finish in time
  "$PY" -c 'import subprocess, sys
try:
    sys.exit(subprocess.run(sys.argv[2:], timeout=float(sys.argv[1])).returncode)
except subprocess.TimeoutExpired:
    sys.exit(124)' "$@"
}
same() { cmp -s "$1" "$2"; }   # same <file> <file>
# Paths reach the commands below as arguments, never pasted into a shell string: a folder name with a
# quote or a semicolon in it must not change what runs.
count_le() { [ "$(grep -c -- "$2" "$1")" -le "$3" ]; }             # count_le <file> <pattern> <n>
count_is() { [ "$(grep -cE -- "$2" "$1")" = "$3" ]; }              # count_is <file> <pattern> <n>
row_has() { grep -- "$2" "$1" | grep -q -- "$3"; }                 # row_has <file> <row pattern> <text>
first_is() { grep -n -- "$2" "$1" | head -1 | grep -q -- "$3"; }   # first_is <file> <pattern> <text>
before() { [ "$(grep -n -- "$2" "$1" | head -1 | cut -d: -f1)" -lt "$(grep -n -- "$3" "$1" | head -1 | cut -d: -f1)" ]; }
lacks() { # lacks <label> <text> : last output must NOT contain text (expect ... grep on out.txt would
  # empty the file before reading it and always pass)
  if grep -q -- "$2" "$TMP/out.txt"; then fail=$((fail+1)); echo "WRONG $1: output has '$2'"
  else pass=$((pass+1)); echo "ok    $1"; fi
}
has() { # has <label> <text> : last output must contain text
  if grep -qF -- "$2" "$TMP/out.txt"; then pass=$((pass+1)); echo "ok    $1"
  else fail=$((fail+1)); echo "WRONG $1: output lacks '$2'"; fi
}

echo "== variants.py"
expect 0 "good: builds queries for a two-word name" "$PY" "$S/variants.py" "Bright Harbour" --classes 9 42 --countries uk us --log "$TMP/log.csv"
has "      query uses the official field tags" 'CM:"bright harbour" AND LD:true'
has "      own market comes first: app store for that country" "itunes.apple.com/search?term=bright+harbour&country=gb&entity=software"
has "      and Google Play for that country" "gl=GB"
has "      and the company register" "find-and-update.company-information.service.gov.uk"
has "      says nothing was searched" "Nothing was searched"
has "      warns about countries the skill did not research" "not researched by this skill"
has "      tells the agent to run variants itself" "Variants to RUN yourself"
has "      and to try a second route on a tool failure" "try once more with the page-fetch tool"
cp "$TMP/out.txt" "$TMP/plan.txt"
expect 0 "      first block is the own-market one, registers second" first_is "$TMP/plan.txt" 'FIRST\|THEN the registers' FIRST
expect 0 "      at most ten US register queries, plus the dead-mark one" count_le "$TMP/plan.txt" 'LD:\|DS:' 11
expect 0 "      log rows start as 'not run'" grep -q "not run" "$TMP/log.csv"
expect 2 "bad:  name with no letters is refused" "$PY" "$S/variants.py" "!!!"
expect 2 "bad:  class 46 does not exist" "$PY" "$S/variants.py" "Acme" --classes 46
expect 2 "bad:  will not overwrite an existing log" "$PY" "$S/variants.py" "Acme" --log "$TMP/log.csv"
expect 0 "good: sound-alike pattern and per-country list" "$PY" "$S/variants.py" "Kwikfix" --countries us uk eu
has "      vowels opened" "CM:kw*kf*x AND LD:true"
has "      UK register named" "https://www.gov.uk/search-for-trademark"
expect 0 "good: no country named, no country's register battery is printed" "$PY" "$S/variants.py" "Kwikfix"
lacks "      no US queries for a market nobody named" "tmsearch.uspto.gov"

echo "== variants.py --check (the log must not claim what nobody saw)"
expect 0 "good: untouched log passes and says nothing was searched" "$PY" "$S/variants.py" --check "$TMP/log.csv"
has "      scope line" "No register was searched"
"$PY" - "$TMP/log.csv" "$TMP" <<'PYEOF'
import csv, sys
rows = list(csv.reader(open(sys.argv[1], encoding="utf-8")))
good = [r[:] for r in rows]
good[1][0], good[1][4], good[1][5], good[1][6] = "2026-12-27", "12", "5", "run"
good[2][6], good[2][7] = "failed", "site timed out"
bad = [r[:] for r in good]
bad[2][4] = "0"                       # a failed search with total 0: reads as "nothing found"
worse = [r[:] for r in good]
worse[3][6] = "run"                   # claims a run but no count was seen
for name, data in (("good", good), ("bad", bad), ("worse", worse)):
    csv.writer(open("%s/log-%s.csv" % (sys.argv[2], name), "w", encoding="utf-8", newline="")).writerows(data)
PYEOF
expect 0 "good: one run with counts, one failed with blank counts" "$PY" "$S/variants.py" --check "$TMP/log-good.csv"
has "      scope line counts what was opened" "1 run, 12 results returned, 5 opened"
expect 1 "red:  failed search recorded with total 0" "$PY" "$S/variants.py" --check "$TMP/log-bad.csv"
has "      says to leave it blank" "Leave them BLANK"
expect 1 "red:  'run' without a result count" "$PY" "$S/variants.py" --check "$TMP/log-worse.csv"
has "      says the status is 'failed' then" "the status is 'failed'"
expect 2 "bad:  a file that is not a log" "$PY" "$S/variants.py" --check "$HERE/fuzz.py"

echo "== variants.py: the exact-name places, by kind (v2.1, v2.2)"
expect 0 "good: software, two words, UK: plan and ledger" "$PY" "$S/variants.py" "Bright Harbour" --kind software --what "invoicing app" --countries uk --ledger "$TMP/ledger.txt"
has "      GitHub accounts, both spellings in one query" "api.github.com/search/users?q=brightharbour+OR+%22bright+harbour%22"
has "      GitHub repositories" "api.github.com/search/repositories?q=brightharbour+OR+bright-harbour+in:name"
has "      npm, asked by exact name" "registry.npmjs.org/bright-harbour/latest"
has "      PyPI" "pypi.org/pypi/bright-harbour/json"
has "      indie store" "https://brightharbour.gumroad.com"
has "      App Store" "itunes.apple.com/search?term=bright+harbour&country=gb"
has "      1: first web query is the quoted name alone, capitals kept" '[ 1] web search, the name alone     "Bright Harbour"'
has "      1: the same query a second time" 'a second time (results differ between calls) "Bright Harbour"'
has "      1: the other spelling as its own quoted query" '[ 3] web search, other spelling     "BrightHarbour"'
has "      1: name + what it is comes fourth" '[ 4] web search, name + what it is  "Bright Harbour" invoicing app'
has "      1: variant queries quoted, alone, capitalised" '"Brightharbor"'
has "      2: the plan says the request is the consent" "Asking for this check is the consent to look the name up"
has "      3: page-fetch or browser tool, never curl" "NEVER curl, wget or a script"
has "      6: exact-name page on a site not in the plan is found" "also on a site not listed here"
has "      7: ready lines for 'Not checked'" "- Product Hunt: https://www.producthunt.com/search?q=bright+harbour (for the person to open"
has "      domain lookup" "rdap.verisign.com/com/v1/domain/brightharbour.com"
has "      says what 'none' looks like" "none = HTTP 404: no such package"
has "      sites that refuse are for the person" "producthunt.com/search?q=bright+harbour"
cp "$TMP/out.txt" "$TMP/plan2.txt"
expect 1 "      1: no OR-joined query" grep -q '" OR "' "$TMP/plan2.txt"
expect 1 "      1: no lowercased quoted web query" grep -q 'web search.*"bright harbour"' "$TMP/plan2.txt"
expect 0 "      7: at most 12 addresses to open, web searches apart" count_le "$TMP/ledger.txt" '^? | [^|]* | http' 12
expect 0 "good: 1: a name typed in lowercase is searched with a capital" "$PY" "$S/variants.py" "kwikfix" --kind software --countries uk
has "      capitalised" '[ 1] web search, the name alone     "Kwikfix"'
expect 0 "      register syntax stays lowercase" "$PY" "$S/variants.py" "Kwikfix" --countries us
has "      lowercase term after the tag" "CM:kw*kf*x AND LD:true"
expect 0 "good: 5: --classes accepts commas" "$PY" "$S/variants.py" "Kwikfix" --classes 9,42 --countries us
has "      both classes used" "IC:(009 042)"
expect 0 "good: 5: commas and spaces mixed" "$PY" "$S/variants.py" "Kwikfix" --classes "9, 42" 35 --countries us
has "      three classes" "CC:009 OR CC:042 OR CC:035"
expect 2 "bad:  5: a class that is not a number" "$PY" "$S/variants.py" "Kwikfix" --classes nine
expect 0 "      at most 15 lines to do, web searches included" count_le "$TMP/ledger.txt" '^? | ' 15
expect 0 "      refusing sites start as 'not checked' with the reason" grep -q "^not checked | Product Hunt | .* | for the person to open" "$TMP/ledger.txt"
expect 2 "bad:  will not overwrite an existing ledger" "$PY" "$S/variants.py" "Bright Harbour" --kind software --ledger "$TMP/ledger.txt"
expect 0 "good: a name typed in one piece with capitals is searched both ways" "$PY" "$S/variants.py" "BrightHarbour" --kind software --countries uk
has "      as written first" '[ 1] web search, the name alone     "BrightHarbour"'
has "      two words second" 'web search, other spelling     "Bright Harbour"'
has "      GitHub query carries both" "q=brightharbour+OR+%22bright+harbour%22"
expect 0 "good: goods" "$PY" "$S/variants.py" "Bright Harbour" --kind goods --countries uk
has "      shop on Shopify" "https://brightharbour.myshopify.com"
has "      Etsy is for the person" "etsy.com/search/shops"
lacks "      no app-store fetch for goods" "itunes.apple.com"
expect 0 "good: local service" "$PY" "$S/variants.py" "Bright Harbour" --kind local --countries uk
has "      map of named places, UK only" "nominatim.openstreetmap.org/search?q=bright+harbour&countrycodes=gb"
expect 0 "good: media" "$PY" "$S/variants.py" "Bright Harbour" --kind media --countries uk
has "      Steam" "store.steampowered.com/api/storesearch/?term=bright+harbour&cc=gb"
has "      itch.io creator page" "https://brightharbour.itch.io"
has "      podcasts" "media=podcast"
expect 0 "good: words in --what add a marketplace" "$PY" "$S/variants.py" "Acme" --kind software --what "VS Code extension"
has "      Open VSX" "open-vsx.org/api/-/search?query=acme"
expect 0 "good: kind guessed from --what" "$PY" "$S/variants.py" "Acme" --what "a podcast about tea"
has "      media" "(kind: media)"
expect 2 "bad:  unknown kind" "$PY" "$S/variants.py" "Acme" --kind banana
expect 1 "scripts stay offline: no network module in variants.py or places.py" grep -qE "urllib\.request|import socket|http\.client|import requests|subprocess" "$S/variants.py" "$S/places.py"

echo "== variants.py --verify (ledger against the finished report)"
L="$TMP/ledger.txt"
expect 1 "red:  untouched ledger: places with no outcome" "$PY" "$S/variants.py" --verify "$L"
has "      says what to do now" "have no outcome. Do them now"
"$PY" - "$L" "$TMP" <<'PYEOF2'
import sys
src, tmp = sys.argv[1], sys.argv[2]
lines = open(src, encoding="utf-8").read().splitlines()
def build(found_seen="Bright Harbour Invoices by Example Ltd, https://github.com/brightharbour", drop=False, blank_nc=False, mode=""):
    out = []
    for l in lines:
        if l.startswith("? | "):
            _, place, addr, _ = l.split(" | ", 3)
            if mode == "empty" and not place.startswith("web search"):
                l = "not checked | %s | %s | curl: could not resolve host" % (place, addr)
            elif mode == "noweb" and place.startswith("web search"):
                l = "not checked | %s | %s | not run: unreleased name, asked first" % (place, addr)
            elif place == "GitHub accounts":
                l = "found | %s | %s | %s" % (place, addr, found_seen)
            elif place == "Gumroad shop":
                if drop:
                    continue
                l = "not checked | %s | %s | %s" % (place, addr, "" if blank_nc else "timed out twice")
            else:
                l = "none | %s | %s | read, nothing bears the name" % (place, addr)
        out.append(l)
    return "\n".join(out) + "\n"
open(tmp + "/led-good.txt", "w", encoding="utf-8").write(build())
open(tmp + "/led-empty.txt", "w", encoding="utf-8").write(build(mode="empty"))
open(tmp + "/led-noweb.txt", "w", encoding="utf-8").write(build(mode="noweb"))
allnc = "\n".join(("not checked | " + l.split(" | ", 1)[1] + "no tool") if l.startswith("? | ") else l for l in lines) + "\n"
open(tmp + "/led-notools.txt", "w", encoding="utf-8").write(allnc + "no tools | - | - | this session has no web search and no page fetch\n")
open(tmp + "/led-allnc.txt", "w", encoding="utf-8").write(allnc)
open(tmp + "/led-deleted.txt", "w", encoding="utf-8").write(build(drop=True))
open(tmp + "/led-noreason.txt", "w", encoding="utf-8").write(build(blank_nc=True))
open(tmp + "/led-allnone.txt", "w", encoding="utf-8").write(build().replace("found | GitHub accounts", "none | GitHub accounts"))
nolink = build(found_seen="an account called brightharbour")
nolink = nolink.replace("found | GitHub accounts | https://api.github.com/search/users?q=brightharbour+OR+%22bright+harbour%22&per_page=10",
                        "found | a blog post | seen in a web result")
open(tmp + "/led-nolink.txt", "w", encoding="utf-8").write(nolink)
head = "# Bright Harbour: trade mark screening, UK, 2026-12-28\n\n"
nc = ("## 4. Not checked\n\nGumroad (https://brightharbour.gumroad.com): timed out twice. For you to open: Product Hunt "
      "(producthunt.com), LinkedIn company pages (linkedin.com): "
      "these sites refuse automated reading.\n")
row = "| Bright Harbour Invoices | GitHub account | - | Example Ltd | - | invoicing code | https://github.com/brightharbour | opened | Low |\n"
good = (head + "**Proceed with care.** One code account carries the exact name; none in the results read at 13 places, 3 not checked.\n\n"
        "## 1. What was found\n\n" + row + "\n## 2. Use without registration, and domains\n\n"
        "Exact name: found at 1 place · none in the results read at 13 · not checked 3.\n"
        "No company of this name at Companies House.\n\n" + nc +
        "\n## 5. Risk, next steps, costs\n\nA search cannot prove there is no conflict. Screening, not legal advice.\n")
open(tmp + "/rep-good.md", "w", encoding="utf-8").write(good)
open(tmp + "/rep-omits.md", "w", encoding="utf-8").write(good.replace(row, ""))
open(tmp + "/rep-flat.md", "w", encoding="utf-8").write(good.replace(
    "One code account carries the exact name; none in the results read at 13 places, 3 not checked.",
    "No product, app or page with this exact name was seen."))
open(tmp + "/rep-flat2.md", "w", encoding="utf-8").write(good + "\nNothing found.\n")
open(tmp + "/rep-nonc.md", "w", encoding="utf-8").write(good.replace(nc, "## 4. Not checked\n\nNothing was left out.\n"))
PYEOF2
expect 0 "good: filled ledger and a report that agrees" "$PY" "$S/variants.py" --verify "$TMP/led-good.txt" "$TMP/rep-good.md"
has "      prints the count line for the report" "Exact name: found at 1 place · none in the results read at 13 · not checked 3"
expect 1 "red:  a place on the plan has no outcome (line deleted)" "$PY" "$S/variants.py" --verify "$TMP/led-deleted.txt" "$TMP/rep-good.md"
has "      says to put it back" "missing from the ledger"
expect 1 "red:  a found namesake is absent from the report" "$PY" "$S/variants.py" --verify "$TMP/led-good.txt" "$TMP/rep-omits.md"
has "      names the link to add" "https://github.com/brightharbour"
has "      and the row rule" "risk Low"
expect 1 "red:  summary line says 'none' flatly while the ledger holds a namesake" "$PY" "$S/variants.py" --verify "$TMP/led-good.txt" "$TMP/rep-flat.md"
has "      quotes the sentence and gives the wording" "limit it to what was read"
expect 1 "red:  'Nothing found.' anywhere in the report" "$PY" "$S/variants.py" --verify "$TMP/led-good.txt" "$TMP/rep-flat2.md"
expect 1 "red:  flat 'none' while places are unchecked, even with no namesake" "$PY" "$S/variants.py" --verify "$TMP/led-allnone.txt" "$TMP/rep-flat2.md"
has "      flagged as flat" "flat 'none' statement"
expect 1 "red:  a not-checked place is missing from the report" "$PY" "$S/variants.py" --verify "$TMP/led-good.txt" "$TMP/rep-nonc.md"
has "      gives the lines to paste" "Paste these lines under 'Not checked'"
expect 1 "red:  'not checked' without a reason" "$PY" "$S/variants.py" --verify "$TMP/led-noreason.txt" "$TMP/rep-good.md"
expect 1 "red:  'found' without a link" "$PY" "$S/variants.py" --verify "$TMP/led-nolink.txt" "$TMP/rep-good.md"
has "      asks for the link" "has no link"
expect 1 "red:  4: every address 'not checked' after a shell download (0 places read)" "$PY" "$S/variants.py" --verify "$TMP/led-empty.txt"
has "      says which tool to use now" "open these now with the page-fetch or browser tool"
has "      lists the addresses" "https://itunes.apple.com/search?term=bright+harbour"
expect 1 "red:  4: web searches not run (asked for consent instead)" "$PY" "$S/variants.py" --verify "$TMP/led-noweb.txt"
has "      says no consent is needed and what to run" "no further consent is needed"
has "      prints the query" '"Bright Harbour"'
expect 1 "red:  4: nothing read at all" "$PY" "$S/variants.py" --verify "$TMP/led-allnc.txt"
expect 0 "good: 4: the same ledger passes only with the plain 'no tools' line" "$PY" "$S/variants.py" --verify "$TMP/led-notools.txt"
has "      and asks for the 'analysis only' title" "analysis only"
sed 's#^none | .com domain | \(.*\) | .*#found | .com domain | \1 | registered 2019#' "$TMP/led-good.txt" > "$TMP/led-dom.txt"
sed 's#^No company of this name#Domains: brightharbour.com registered 2019. No company of this name#' "$TMP/rep-good.md" > "$TMP/rep-dom.md"
expect 0 "good: 7: a domain cited by its name alone counts as named" "$PY" "$S/variants.py" --verify "$TMP/led-dom.txt" "$TMP/rep-dom.md"
expect 0 "good: ledger alone passes, with a note that the report was not checked" "$PY" "$S/variants.py" --verify "$TMP/led-good.txt"
has "      note" "no report was given"
has "      7: prints the ready 'Not checked' lines" "- Gumroad shop: https://brightharbour.gumroad.com (timed out twice)"
expect 2 "bad:  a file that is not a ledger" "$PY" "$S/variants.py" --verify "$HERE/fuzz.py" "$TMP/rep-good.md"
expect 1 "bad:  report file missing" "$PY" "$S/variants.py" --verify "$TMP/led-good.txt" "$TMP/no-such-report.md"

echo "== fees.py"
expect 0 "good: two classes" "$PY" "$S/fees.py" --classes 2 --us-intent-to-use
has "      UK two classes = GBP 265" "GBP    265"
has "      US two classes with statement of use = USD 1000" "USD   1000"
has "      attorney cost shown as not included" "not included"
has "      UK restoration is on top of the renewal fee" "on top of the renewal fee"
has "      EU figures say they were not re-read" "NOT re-read on 2026-12-28"
has "      late declaration and renewal together: USD 200 a class" "USD 200 more per class"
expect 2 "bad:  zero classes" "$PY" "$S/fees.py" --classes 0
expect 2 "bad:  a sixth extension does not exist" "$PY" "$S/fees.py" --classes 1 --us-intent-to-use --us-extensions 6
expect 2 "bad:  a negative count" "$PY" "$S/fees.py" --classes 2 --us-intent-to-use --us-extensions -1

echo "== 2.3.0: what was removed stays removed"
ls "$S" | tr '\n' ' ' > "$TMP/scripts.txt"
expect 0 "only three scripts are left" grep -qx "fees.py places.py variants.py " "$TMP/scripts.txt"
"$PY" - "$ROOT" >"$TMP/promises.txt" 2>&1 <<'PYEOF6'
import glob, os, re, sys
root = sys.argv[1]
bad = 0
for path in sorted(glob.glob(root + "/references/*.md")) + glob.glob(root + "/assets/*.md") + [root + "/SKILL.md"]:
    text = open(path, encoding="utf-8").read()
    for name in sorted(set(re.findall(r"\b(\w+\.py)\b", text))):
        if not os.path.isfile(os.path.join(root, "scripts", name)):
            bad += 1
            print("%s names %s, which is not in scripts/" % (os.path.basename(path), name))
    for word in ("outline overlap", "--ics", "--force"):
        if word in text:
            bad += 1
            print("%s still promises '%s'" % (os.path.basename(path), word))
print("broken promises: %d" % bad)
PYEOF6
expect 0 "no text names a script that is gone, a calendar file or an overlap number" grep -q "broken promises: 0" "$TMP/promises.txt"
grep -v "broken promises: 0" "$TMP/promises.txt" | sed 's/^/        /'
expect 1 "scripts replace no file: no chmod, rename, replace or remove in them" grep -nE "os\.(replace|rename|chmod|remove|unlink)|shutil|--force" "$S/variants.py" "$S/places.py" "$S/fees.py"
echo precious > "$TMP/precious.txt"; cp "$TMP/precious.txt" "$TMP/precious.copy"; ln -s "$TMP/precious.txt" "$TMP/link.txt"
expect 2 "files: a link at the ledger's name is refused" "$PY" "$S/variants.py" "Bright Harbour" --ledger "$TMP/link.txt"
has "      says it only creates new files" "only creates new files"
expect 2 "files: so is a link at the log's name" "$PY" "$S/variants.py" "Bright Harbour" --log "$TMP/link.txt"
expect 0 "      the file behind the link is untouched" same "$TMP/precious.txt" "$TMP/precious.copy"
expect 2 "files: there is no --force" "$PY" "$S/variants.py" "Bright Harbour" --ledger "$TMP/precious.txt" --force
expect 0 "      and the file is untouched" same "$TMP/precious.txt" "$TMP/precious.copy"

echo "== 2.3.0: findings of the second review (each check fails on 2.2.1)"
# -- 4, 5: US surcharges
expect 0 "4: insufficient information is charged on every class" "$PY" "$S/fees.py" --classes 2 --us-insufficient
has "      two classes: USD 900" "USD    900"
expect 0 "4: so is free-form text" "$PY" "$S/fees.py" --classes 3 --us-freeform
has "      three classes: USD 1650" "USD   1650"
expect 2 "5: the character fee cannot stand without the free-form fee" "$PY" "$S/fees.py" --classes 1 --us-extra-1000 1
expect 0 "5: with it, both are charged" "$PY" "$S/fees.py" --classes 1 --us-freeform --us-extra-1000 1
has "      one class: USD 750" "USD    750"
has "5: says that ID Manual text counts towards the 1,000" "ID Manual entries, punctuation and spaces included"
has "      shown as possible extras, with the office's page" "additional-fees-trademark-applications"
expect 0 "5: the same rule in the US reference" grep -q "All characters in that class count, ID Manual entries" "$ROOT/references/filing-us.md"
expect 0 "      and in the cost table" grep -q "counting everything in that class, ID Manual entries included" "$ROOT/references/costs-and-timelines.md"
expect 0 "4: every class, in the US reference" grep -q "every active class in the application" "$ROOT/references/filing-us.md"
# -- 6, 7, 8: rules in the text
expect 0 "6: Madrid refusal: the starting date is the one sent to WIPO, taken from the refusal" grep -q "the date the refusal was sent to WIPO, not the date it arrived" "$ROOT/references/filing-us.md"
expect 0 "7: UK opposition: a TM7A can lengthen it" grep -q "TM7A" "$ROOT/references/filing-uk.md"
expect 0 "      same in the deadline table" grep -q "TM7A" "$ROOT/references/after-filing.md"
expect 0 "      and in the timeline" grep -q "TM7A" "$ROOT/references/costs-and-timelines.md"
expect 0 "8: US attorney on the Madrid route: from the first refusal" grep -q "at the time of any provisional (or other) refusal" "$ROOT/references/filing-us.md"
expect 0 "      in the job table" grep -q "Madrid: from the first refusal" "$ROOT/SKILL.md"
expect 0 "      in the cost table" grep -q "on the Madrid route, from the first refusal" "$ROOT/references/costs-and-timelines.md"
# -- 9, 15: the name is the name, in every script
"$PY" - "$S" >"$TMP/scripts-of-the-world.txt" 2>&1 <<'PYEOF7'
import sys, unicodedata
from urllib.parse import unquote_plus
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import places
names = ["सूर्या", "Сокол", "東京 茶", "مَرْحَبًا", "สวัสดี", "שָׁלוֹם", "한글 앱", "İstanbul Çay", "e\u0301cole", "Ελληνικά", "Phở Bò", "Straße", "Ñandú", "தமிழ்", "ქართული"]
bad = 0
for raw in names:
    try:
        name = places.clean_name(raw)
        kind, rows = places.plan(name, "software", "app", ["us"])
    except Exception as exc:
        bad += 1
        print("%r: %r" % (raw, exc))
        continue
    want = unicodedata.normalize("NFC", raw)
    web = rows[0]["address"]
    store = next(r["address"] for r in rows if r["place"].startswith("App Store"))
    term = unquote_plus(store.split("term=")[1].split("&")[0])
    if web != '"%s"' % want or term.replace(" ", "") != want.replace(" ", ""):
        bad += 1
        print("%s: web search %s, store search %s" % (want, web, term))
    for r in rows:
        if "own letters" in r["place"] and r["address"] != "-":
            host = r["address"].split("/domain/")[-1].rsplit(".com", 1)[0]
            back = ".".join(p[4:].encode("ascii").decode("punycode") if p.startswith("xn--") else p for p in host.split("."))
            if unicodedata.normalize("NFC", back) != unicodedata.normalize("NFC", "".join(places.words_of(want)).lower()):
                bad += 1
                print("%s: domain looked up as %s" % (want, back))
print("names changed on the way: %d of %d" % (bad, len(names)))
PYEOF7
expect 0 "9: fifteen names in twelve scripts reach the searches unchanged" grep -q "names changed on the way: 0 of 15" "$TMP/scripts-of-the-world.txt"
grep -v "names changed on the way: 0" "$TMP/scripts-of-the-world.txt" | sed 's/^/        /'
expect 0 "9: the review's own case" "$PY" "$S/variants.py" "सूर्या" --kind software --countries us
has "      vowel signs kept in the store search" "term=%E0%A4%B8%E0%A5%82%E0%A4%B0%E0%A5%8D%E0%A4%AF%E0%A4%BE"
lacks "      no clipped form anywhere" "%E0%A4%B8%E0%A4%B0%E0%A4%AF[&+.]"
expect 0 "15: a hyphenated name is also searched in one piece" "$PY" "$S/variants.py" "Blue-Moon" --kind software --countries uk
has "      BlueMoon" 'web search, other spelling     "BlueMoon"'
expect 0 "good: a name with an accent keeps it" "$PY" "$S/variants.py" "Café Luna" --kind goods --what coffee --countries uk
has "      in the web search" '[ 1] web search, the name alone     "Café Luna"'
has "      in a search address" "search=Caf%C3%A9+Luna"
has "      and is also searched without it" '"Cafe Luna"'
lacks "      never cut short to 'caf'" '"Caf Luna"\|caf+luna\|/cafluna'
expect 0 "good: a name in Cyrillic" "$PY" "$S/variants.py" "Сокол" --kind software --countries us
has "      domain in the registry's form" "xn--j1achbm.com"
has "      Latin-only places are named as not checked" "take Latin letters only"
expect 0 "good: EU market" "$PY" "$S/variants.py" "Bright Harbour" --kind software --countries eu
has "      real store codes" "country=de"
has "      and says which were chosen" "the German and French ones are used"
lacks "      no placeholder left in an address" "<country code>"
expect 0 "good: no country at all" "$PY" "$S/variants.py" "Bright Harbour" --kind media
lacks "      no placeholder either" "<country code>"
expect 0 "good: the dead-mark query is never cut off" "$PY" "$S/variants.py" "Bright Harbour" --classes 9 42 --countries us
has "      present" 'CM:"bright harbour" AND LD:false'
# -- 10, 11: the final check
"$PY" "$S/variants.py" "Bright Harbour" --kind software --what "invoicing app" --countries uk us --ledger "$TMP/ledger2.txt" >/dev/null 2>&1
"$PY" - "$TMP" <<'PYEOF4'
import sys
tmp = sys.argv[1]
good = open(tmp + "/led-good.txt", encoding="utf-8").read().splitlines()
def swap(fn, lines=good):
    return "\n".join(x for x in (fn(l) for l in lines) if x is not None) + "\n"
def parts(l):
    return l.split(" | ", 3)
def web(l):
    return " | web search" in l and not l.startswith("#")
open(tmp + "/led-declined.txt", "w", encoding="utf-8").write(swap(lambda l: "not checked | %s | %s | the person declined: asked not to put the name into a search engine before launch" % tuple(parts(l)[1:3]) if web(l) else l))
open(tmp + "/led-hook.txt", "w", encoding="utf-8").write(swap(lambda l: "not checked | %s | %s | denied by permission: web search is blocked in this workspace" % tuple(parts(l)[1:3]) if web(l) else l))
open(tmp + "/led-refused.txt", "w", encoding="utf-8").write(swap(lambda l: "not checked | %s | %s | site refused: HTTP 403" % tuple(parts(l)[1:3]) if l.startswith(("none | ", "found | ")) and parts(l)[2].startswith("http") else l))
SEARCH = "https://itunes.apple.com/search?term=bright+harbour&country=gb&entity=software&limit=10"
APP = "https://apps.apple.com/gb/app/bright-harbour/id1234567890"
def store(seen):
    return swap(lambda l: "found | %s | %s | %s" % (parts(l)[1], parts(l)[2], seen) if l.startswith("none | App Store") else l)
open(tmp + "/led-store.txt", "w", encoding="utf-8").write(store("Bright Harbour Invoices by Example Ltd"))
open(tmp + "/led-store-copied.txt", "w", encoding="utf-8").write(store("Bright Harbour Invoices by Example Ltd, " + SEARCH))
open(tmp + "/led-store-linked.txt", "w", encoding="utf-8").write(store("Bright Harbour Invoices by Example Ltd, " + APP))
rep = open(tmp + "/rep-good.md", encoding="utf-8").read()
open(tmp + "/rep-searchurl.md", "w", encoding="utf-8").write(rep + "\nSearch run: " + SEARCH + "\n")
open(tmp + "/rep-named.md", "w", encoding="utf-8").write(rep + "\nApp: " + APP + "\n")
open(tmp + "/rep-longer.md", "w", encoding="utf-8").write(rep + "\nApp: " + APP + "99\n")
# 11: a planned line dropped, an unplanned finding added: the count is the same
traded = swap(lambda l: None if "| Gumroad shop |" in l else l) + "found | a blog | seen in a web result | Bright Harbour blog, https://example.com/bright-harbour-blog\n"
open(tmp + "/led-traded.txt", "w", encoding="utf-8").write(traded)
open(tmp + "/rep-traded.md", "w", encoding="utf-8").write(rep + "\nA blog: https://example.com/bright-harbour-blog\n")
# 11: two countries' stores share a host; naming the one that was read must not cover the one that was not
two = open(tmp + "/ledger2.txt", encoding="utf-8").read().splitlines()
def fill(l):
    if not l.startswith("? | "):
        return l
    _, place, addr, _ = parts(l)
    if place == "App Store GB":
        return "not checked | %s | %s | timed out twice" % (place, addr)
    return "none | %s | %s | read, nothing bears the name" % (place, addr)
led2 = swap(fill, two)
open(tmp + "/led-two.txt", "w", encoding="utf-8").write(led2)
body = "# Bright Harbour: screening\n\nNone in the results read at the places in section 3.\n\n## 3. Searches run\n\nApp Store US: https://itunes.apple.com/search?term=bright+harbour&country=us&entity=software&limit=10 (10 results, none bearing the name)\n\n## 4. Not checked\n\n"
for l in led2.splitlines():
    if l.startswith("not checked | ") and "App Store GB" not in l:
        _, place, addr, why = parts(l)
        body += "- %s: %s (%s)\n" % (place, addr, why)
open(tmp + "/rep-two-silent.md", "w", encoding="utf-8").write(body)
open(tmp + "/rep-two-named.md", "w", encoding="utf-8").write(body + "- App Store GB: https://itunes.apple.com/search?term=bright+harbour&country=gb&entity=software&limit=10 (timed out twice)\n")
PYEOF4
expect 0 "good: the person's refusal of web searches is a legitimate outcome" "$PY" "$S/variants.py" --verify "$TMP/led-declined.txt"
has "      and the report must open with it" "no web search was run"
expect 0 "good: so is a denial by a hook or permission" "$PY" "$S/variants.py" --verify "$TMP/led-hook.txt"
expect 0 "good: sites that refuse are not held against the search" "$PY" "$S/variants.py" --verify "$TMP/led-refused.txt"
expect 1 "      asking for consent instead of searching still fails" "$PY" "$S/variants.py" --verify "$TMP/led-noweb.txt"
expect 1 "10: a finding with no link of its own" "$PY" "$S/variants.py" --verify "$TMP/led-store.txt" "$TMP/rep-searchurl.md"
has "      the search address is not the finding" "the search, not the finding"
expect 1 "10: the search address copied into the last field is still not the finding" "$PY" "$S/variants.py" --verify "$TMP/led-store-copied.txt" "$TMP/rep-searchurl.md"
has "      asks for the page's own link" "no link to the found page itself"
expect 1 "10: citing the search address in the report does not name the finding" "$PY" "$S/variants.py" --verify "$TMP/led-store-linked.txt" "$TMP/rep-searchurl.md"
has "      names the page to add" "apps.apple.com/gb/app/bright-harbour/id1234567890"
expect 1 "10: nor does a longer address that merely starts the same" "$PY" "$S/variants.py" --verify "$TMP/led-store-linked.txt" "$TMP/rep-longer.md"
expect 0 "      the finding's own link does" "$PY" "$S/variants.py" --verify "$TMP/led-store-linked.txt" "$TMP/rep-named.md"
expect 1 "11: a planned line traded for an unplanned finding is noticed" "$PY" "$S/variants.py" --verify "$TMP/led-traded.txt" "$TMP/rep-traded.md"
has "      named, not counted" "| Gumroad shop | https://brightharbour.gumroad.com"
expect 1 "11: naming the US store does not cover the unread UK store" "$PY" "$S/variants.py" --verify "$TMP/led-two.txt" "$TMP/rep-two-silent.md"
has "      the UK store is asked for by name" "- App Store GB: https://itunes.apple.com/search?term=bright+harbour&country=gb"
expect 0 "      named in the report, it passes" "$PY" "$S/variants.py" --verify "$TMP/led-two.txt" "$TMP/rep-two-named.md"
grep -v '^# args: ' "$TMP/led-good.txt" > "$TMP/led-noargs.txt"
expect 2 "11: a ledger without its plan line cannot be checked" "$PY" "$S/variants.py" --verify "$TMP/led-noargs.txt"
# -- every command the references show can be run
"$PY" - "$ROOT" "$TMP" "$PY" <<'PYEOF5' >"$TMP/examples.txt" 2>&1
import glob, os, re, shlex, subprocess, sys
root, tmp, py = sys.argv[1:4]
subs = [("--classes N", "--classes 2"), ("software|goods|local|media", "software"), ('"<name>"', '"Bright Harbour"'),
        ('"<what is sold>"', '"invoicing app"'), ("<temp file>", tmp + "/ex-ledger.txt"), ("...", "")]
bad = n = 0
for path in sorted(glob.glob(root + "/references/*.md")) + [root + "/SKILL.md"]:
    for cmd in re.findall(r"`(?:python3 <this skill's folder>/)?(scripts/\w+\.py [^`]*)`", open(path, encoding="utf-8").read()):
        line = cmd
        for a, b in subs:
            line = line.replace(a, b)
        if "<" in line or "--verify" in line:
            continue
        if os.path.exists(tmp + "/ex-ledger.txt"):
            os.remove(tmp + "/ex-ledger.txt")
        n += 1
        argv = [py, os.path.join(root, shlex.split(line)[0])] + shlex.split(line)[1:]
        r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        if r.returncode != 0:
            bad += 1
            print("does not run (%s): %s  [exit %d] %s" % (os.path.basename(path), cmd, r.returncode, r.stdout.decode("utf-8", "replace").strip().splitlines()[-1][:120]))
print("examples run: %d, broken: %d" % (n, bad))
PYEOF5
expect 0 "every script command shown in the references and SKILL.md runs" grep -qE "^examples run: [1-9][0-9]*, broken: 0$" "$TMP/examples.txt"
sed 's/^/        /' "$TMP/examples.txt"

echo "== 2.4.0: no deadline anywhere; findings of the third review (each check fails on 2.3.0)"
# A deadline is any count of days, weeks, months or years. The pattern is general; the exceptions are
# the two lines that quote the UK office's usual processing time, which creates no duty, with its link.
"$PY" - "$ROOT" >"$TMP/deadlines.txt" 2>&1 <<'PYEOF8'
import glob, re, sys
root = sys.argv[1]
num = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|eighteen|twenty|thirty|sixty|ninety|a|few|several)"
pat = re.compile(r"\b%s(?:\s*(?:-|to|or|and)\s*%s)?[\s-]*(?:calendar |working |business )?(?:day|week|month|year)s?\b"
                 r"|\b(?:first|second|third|fourth|fifth|sixth|ninth|tenth) (?:day|week|month|year)\b|\byears? \d|\b\d+(?:st|nd|rd|th) (?:day|month|year)\b"
                 % (num, num), re.I)
allowed = ('"usually takes around 3 to 4 months"', '"may take a number of months"', "used for years")
bad = 0
files = [root + "/SKILL.md"] + sorted(glob.glob(root + "/references/*.md") + glob.glob(root + "/assets/*.md") + glob.glob(root + "/scripts/*.py"))
for path in files:
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        for a in allowed:
            line = line.replace(a, "")
        for m in pat.finditer(line):
            bad += 1
            print("%s:%d: %s" % (path.split("/")[-2] + "/" + path.split("/")[-1], n, line[max(0, m.start() - 40):m.end() + 20].strip()))
print("deadline figures left: %d in %d files" % (bad, len(files)))
PYEOF8
expect 0 "no count of days, weeks, months or years is left in SKILL.md, references, form or scripts" grep -q "^deadline figures left: 0 in" "$TMP/deadlines.txt"
grep -v "^deadline figures left: 0" "$TMP/deadlines.txt" | head -12 | sed 's/^/        /'
expect 0 "      fees.py prints none either" "$PY" "$S/fees.py" --classes 2 --us-intent-to-use
lacks "      no period in its output" "[0-9] months\|[0-9] years\|years [0-9]\|month of filing"
has "      says where due dates are read" "gives no dates"
expect 0 "      the rule for 'what is my deadline' is in the job table" row_has "$ROOT/SKILL.md" '^| Cost or deadline' 'quoted from its page opened now, or "not read"'
expect 0 "      and spelt out in the reference" grep -q "This skill gives no deadline figures" "$ROOT/references/after-filing.md"
lacks_file() { ! grep -q -- "$2" "$1"; }
expect 0 "      SKILL.md no longer promises deadlines in its description" lacks_file "$ROOT/SKILL.md" "official fees, deadlines"
# -- 5: only regular files are read
# Only /dev/null (always empty) and a pipe nobody writes to are used here: nothing endless is ever
# read, so these checks cannot fill memory or disk on any version of the scripts; 5 seconds at most each.
expect 2 "5: a device is not read as a ledger" within 5 "$PY" "$S/variants.py" --verify /dev/null
has "      says why" "not a regular file"
expect 1 "5: nor as a report" within 5 "$PY" "$S/variants.py" --verify "$TMP/led-good.txt" /dev/null
has "      says why" "not a regular file"
expect 2 "5: nor as a query log" within 5 "$PY" "$S/variants.py" --check /dev/null
has "      says why" "not a regular file"
if mkfifo "$TMP/pipe" 2>/dev/null; then
  expect 2 "5: a pipe nobody writes to does not hang the check" within 5 "$PY" "$S/variants.py" --verify "$TMP/pipe"
fi
# -- 6, 7: links are compared as addresses, part by part
"$PY" - "$TMP" <<'PYEOF9'
import sys
tmp = sys.argv[1]
good = open(tmp + "/led-good.txt", encoding="utf-8").read()
rep = open(tmp + "/rep-good.md", encoding="utf-8").read()
def case(name, link, cited):
    open(tmp + "/led-%s.txt" % name, "w", encoding="utf-8").write(good + "found | a web result | seen in a web search | Example, %s\n" % link)
    open(tmp + "/rep-%s.md" % name, "w", encoding="utf-8").write(rep + "\nAlso: %s\n" % cited)
case("searchlight", "https://searchlight.com", "https://searchlight.com")
case("searchkit", "https://github.com/searchkit/searchkit", "https://github.com/searchkit/searchkit")
case("au", "https://example.com", "https://example.com.au")
case("blog", "https://example.com/shop", "https://example.com/shop/blog")
case("query", "https://play.google.com/store/apps/details?id=com.example.one", "https://play.google.com/store/apps/details?id=com.example.two")
case("same", "https://www.Example.com/shop/", "http://example.com/shop?utm_source=x")
PYEOF9
expect 0 "6: a site called searchlight.com is a page, not a search" "$PY" "$S/variants.py" --verify "$TMP/led-searchlight.txt" "$TMP/rep-searchlight.md"
expect 0 "6: so is github.com/searchkit/searchkit" "$PY" "$S/variants.py" --verify "$TMP/led-searchkit.txt" "$TMP/rep-searchkit.md"
expect 1 "7: example.com.au does not stand for example.com" "$PY" "$S/variants.py" --verify "$TMP/led-au.txt" "$TMP/rep-au.md"
expect 1 "7: /shop/blog does not stand for /shop" "$PY" "$S/variants.py" --verify "$TMP/led-blog.txt" "$TMP/rep-blog.md"
expect 1 "7: another app id is another page" "$PY" "$S/variants.py" --verify "$TMP/led-query.txt" "$TMP/rep-query.md"
expect 0 "      the same page written a little differently still counts" "$PY" "$S/variants.py" --verify "$TMP/led-same.txt" "$TMP/rep-same.md"
expect 1 "6, 7: the scripts compare no address as a piece of text" grep -nE "_norm\(|in low for|\"/search\" in" "$S/places.py"
# -- 8: a site that does not answer is never 'none'
"$PY" - "$S" >"$TMP/hints.txt" 2>&1 <<'PYEOF10'
import re, sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import places
bad = 0
for key, (label, url, none) in sorted(places.P.items()):
    head = none.split(";")[0] + (none.split("=")[0] if "= not checked" not in none else "")
    for part in none.split(";"):
        if re.search(r"does not load|no answer|time[sd]? ?out|unreachable|fails?\b|error", part, re.I) and "not checked" not in part:
            bad += 1
            print("%s: 'none' hint covers a failure: %s" % (key, part.strip()))
print("failure read as none: %d of %d hints" % (bad, len(places.P)))
PYEOF10
expect 0 "8: no 'none' hint covers a site that failed to answer" grep -q "^failure read as none: 0 of" "$TMP/hints.txt"
grep -v "^failure read as none: 0" "$TMP/hints.txt" | sed 's/^/        /'
expect 0 "      the plan says so for the person's own site" "$PY" "$S/variants.py" "Bright Harbour" --kind software --countries uk
has "      not checked" "no answer or a timeout = not checked"
# -- 9, 10: two statements
expect 0 "9: the US image search is offered to a person with an account" grep -q "trademark-search-system-updates" "$ROOT/references/search-image.md"
expect 0 "      the old 'no image query' line is gone" lacks_file "$ROOT/references/search-image.md" "has no image query"
expect 0 "10: a descriptive name: 'hard to own', with the exception and its source" grep -q "1052(f)" "$ROOT/references/assess.md"
expect 0 "      'nobody can own it' is gone" lacks_file "$ROOT/references/assess.md" "nobody can own it"
# -- 11, 12, 13
expect 0 "11: the fuzz starts children without code between fork and exec" lacks_file "$HERE/fuzz.py" "preexec_fn"
printf 'date_run,source,query_or_image,filters,total_results,results_opened,status,notes\n2026-12-28,web,q,,\xc2\xb2,1,run,\n' > "$TMP/log-sup.csv"
expect 1 "12: a superscript digit in a count is a log error, not a crash" "$PY" "$S/variants.py" --check "$TMP/log-sup.csv"
has "      says which line" "needs the result count"
expect 0 "13: register terms are lowercase for a name with an accent too" "$PY" "$S/variants.py" "Café Luna" --countries us
has "      contains-query" "CM:*caféluna* AND LD:true"
has "      while the web search keeps the capitals" '"Café Luna"'

echo "== 2.4.1: findings of the fourth review and the filing-plan causes (each check fails on 2.4.0)"
# -- 1: a name with signs reaches every search whole
expect 0 "1: C++ is searched as C++" "$PY" "$S/variants.py" "C++" --kind software --countries uk
has "      App Store" "term=c%2B%2B&"
has "      Companies House" "companies?q=c%2B%2B"
has "      GitHub" "q=%22c%2B%2B%22"
has "      a place whose address is the name says what it holds" "npm package, written without its signs"
lacks "      no search for the bare letter" "term=c&\|?q=c&\|?q=c$"
expect 0 "1: AT&T likewise, with the bare form as one more web search" "$PY" "$S/variants.py" "AT&T" --kind software --countries uk
has "      whole" "term=at%26t&"
has "      extra search" 'written without its signs "ATT"'
expect 0 "1: C# too" "$PY" "$S/variants.py" "C#" --kind software --countries us
has "      encoded" "term=c%23&"
# -- 2, 3, 4: addresses and refusals in the final check
"$PY" - "$TMP" <<'PYEOF11'
import re, sys
tmp = sys.argv[1]
good = open(tmp + "/led-good.txt", encoding="utf-8").read()
rep = open(tmp + "/rep-good.md", encoding="utf-8").read()
def case(name, link, cited):
    open(tmp + "/led-%s.txt" % name, "w", encoding="utf-8").write(good + "found | a web result | seen in a web search | Example, %s\n" % link)
    open(tmp + "/rep-%s.md" % name, "w", encoding="utf-8").write(rep + "\nAlso: %s\n" % cited)
case("case", "https://youtu.be/AbC", "https://youtu.be/abc")
case("frag", "https://tsdr.uspto.gov/#caseNumber=11111111&caseType=SERIAL_NO", "https://tsdr.uspto.gov/#caseNumber=22222222&caseType=SERIAL_NO")
case("anchor", "https://example.com/about#team", "https://example.com/about")
case("npm1", "https://registry.npmjs.org/search/latest", "https://registry.npmjs.org/search/latest")
case("npm2", "https://www.npmjs.com/package/search", "https://www.npmjs.com/package/search")
lines = good.splitlines()
out = [re.sub(r"^\S[^|]*\| (web search[^|]*\| [^|]*\|).*$", r"not checked | \1 site refused: 403", l) for l in lines]
open(tmp + "/led-403.txt", "w", encoding="utf-8").write("\n".join(out) + "\n")
PYEOF11
expect 1 "2: youtu.be/AbC is not youtu.be/abc" "$PY" "$S/variants.py" --verify "$TMP/led-case.txt" "$TMP/rep-case.md"
expect 1 "2: another case number is another record" "$PY" "$S/variants.py" --verify "$TMP/led-frag.txt" "$TMP/rep-frag.md"
expect 0 "      a place on the same page is still the same page" "$PY" "$S/variants.py" --verify "$TMP/led-anchor.txt" "$TMP/rep-anchor.md"
expect 0 "3: the npm package called 'search' is a page" "$PY" "$S/variants.py" --verify "$TMP/led-npm1.txt" "$TMP/rep-npm1.md"
expect 0 "3: so is its page on npmjs.com" "$PY" "$S/variants.py" --verify "$TMP/led-npm2.txt" "$TMP/rep-npm2.md"
expect 0 "4: web searches refused with 403 are a legitimate 'not checked' (ledger alone)" "$PY" "$S/variants.py" --verify "$TMP/led-403.txt"
lacks "      no order to run them again" "were not run"
# -- 5: a search that was cut off is not a search that was run
printf 'date_run,source,query_or_image,filters,total_results,results_opened,status,notes\n2026-12-28,USPTO,q,,100,1,cut off,stopped at page 1\n' > "$TMP/log-cut.csv"
expect 0 "5: a log with one cut-off search is read" "$PY" "$S/variants.py" --check "$TMP/log-cut.csv"
has "      the source is not checked" "USPTO: NOT CHECKED"
lacks "      and not counted as run" "USPTO: 1 run"
has "      nothing was searched" "No register was searched"
# -- 8: no address longer than a domain label
expect 0 "8: a 64-letter name gets no domain address" "$PY" "$S/variants.py" aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --kind goods --countries uk
lacks "      none in the plan" "a\{64\}\.\(com\|co\.uk\|myshopify\)"
has "      said instead" "longer than a domain label"
# -- 9: the query log follows the countries
expect 0 "9: a UK log" "$PY" "$S/variants.py" "Bright Harbour" --countries uk --log "$TMP/log-uk.csv"
expect 1 "      has no US or EU rows" grep -q "USPTO\|TMview" "$TMP/log-uk.csv"
expect 0 "9: an international log" "$PY" "$S/variants.py" "Bright Harbour" --countries intl --log "$TMP/log-intl.csv"
expect 0 "      has the WIPO rows" grep -q "WIPO Global Brand Database" "$TMP/log-intl.csv"
expect 0 "      and Madrid Monitor" grep -q "Madrid Monitor" "$TMP/log-intl.csv"
# -- 6, 7 and the filing plan for a descriptive name
expect 0 "6: a US declaration: specimen for a mark in use, or excusable nonuse" grep -q "excusable-nonuse" "$ROOT/references/filing-us.md"
expect 0 "      the unconditional line is gone" lacks_file "$ROOT/references/filing-us.md" "Each declaration needs a specimen"
expect 0 "      and from the upkeep notes" lacks_file "$ROOT/references/after-filing.md" "need a specimen each time"
expect 0 "7: class 33 quoted with its exception" grep -q "alcoholic beverages (except beers)" "$ROOT/references/filing-uk.md"
expect 0 "plan: UK is never one price per class" grep -q "first class costs more than each further one" "$ROOT/references/filing-uk.md"
expect 0 "      fees.py says so even for one class" "$PY" "$S/fees.py" --classes 1
has "      in the UK note" "never quote one price per class"
has "      and says what is for the person" "For the person: the fee lines"
expect 0 "plan: a disclaimer does not rescue a descriptive name (US), is not required (UK)" grep -q "Disclaimers do not rescue the name" "$ROOT/references/assess.md"
expect 0 "      with the UK section" grep -q "section/13" "$ROOT/references/assess.md"
expect 0 "plan: a shared descriptive word alone is not High" grep -q "Not High on that alone" "$ROOT/references/assess.md"
expect 0 "plan: actual candidates, none descriptive" grep -q "two or three actual candidates" "$ROOT/references/assess.md"
expect 0 "      also in the job table" row_has "$ROOT/SKILL.md" '^| Descriptive name' 'none descriptive itself'
expect 0 "plan: one page, no tables, no working file" row_has "$ROOT/SKILL.md" '^| Descriptive name' 'no tables, no ledger or log file'

echo "== damaged and random inputs (examples/fuzz.py)"
expect 0 "every script either works or refuses with a message: no traceback, hang, stray write or changed input" "$PY" "$HERE/fuzz.py" --scripts "$S"
sed -n '1p;$p' "$TMP/out.txt" | sed 's/^/        /'

echo "== the fixed report form"
F="$ROOT/assets/report-form.md"
grep '^## ' "$F" | cut -d' ' -f2 | tr -d '\n' > "$TMP/sections.txt"
expect 0 "form has its five sections in order" grep -q '^1.2.3.4.5.$' "$TMP/sections.txt"
expect 0 "hits table asks for number, owner, status, classes, link" grep -q "| Name | Where found | Record no. | Owner | Status | Classes / goods | Link | Opened or quoted | Risk |" "$F"
expect 0 "searches table present" grep -q "| Query | Where | Result |" "$F"
expect 0 "SKILL.md requires the form" grep -q "assets/report-form.md\`: required" "$ROOT/SKILL.md"
K="$ROOT/SKILL.md"
expect 0 "SKILL.md: the job table has its seven rows" count_is "$K" '^\| (Name or logo check|Judge hits handed over|Out-of-date hit|Descriptive name; filing plan|"Just confirm it", in a hurry|Cost or deadline|Filing pack) \|' 7
expect 0 "      the table comes before the order of work" before "$K" '^## Which job is this' '^## Order of work'
expect 0 "      only the first row names the form" count_is "$K" '^\| .*report-form' 1
expect 0 "      a requested length wins" grep -q "length the person asked for always wins" "$K"
expect 0 "      US attorney point is in the plan row" row_has "$K" '^| Descriptive name' 'US-licensed attorney'
expect 0 "      statement-of-use fee is in the plan row" row_has "$K" '^| Descriptive name' 'statement of use'
expect 0 "      logo application point is in the plan row" row_has "$K" '^| Descriptive name' 'protects the picture'
expect 0 "      deciding hit: live record and site, in the judging row" row_has "$K" '^| Judge hits' 'live record'
expect 0 "      last step: reread for contradictions" grep -q "Last step, every job: reread once" "$K"
expect 0 "      the 44(e) basis the table names is in the US reference" grep -q '§44(e)' "$ROOT/references/filing-us.md"
expect 0 "      with its official page" grep -q 'uspto.gov/trademarks/apply/basis' "$ROOT/references/filing-us.md"
expect 0 "      ordinary procedure dates: explained in assess.md with a source" grep -q "Ordinary procedure is not a warning sign" "$ROOT/references/assess.md"
expect 0 "      SKILL.md stays within 300 bytes of 2.4.0 (9,270)" test "$(wc -c < "$K")" -le 9570
expect 0 "      step 1: every address on the plan" grep -q "every address it lists" "$K"
expect 0 "      'none' names its limit" grep -q '"None" always names its limit' "$K"
expect 0 "      the final check is the last step of a name check" grep -q "variants.py --verify <ledger> <draft>" "$K"
expect 0 "      version 2.4.5" grep -q 'version: "2.4.5"' "$K"
expect 1 "      a famous mark is never Low because the goods differ: no unconditional Low left" \
  grep -rnE "(field|goods|business)[^.|]*[( ]Low([).]| [(]|; [^Hh])" "$K" "$ROOT/references" "$ROOT/assets" "$ROOT/scripts/places.py"
expect 0 "      assess.md: the US law on famous marks, with its link" grep -q "uscode/text/15/1125" "$ROOT/references/assess.md"
expect 0 "      assess.md: the UK law on marks with a reputation" grep -qF "5(3A)" "$ROOT/references/assess.md"
expect 0 "      assess.md: UK and EU, known in its own trade is enough, with the case" grep -q "more specialised public.*CELEX:61997CJ0375" "$ROOT/references/assess.md"
expect 0 "      a mark well known only in its trade is Medium for the UK or EU" grep -q "well known only in its own trade is Medium for the UK or EU" "$ROOT/references/assess.md"
for f in SKILL.md references/search.md references/report.md assets/report-form.md scripts/places.py; do
  expect 0 "      the same rule in $f" grep -q "unless the well-known marks rule in assess.md rates it higher" "$ROOT/$f"
done
expect 0 "      and Low for the US" grep -q "not High on that ground alone, and Low for the US" "$ROOT/references/assess.md"
expect 1 "      only assess.md says how well known is enough: no short copy without the country" \
  grep -rnE "well known in its (own )?trade" "$K" "$ROOT/references/search.md" "$ROOT/references/report.md" "$ROOT/assets" "$ROOT/scripts"
expect 0 "      and a small namesake in another field stays Low" grep -q "same name in another field keeps the Low rating" "$ROOT/references/assess.md"
expect 0 "      2: asking for a check is the consent to look the name up" grep -q "Asking for a check is the consent to look the name up" "$K"
expect 0 "      2: ask-first kept for artwork, posting, paid services, confidential names" grep -q "uploading unreleased artwork, posting anywhere, a paid or account service, or if the person called the name confidential" "$K"
expect 1 "      2: the old blanket ask-first rule is gone" grep -q "Ask before sending an unreleased name" "$K"
expect 0 "      3: step 1 names the tool" grep -q "page-fetch or browser tool, never curl or a script" "$K"
expect 0 "      1: step 1: searches exactly as printed" grep -q "exactly as printed" "$K"
expect 0 "      1: search.md says why, with the measured shares" grep -q "65% of calls" "$ROOT/references/search.md"
expect 0 "      2: search.md repeats the consent rule" grep -q "needs no further consent" "$ROOT/references/search.md"
expect 0 "      search.md records what 'none' looks like" grep -q 'Addresses and what "none" looks like' "$ROOT/references/search.md"
expect 0 "      form: section 2 carries the count line" grep -q "none in the results read at M" "$F"
expect 1 "fee figures are not attributed to the skill in the form" grep -qi "screening tool\|per the reference" "$F"

echo "== 2.4.5: findings left by the reviews of 2.4.4"
expect 0 "local, US and EU: the map" "$PY" "$S/variants.py" "Bright Harbour" --kind local --what cafe --countries us eu
has "      in the US" "countrycodes=us"
has "      and also without a country limit" "search?q=bright+harbour&format=jsonv2"
"$PY" "$S/variants.py" "Bright Harbour" --kind local --what cafe --countries us eu > "$TMP/osm.txt"
expect 0 "      both map searches are in the plan" count_is "$TMP/osm.txt" "nominatim" 2
expect 0 "ß: both spellings of the domain" "$PY" "$S/variants.py" "Straße" --kind software --countries us
has "      with ss" "/domain/strasse.com"
has "      with ß" "/domain/xn--strae-oqa.com"
has "the plan repeats the exception for confidential names" "called the name confidential"
expect 0 "two Steam checks" "$PY" "$S/variants.py" "Bright Harbour" --kind media --countries uk us
has "      one named for the UK" "Steam store GB"
has "      one named for the US" "Steam store US"
expect 0 "Madrid: goods the basic mark covers need only a new international application" grep -q "If the basic mark already covers them, file a new international application" "$ROOT/references/filing-eu-madrid.md"
expect 0 "the same buyers alone do not make goods related" grep -q "the same buyers or shops alone do not make them related" "$ROOT/references/assess.md"
expect 0 "UK: a false claim is an offence only with knowledge or reason to believe" grep -q "reason to believe" "$ROOT/references/filing-uk.md"
"$PY" - "$S" "$TMP" <<'PYEOF245'
import subprocess, sys
sys.path.insert(0, sys.argv[1]); sys.dont_write_bytecode = True
import places
tmp = sys.argv[2]
kind, rows = places.plan("Bright Harbour", "software", "app", ["uk"])
def led(change, extra=""):
    out = []
    for r in rows:
        r = dict(r)
        if r["outcome"] == "?":
            r["outcome"], r["seen"] = "none", "read"
        change(r)
        out.append(r)
    return places.ledger_text("bright harbour", kind, out, {"name": "Bright Harbour", "kind": "software", "what": "app",
                                                              "countries": ["uk"], "stores": []}) + extra
nc = "\n".join(places.nc_line(r) for r in rows if r["outcome"] != "?")
def pair(tag, ledger, report):
    open("%s/n-%s.txt" % (tmp, tag), "w", encoding="utf-8").write(ledger)
    open("%s/n-%s.md" % (tmp, tag), "w", encoding="utf-8").write("# R\n\n" + report + "\n\n" + nc + "\n")
same = lambda r: None
found = lambda link: "found | a page | - | Bright Harbour, someone %s\n" % link
pair("notools", led(same, "no tools | - | - | this session has no web search and no page fetch\n"), "")
def twice(word):
    def f(r):
        if r["place"].startswith("web search, name + what"):
            r["outcome"], r["seen"] = "not checked", word
    return f
pair("once", led(twice("timed out")), "")
pair("twice", led(twice("timed out twice")), "- web search, name + what it is: timed out twice")
for tag, link, cited in (
        ("wiki", "https://wiki.example/index.php?title=Bright_Harbour", None),
        ("maps", "https://www.google.com/maps/search/Bright+Harbour", None),
        ("comment", "https://a.example/bh", "<!-- https://a.example/bh -->"),
        ("open-comment", "https://a.example/bh", "<!-- https://a.example/bh"),
        ("apostrophe", "https://a.example/wiki/Harbour's_Edge", "https://a.example/wiki/Harbour"),
        ("apostrophe-same", "https://a.example/wiki/Harbour's_Edge", None),
        ("quoted", "https://a.example/bh", "'https://a.example/bh', and more"),
        ("port", "https://a.example:8443/bh", "https://a.example/bh"),
        ("port-usual", "https://a.example:443/bh", "https://a.example/bh"),
        ("bang", "https://a.example/wiki/Harbour!", "https://a.example/wiki/Harbour"),
        ("bang-same", "https://a.example/wiki/Harbour!", None),
        ("bang-sentence", "https://a.example/bh", "Look at https://a.example/bh!"),
        ("param", "https://a.example/p?ID=1", "https://a.example/p?id=1")):
    pair(tag, led(same, found(link)), cited or link)
deep = led(same).splitlines()
deep[1] = "# args: " + "[" * 100000 + "]" * 100000
open(tmp + "/n-deep.txt", "w").write("\n".join(deep) + "\n")
head = "date_run,source,query_or_image,filters,total_results,results_opened,status,notes\n"
open(tmp + "/l-cut.csv", "w").write(head + "2026-12-28,USPTO,a,,12,5,run,\n2026-12-28,USPTO,b,,100,1,cut off,page 1\n")
open(tmp + "/l-web.csv", "w").write(head + "2026-12-28,web search,a,,12,5,run,\n")
open(tmp + "/l-reg.csv", "w").write(head + "2026-12-28,UK IPO search,a,,12,5,run,\n")
open(tmp + "/l-date.csv", "w").write(head + "2026-02-31junk,USPTO,a,,12,5,run,\n")
open(tmp + "/l-day.csv", "w").write(head + "2026-02-31,USPTO,a,,12,5,run,\n")
PYEOF245
v() { expect "$1" "$2" "$PY" "$S/variants.py" --verify "$TMP/n-$3.txt" "$TMP/n-$3.md"; }
v 1 "'no tools' next to 'none' lines is a contradiction" notools
has "      says so" "which means they were read"
v 1 "a web search that timed out once must be run again" once
v 0 "      one that timed out twice is closed" twice
v 0 "index.php?title= is a page" wiki
v 1 "google.com/maps/search/ is a search, not a finding" maps
has "      asks for the page" "has no link to the found page"
v 1 "a link only inside an HTML comment is not in the report" comment
v 1 "      nor inside one that is never closed" open-comment
v 1 "links: cut at the apostrophe, it is another page" apostrophe
v 0 "      whole, it is the same" apostrophe-same
v 0 "      a closing quote is not part of the address" quoted
v 1 "links: another port is another site" port
v 0 "      the usual port is no difference" port-usual
v 1 "links: a final ! belongs to the page name" bang
v 0 "      whole, it is the same" bang-same
v 0 "      a ! that ends the sentence is not part of the address" bang-sentence
v 1 "links: ?ID= and ?id= differ" param
expect 2 "a deeply nested ledger header is refused" "$PY" "$S/variants.py" --verify "$TMP/n-deep.txt"
lacks "      without a traceback" "Traceback"
expect 0 "log: a cut-off search" "$PY" "$S/variants.py" --check "$TMP/l-cut.csv"
has "      stays out of the totals" "USPTO: 1 run, 12 results returned, 5 opened"
expect 0 "log: only a web search ran" "$PY" "$S/variants.py" --check "$TMP/l-web.csv"
has "      no register was searched" "No register was searched"
expect 0 "log: a register search ran" "$PY" "$S/variants.py" --check "$TMP/l-reg.csv"
lacks "      no such warning" "No register was searched"
expect 1 "log: text after the date" "$PY" "$S/variants.py" --check "$TMP/l-date.csv"
expect 1 "log: a day that does not exist" "$PY" "$S/variants.py" --check "$TMP/l-day.csv"
expect 0 "log: a name such as =1+1" "$PY" "$S/variants.py" "=1+1" --countries uk --log "$TMP/l-formula.csv"
expect 1 "      starts no cell as a formula" grep -qE '(^|,)"?[=+@-]' "$TMP/l-formula.csv"
expect 0 "      and is still there as text" grep -q "'=1+1" "$TMP/l-formula.csv"

echo "== 2.4.5: links, reasons, registers and stores are read by fixed rules, not by likeness"
"$PY" - "$S" "$TMP" <<'PYEOF246'
import sys
sys.path.insert(0, sys.argv[1]); sys.dont_write_bytecode = True
import places
tmp = sys.argv[2]
kind, rows = places.plan("Bright Harbour", "software", "app", ["uk"])
def led(change, extra=""):
    out = []
    for r in rows:
        r = dict(r)
        if r["outcome"] == "?":
            r["outcome"], r["seen"] = "none", "read"
        change(r)
        out.append(r)
    return places.ledger_text("bright harbour", kind, out, {"name": "Bright Harbour", "kind": "software", "what": "app",
                                                              "countries": ["uk"], "stores": []}) + extra
nc = "\n".join(places.nc_line(r) for r in rows if r["outcome"] != "?")
def pair(tag, ledger, report):
    open("%s/s-%s.txt" % (tmp, tag), "w", encoding="utf-8").write(ledger)
    open("%s/s-%s.md" % (tmp, tag), "w", encoding="utf-8").write("# R\n\n" + report + "\n\n" + nc + "\n")
def reason(place, why):
    def f(r):
        if r["place"].startswith(place):
            r["outcome"], r["seen"] = "not checked", why
    return f
WEB, SHOP = "web search, name + what", "Gumroad shop"
for tag, place, why in (
        ("again", WEB, "Timed out once, did not try again"),
        ("no403", WEB, "The site did not return 403, I skipped it"),
        ("never", WEB, "the person never declined, I did not ask"),
        ("failed-twice", WEB, "failed twice: HTTP 502 both times"),
        ("no-tool", WEB, "no web-search tool: this session has page fetch only"),
        ("refused", WEB, "Site refused: 429"),
        ("declined", WEB, "the person declined: wants it kept quiet until launch")):
    pair(tag, led(reason(place, why)), "- web search, name + what it is: " + why)
# an address: more than half must be read unless the reason is one of the fixed openings
def many(why):
    def f(r):
        if r["outcome"] == "none" and r["address"].startswith("http"):
            r["outcome"], r["seen"] = "not checked", why
    return f
for tag, why in (("addr-loose", "no 403 here, the download just failed"), ("addr-refused", "site refused: 403")):
    text = led(many(why))
    pair(tag, text, "\n".join(places.nc_line(dict(zip(("outcome", "place", "address", "seen"), l.split(" | ", 3))))
                              for l in text.splitlines() if l.startswith("not checked | ")))
same = lambda r: None
found = lambda link: "found | a page | - | Bright Harbour, someone %s\n" % link
for tag, link, cited in (
        ("apos-cut", "https://a.example/brands/James'/products", "https://a.example/brands/James"),
        ("apos-whole", "https://a.example/brands/James'/products", None),
        ("port0", "https://a.example:0/a", "https://a.example/a"),
        ("paren-cut", "https://a.example/wiki/Alpha_(film)", "https://a.example/wiki/Alpha_(film"),
        ("paren-whole", "https://a.example/wiki/Alpha_(film)", "See https://a.example/wiki/Alpha_(film)."),
        ("paren-markdown", "https://a.example/wiki/Alpha_(film)", "[the film](https://a.example/wiki/Alpha_(film))"),
        ("markdown-twice", "https://a.example/bh", "[https://a.example/bh](https://a.example/bh)"),
        ("brackets", "https://a.example/bh", "(see https://a.example/bh), [https://a.example/bh]."),
        ("ref", "https://a.example/item?ref=1", "https://a.example/item?ref=2"),
        ("uo-elsewhere", "https://a.example/item?uo=4", "https://a.example/item?uo=5"),
        ("uo-store", "https://apps.apple.com/gb/app/bright-harbour/id1234567890?uo=4", "https://apps.apple.com/gb/app/bright-harbour/id1234567890"),
        ("tracking", "https://a.example/item?id=7", "https://www.a.example/item?utm_source=x&id=7&fbclid=y&gclid=z"),
        ("stop-in-name", "https://a.example/wiki/Acme_Inc.", "https://a.example/wiki/Acme_Inc"),
        ("stop-in-name-same", "https://a.example/wiki/Acme_Inc.", "https://a.example/wiki/Acme_Inc."),
        ("stop-after", "https://a.example/bh", "It is at https://a.example/bh."),
        ("backslash", "https://a.example/a", "https://a.example/a\\b"),
        ("cell", "https://a.example/bh", "|https://a.example/bh|"),
        ("login", "https://a.example/bh", "https://someone@a.example/bh"),
        ("ledger-bracket", "(https://a.example/bh)", "https://a.example/bh")):
    pair(tag, led(same, found(link)), cited or link)
head = "date_run,source,query_or_image,filters,total_results,results_opened,status,notes\n"
for tag, source in (("words", "web search for trademarks"), ("bare", "IPOS"), ("marked", "register: IPOS"),
                    ("template", "USPTO trademark search"), ("monitor", "madrid monitor"), ("empty-mark", "register:")):
    open("%s/r-%s.csv" % (tmp, tag), "w").write(head + "2026-12-28,%s,Amber,,1,1,run,\n" % source)
PYEOF246
w() { expect "$1" "$2" "$PY" "$S/variants.py" --verify "$TMP/s-$3.txt" "$TMP/s-$3.md"; }
w 1 "reason: 'timed out once, did not try again' is not a second try" again
has "      the check prints the openings it takes" "'failed twice' or 'timed out twice'"
has "      all of them" "'the person declined', 'denied by permission', 'site refused', 'no web-search tool'"
w 1 "reason: naming 403 while saying it did not happen is no refusal" no403
w 1 "reason: 'the person never declined' is no refusal" never
w 0 "reason: 'failed twice: ...' closes a web search" failed-twice
w 0 "reason: 'no web-search tool: ...' closes it" no-tool
w 0 "reason: 'Site refused: 429' closes it, capitals aside" refused
w 0 "reason: 'the person declined: ...' closes it" declined
w 1 "reason: addresses left unread with loose wording" addr-loose
has "      says which openings pass" "passes when the reason starts with 'the person declined' or 'denied by permission' or 'site refused'"
w 0 "reason: the same addresses, each 'site refused: 403'" addr-refused
expect 0 "the ledger itself lists the openings" "$PY" "$S/variants.py" "Bright Harbour" --kind software --countries uk --ledger "$TMP/ledger-openings.txt"
expect 0 "      for any place" grep -q "'the person declined', 'denied by permission', 'site refused', 'for the person to open'" "$TMP/ledger-openings.txt"
expect 0 "      and for a web search" grep -q "'no web-search tool', 'failed twice', 'timed out twice'" "$TMP/ledger-openings.txt"
w 1 "links: cut at an apostrophe before a slash, it is another page" apos-cut
w 0 "      whole, it is the same" apos-whole
w 1 "links: port 0 is not the usual port" port0
w 1 "links: without its closing bracket, it is another page" paren-cut
w 0 "      whole, with the sentence's full stop after it, it is the same" paren-whole
w 0 "      and inside a markdown link" paren-markdown
w 0 "links: a markdown link whose text is the address" markdown-twice
w 0 "links: brackets around a link are not part of it" brackets
w 1 "links: ?ref=1 and ?ref=2 are two records" ref
w 1 "links: ?uo= counts on any site" uo-elsewhere
w 0 "      but not on Apple's stores, where it only says where the visitor came from" uo-store
w 0 "links: utm_, fbclid and gclid are left out, www. and the order too" tracking
w 1 "links: a full stop that belongs to the page name is kept" stop-in-name
w 0 "      cited with it, it is the same" stop-in-name-same
w 0 "      a full stop after a link in the report ends the sentence" stop-after
w 1 "links: a backslash does not end a link" backslash
w 0 "links: the bars of a table cell are not part of it" cell
w 1 "links: a login in the address makes it another address" login
w 1 "links: in the ledger a link is read whole, bracket and all" ledger-bracket
has "      and the check says so" "read whole, up to the next space"
c() { expect 0 "$1" "$PY" "$S/variants.py" --check "$TMP/r-$2.csv"; }
c "log: 'web search for trademarks' is a web search" words
has "      no register was searched" "No register was searched"
c "log: a register this script does not name, unmarked" bare
has "      not counted" "No register was searched"
has "      and the check says how to mark it" "write the source as 'register: <office>'"
c "log: the same register, marked" marked
lacks "      counts" "No register was searched"
c "log: a source name from the log template" template
lacks "      counts" "No register was searched"
c "log: another, capitals aside" monitor
lacks "      counts" "No register was searched"
c "log: the mark without an office" empty-mark
has "      does not count" "No register was searched"
expect 0 "--store chooses the app stores" "$PY" "$S/variants.py" "Amber" --kind software --countries us --store de
has "      the German one" "country=de"
lacks "      and not the US one" "country=us"
expect 0 "--store does not move the map" "$PY" "$S/variants.py" "Amber" --kind local --what cafe --countries us eu --store de
has "      the US is still searched" "search?q=amber&countrycodes=us"
has "      and so is the map without a country limit" "search?q=amber&format=jsonv2"
lacks "      no map search for the store's country" "countrycodes=de"
expect 0 "the reference says the same about reasons" grep -q "starts with one of" "$ROOT/references/search.md"
expect 0 "      about links" grep -q "read whole, up to the next space" "$ROOT/references/search.md"
expect 0 "      about --store" grep -q "The map follows \`--countries\`" "$ROOT/references/search.md"
expect 0 "      and about register rows in a log" grep -q "register: <office>" "$ROOT/references/search.md"

echo
echo "passed $pass, wrong $fail, skipped groups $skip"
[ "$fail" = 0 ]
