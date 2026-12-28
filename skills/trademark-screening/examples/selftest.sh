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
TMP="$(mktemp -d "${TMPDIR:-/tmp}/tm-selftest.XXXXXX")"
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
expect 0 "      first block is the own-market one, registers second" sh -c "grep -n 'FIRST\\|THEN the registers' '$TMP/plan.txt' | head -1 | grep -q FIRST"
expect 0 "      at most ten US register queries, plus the dead-mark one" sh -c "test \$(grep -c 'LD:\\|DS:' '$TMP/plan.txt') -le 11"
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
expect 2 "bad:  a file that is not a log" "$PY" "$S/variants.py" --check "$HERE/mark.svg"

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
expect 0 "      7: at most 12 addresses to open, web searches apart" sh -c "test \$(grep -c '^? | [^|]* | http' '$TMP/ledger.txt') -le 12"
expect 0 "good: 1: a name typed in lowercase is searched with a capital" "$PY" "$S/variants.py" "kwikfix" --kind software --countries uk
has "      capitalised" '[ 1] web search, the name alone     "Kwikfix"'
expect 0 "      register syntax stays lowercase" "$PY" "$S/variants.py" "Kwikfix" --countries us
has "      lowercase term after the tag" "CM:kw*kf*x AND LD:true"
expect 0 "good: 5: --classes accepts commas" "$PY" "$S/variants.py" "Kwikfix" --classes 9,42 --countries us
has "      both classes used" "IC:(009 042)"
expect 0 "good: 5: commas and spaces mixed" "$PY" "$S/variants.py" "Kwikfix" --classes "9, 42" 35 --countries us
has "      three classes" "CC:009 OR CC:042 OR CC:035"
expect 2 "bad:  5: a class that is not a number" "$PY" "$S/variants.py" "Kwikfix" --classes nine
expect 0 "      at most 15 lines to do, web searches included" sh -c "test \$(grep -c '^? | ' '$TMP/ledger.txt') -le 15"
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
has "      says to put it back" "a planned line was deleted"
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
expect 0 "good: 7: a domain cited by its name alone counts as named" sh -c "sed 's#^none | .com domain | \\(.*\\) | .*#found | .com domain | \\1 | registered 2019#' '$TMP/led-good.txt' > '$TMP/led-dom.txt'; sed 's#^No company of this name#Domains: brightharbour.com registered 2019. No company of this name#' '$TMP/rep-good.md' > '$TMP/rep-dom.md'; '$PY' '$S/variants.py' --verify '$TMP/led-dom.txt' '$TMP/rep-dom.md'"
expect 0 "good: ledger alone passes, with a note that the report was not checked" "$PY" "$S/variants.py" --verify "$TMP/led-good.txt"
has "      note" "no report was given"
has "      7: prints the ready 'Not checked' lines" "- Gumroad shop: https://brightharbour.gumroad.com (timed out twice)"
expect 2 "bad:  a file that is not a ledger" "$PY" "$S/variants.py" --verify "$HERE/mark.svg" "$TMP/rep-good.md"
expect 1 "bad:  report file missing" "$PY" "$S/variants.py" --verify "$TMP/led-good.txt" "$TMP/no-such-report.md"

echo "== fees.py"
expect 0 "good: two classes" "$PY" "$S/fees.py" --classes 2 --us-intent-to-use
has "      UK two classes = GBP 265" "GBP    265"
has "      US two classes with statement of use = USD 1000" "USD   1000"
has "      attorney cost shown as not included" "not included"
expect 2 "bad:  zero classes" "$PY" "$S/fees.py" --classes 0
expect 2 "bad:  more surcharged classes than classes" "$PY" "$S/fees.py" --classes 1 --us-freeform 2

echo "== deadlines.py"
expect 0 "good: UK publication date" "$PY" "$S/deadlines.py" --office uk --event published=2027-12-31 --ics "$TMP/uk.ics"
has "      2 months from 31 Dec lands on the last day of February" "2028-02-29"
expect 0 "      calendar file has an event" grep -q "BEGIN:VEVENT" "$TMP/uk.ics"
expect 2 "bad:  impossible date" "$PY" "$S/deadlines.py" --office uk --event published=2027-02-30
expect 2 "bad:  event the office does not have" "$PY" "$S/deadlines.py" --office uk --event notice_of_allowance=2027-01-01
expect 2 "bad:  will not overwrite an existing calendar" "$PY" "$S/deadlines.py" --office uk --event published=2027-12-31 --ics "$TMP/uk.ics"

echo "== mark_image.py / silhouette.py (need a renderer)"
# The JPG copy needs sips (macOS) or ImageMagick. Without either the PNG is still written and
# mark_image.py says so with exit 3, so that is the right answer on such a machine.
JPG=3; { command -v sips || command -v magick; } >/dev/null 2>&1 && JPG=0
if "$PY" "$S/render.py" --which >/dev/null 2>&1; then
  expect $JPG "good: filing image from an SVG" "$PY" "$S/mark_image.py" "$HERE/mark.svg" --out "$TMP/filing"
  expect 0 "      PNG written" test -s "$TMP/filing/mark-on-white.png"
  expect 2 "bad:  white-only artwork gives a blank filing image" "$PY" "$S/mark_image.py" "$HERE/white-only.svg" --out "$TMP/filing2"
  expect 2 "bad:  XML entity declarations are refused" "$PY" "$S/mark_image.py" "$HERE/entity-bomb.svg" --out "$TMP/filing3"
  expect 2 "bad:  output folder that holds the input is refused" "$PY" "$S/mark_image.py" "$HERE/mark.svg" --out "$HERE"
  expect 1 "red:  mirrored copy of the mark is flagged as close" "$PY" "$S/silhouette.py" "$HERE/mark.svg" "$HERE/mark-mirrored.svg"
  expect 0 "good: a different mark is not flagged" "$PY" "$S/silhouette.py" "$HERE/mark.svg" "$HERE/other-mark.svg"
  expect $JPG "broken browser (simulated): mark_image.py falls through to the built-in renderer" env LOGO_BROWSER=/usr/bin/false "$PY" "$S/mark_image.py" "$HERE/mark.svg" --out "$TMP/filing-b"
  expect 0 "      PNG written" test -s "$TMP/filing-b/mark-on-white.png"
  expect 1 "broken browser (simulated): silhouette.py still flags the mirrored copy" env LOGO_BROWSER=/usr/bin/false "$PY" "$S/silhouette.py" "$HERE/mark.svg" "$HERE/mark-mirrored.svg"
  expect 3 "no renderer (simulated): mark_image.py exits 3" env LOGO_RENDERER=none "$PY" "$S/mark_image.py" "$HERE/mark.svg" --out "$TMP/filing-none"
  expect 3 "no renderer (simulated): silhouette.py exits 3" env LOGO_RENDERER=none "$PY" "$S/silhouette.py" "$HERE/mark.svg" "$HERE/other-mark.svg"
else
  skip=1; echo "SKIP  no renderer on this machine: mark_image.py and silhouette.py were NOT tested"
  expect 3 "      mark_image.py reports the missing renderer with exit 3" "$PY" "$S/mark_image.py" "$HERE/mark.svg" --out "$TMP/filing"
fi

echo "== 2.2.1: findings of the independent review (each check fails on 2.2.0)"
B="env LOGO_RENDERER=builtin"
# -- class 1: no write goes through a link, no input is overwritten
mkdir -p "$TMP/w1/out" "$TMP/w1/in"; cp "$HERE/mark.svg" "$TMP/w1/in/mark.svg"; cp "$HERE/mark.svg" "$TMP/w1/keep.svg"
echo precious > "$TMP/w1/precious.txt"; cp "$TMP/w1/precious.txt" "$TMP/w1/precious.copy"
ln -s "$TMP/w1/in/mark.svg" "$TMP/w1/out/mark-on-white.png"; ln -s "$TMP/w1/precious.txt" "$TMP/w1/out/mark-black.svg"
$B "$PY" "$S/mark_image.py" "$TMP/w1/in/mark.svg" --out "$TMP/w1/out" --black --force >/dev/null 2>&1
expect 0 "P1 files: a link in the result folder does not lead to the original" same "$TMP/w1/in/mark.svg" "$TMP/w1/keep.svg"
expect 0 "P1 files: nor to any other file" same "$TMP/w1/precious.txt" "$TMP/w1/precious.copy"
ln -s "$TMP/w1/precious.txt" "$TMP/w1/ledger.txt"
"$PY" "$S/variants.py" "Bright Harbour" --ledger "$TMP/w1/ledger.txt" --force >/dev/null 2>&1
expect 0 "P1 files: the ledger replaces a link, it does not write through it" same "$TMP/w1/precious.txt" "$TMP/w1/precious.copy"
ln -s "$TMP/w1/precious.txt" "$TMP/w1/cal.ics"
"$PY" "$S/deadlines.py" --office uk --event published=2027-12-31 --ics "$TMP/w1/cal.ics" --force >/dev/null 2>&1
expect 0 "P1 files: the calendar file likewise" same "$TMP/w1/precious.txt" "$TMP/w1/precious.copy"
ln -s "$TMP/w1/in" "$TMP/w1/linked-out"
expect 2 "P1 files: a result folder that is a link to the input's folder is refused" $B "$PY" "$S/mark_image.py" "$TMP/w1/in/mark.svg" --out "$TMP/w1/linked-out" --force
expect 2 "P1 files: render.py will not write onto its input, --force or not" $B "$PY" "$S/render.py" "$TMP/w1/in/mark.svg" --out "$TMP/w1/in/mark.svg" --force
expect 0 "      and the input is intact" same "$TMP/w1/in/mark.svg" "$TMP/w1/keep.svg"
# -- class 2: untrusted pictures are bounded
"$PY" - "$HERE" "$TMP" <<'PYEOF3'
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import fuzz
tmp = sys.argv[2]
open(tmp + "/bomb.png", "wb").write(fuzz.png(2, 2, raw=b"\x00" * (60 << 20)))        # 2x2 header, 60 MB of pixels
open(tmp + "/bomb.svg", "wb").write(fuzz.bomb_svg(24, 2))                             # 24 nested <use> pairs: 16 million shapes
open(tmp + "/alpha.svg", "w").write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
                                    '<rect width="10" height="10" fill="#00000000"/><rect width="10" height="10" fill="rgba(0,0,0,0)"/></svg>')
open(tmp + "/alpha2.svg", "w").write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
                                     '<rect width="10" height="10" fill="#ff000000"/><circle cx="5" cy="5" r="2" fill="#0000ff"/></svg>')
PYEOF3
expect 2 "P1 images: a PNG whose data outgrows its header is refused" within 20 $B "$PY" "$S/mark_image.py" "$TMP/bomb.png" --out "$TMP/i1"
has "      says why" "does not match"
expect 2 "P1 images: an SVG that multiplies itself through <use> is refused at once" within 20 $B "$PY" "$S/mark_image.py" "$TMP/bomb.svg" --out "$TMP/i2"
has "      says why" "<use>"
expect 2 "P2 images: no canvas taller than the limit (--height is gone)" within 20 $B "$PY" "$S/render.py" "$HERE/mark.svg" --size 64 --height 100000 --out "$TMP/tall.png"
expect 2 "      --size over 4096 refused" $B "$PY" "$S/render.py" "$HERE/mark.svg" --size 4097 --out "$TMP/big.png"
# -- class 3: what cannot be drawn truthfully is refused, not drawn wrongly
expect 2 "P2 picture: fully transparent shapes are not painted solid" $B "$PY" "$S/mark_image.py" "$TMP/alpha.svg" --out "$TMP/i3"
$B "$PY" "$S/mark_image.py" "$TMP/alpha2.svg" --out "$TMP/i4" --black >/dev/null 2>&1
expect 0 "P2 picture: --black leaves an invisible shape invisible" grep -q 'fill="none"' "$TMP/i4/mark-black.svg"
expect 2 "P3 picture: the circle crop that PNG input ignored is gone" $B "$PY" "$S/render.py" "$HERE/mark.svg" --circle --out "$TMP/c.png"
expect 0 "P3 picture: silhouette --json prints JSON and nothing else" sh -c "$B '$PY' '$S/silhouette.py' '$HERE/mark.svg' '$HERE/other-mark.svg' --json 2>/dev/null | '$PY' -c 'import json,sys; json.load(sys.stdin)'"
# -- class 4: deadlines and fees
expect 2 "P2 fees: a negative count is refused" "$PY" "$S/fees.py" --classes 2 --us-freeform -1
expect 2 "P2 fees: a sixth extension does not exist" "$PY" "$S/fees.py" --classes 1 --us-intent-to-use --us-extensions 6
expect 0 "P2 fees: five extensions are allowed" "$PY" "$S/fees.py" --classes 1 --us-intent-to-use --us-extensions 5
has "P2 fees: combined declaration and renewal late costs USD 200 a class" "USD 200 more per class"
has "P2 fees: UK restoration is on top of the renewal fee" "on top of the renewal fee"
has "      EU figures say they were not re-read" "NOT re-read on 2026-12-28"
expect 0 "P1 dates: a US registration through Madrid has its own event" "$PY" "$S/deadlines.py" --office us --event registered_madrid=2027-06-01 --event office_action_madrid=2027-01-15
has "      Section 71 declaration, not Section 8" "Section 71 declaration"
has "      renewal is at WIPO" "renewed at WIPO"
has "      office action: six months" "2027-07-15"
expect 0 "P2 dates: revival runs from the notice of abandonment" "$PY" "$S/deadlines.py" --office us --event notice_of_abandonment=2027-01-31 --event abandoned=2027-01-31
has "      two months from the notice" "2027-03-31"
has "      six months is the outer limit when no notice came" "2027-07-31"
expect 2 "P2 dates: a year that overflows the calendar is refused, not a crash" "$PY" "$S/deadlines.py" --office us --event registered=9995-01-01
expect 0 "P2 tables: US grace fee in the reference" grep -q "Sections 8 and 9 together: +\$200 per class" "$ROOT/references/filing-us.md"
expect 0 "P2 tables: UK restoration in the reference" grep -q "plus the renewal fee" "$ROOT/references/filing-uk.md"
expect 0 "P1 tables: Madrid path in the US reference" grep -q "registered_madrid" "$ROOT/references/filing-us.md"
expect 0 "      EU rows marked as not re-read" grep -q "not re-read on 2026-12-28" "$ROOT/references/costs-and-timelines.md"
# -- class 5: the search plan and its check
expect 0 "P2 plan: a name with an accent keeps it" "$PY" "$S/variants.py" "Café Luna" --kind goods --what coffee --countries uk
has "      in the web search" '[ 1] web search, the name alone     "Café Luna"'
has "      in a search address" "search=caf%C3%A9+luna"
has "      and is also searched without it" '"Cafe Luna"'
lacks "      never cut short to 'caf'" '"Caf Luna"\|caf+luna\|/cafluna'
expect 0 "P2 plan: a name in Cyrillic is planned, not refused" "$PY" "$S/variants.py" "Сокол" --kind software --countries us
has "      searched as written" '"Сокол"'
has "      domain in the registry's form" "xn--j1achbm.com"
has "      Latin-only places are named as not checked" "take Latin letters only"
expect 0 "P2 plan: EU market" "$PY" "$S/variants.py" "Bright Harbour" --kind software --countries eu
has "      real store codes" "country=de"
has "      and says which were chosen" "the German and French ones are used"
lacks "      no placeholder left in an address" "<country code>"
expect 0 "P2 plan: no country at all" "$PY" "$S/variants.py" "Bright Harbour" --kind media
lacks "      no placeholder either" "<country code>"
expect 0 "      --store names the stores" "$PY" "$S/variants.py" "Bright Harbour" --kind software --countries eu --store es
has "      Spanish store" "country=es"
expect 0 "P2 plan: the dead-mark query is never cut off" "$PY" "$S/variants.py" "Bright Harbour" --classes 9 42 --countries us
has "      present" 'CM:"bright harbour" AND LD:false'
"$PY" - "$TMP" <<'PYEOF4'
import sys
tmp = sys.argv[1]
good = open(tmp + "/led-good.txt", encoding="utf-8").read().splitlines()
def swap(fn):
    return "\n".join(fn(l) for l in good) + "\n"
def parts(l):
    return l.split(" | ", 3)
# the person said no to web searches: a legitimate outcome
open(tmp + "/led-declined.txt", "w", encoding="utf-8").write(swap(lambda l: "not checked | %s | %s | the person declined: asked not to put the name into a search engine before launch"
     % tuple(parts(l)[1:3]) if " | web search" in l and not l.startswith("#") else l))
open(tmp + "/led-hook.txt", "w", encoding="utf-8").write(swap(lambda l: "not checked | %s | %s | denied by permission: web search is blocked in this workspace"
     % tuple(parts(l)[1:3]) if " | web search" in l and not l.startswith("#") else l))
# every site refused: also legitimate
open(tmp + "/led-refused.txt", "w", encoding="utf-8").write(swap(lambda l: "not checked | %s | %s | site refused: HTTP 403"
     % tuple(parts(l)[1:3]) if l.startswith(("none | ", "found | ")) and parts(l)[2].startswith("http") else l))
# a namesake seen in a store search, written down without the link of its own page
store = swap(lambda l: "found | %s | %s | Bright Harbour Invoices by Example Ltd" % tuple(parts(l)[1:3]) if l.startswith("none | App Store") else l)
open(tmp + "/led-store.txt", "w", encoding="utf-8").write(store)
linked = store.replace("Bright Harbour Invoices by Example Ltd\n", "Bright Harbour Invoices by Example Ltd, https://apps.apple.com/gb/app/bright-harbour/id1234567890\n")
open(tmp + "/led-store-linked.txt", "w", encoding="utf-8").write(linked)
rep = open(tmp + "/rep-good.md", encoding="utf-8").read()
open(tmp + "/rep-searchurl.md", "w", encoding="utf-8").write(rep + "\nSearch run: https://itunes.apple.com/search?term=bright+harbour&country=gb&entity=software&limit=10\n")
open(tmp + "/rep-named.md", "w", encoding="utf-8").write(rep + "\nApp: https://apps.apple.com/gb/app/bright-harbour/id1234567890\n")
PYEOF4
expect 0 "P1 check: the person's refusal of web searches is a legitimate outcome" "$PY" "$S/variants.py" --verify "$TMP/led-declined.txt"
has "      and the report must open with it" "no web search was run"
expect 0 "P1 check: so is a denial by a hook or permission" "$PY" "$S/variants.py" --verify "$TMP/led-hook.txt"
expect 0 "P1 check: sites that refuse are not held against the search" "$PY" "$S/variants.py" --verify "$TMP/led-refused.txt"
expect 1 "      asking for consent instead of searching still fails" "$PY" "$S/variants.py" --verify "$TMP/led-noweb.txt"
has "      and the message says what a real refusal looks like" "the person declined: <their words>"
expect 1 "P2 check: a finding without the link of its own page is not accepted" "$PY" "$S/variants.py" --verify "$TMP/led-store.txt" "$TMP/rep-searchurl.md"
has "      the search address is not the finding" "the search, not the finding"
expect 1 "P2 check: citing the search address does not name the finding" "$PY" "$S/variants.py" --verify "$TMP/led-store-linked.txt" "$TMP/rep-searchurl.md"
has "      names the page to add" "apps.apple.com/gb/app/bright-harbour/id1234567890"
expect 0 "      the finding's own link does" "$PY" "$S/variants.py" --verify "$TMP/led-store-linked.txt" "$TMP/rep-named.md"
# -- class 6: every command the references show can be run
"$PY" - "$ROOT" "$TMP" "$PY" "$HERE" <<'PYEOF5' >"$TMP/examples.txt" 2>&1
import glob, os, re, shlex, subprocess, sys
root, tmp, py, here = sys.argv[1:5]
subs = [("<us|uk|eu|madrid>", "uk"), ("name=YYYY-MM-DD", "published=2027-03-01"), ("YYYY-MM-DD", "2027-03-01"), ("<date>", "2027-03-01"),
        ("--classes N", "--classes 2"), ("software|goods|local|media", "software"), ('"<name>"', '"Bright Harbour"'),
        ('"<what is sold>"', '"invoicing app"'), ("<temp file>", tmp + "/ex-ledger.txt"), ("file.ics", tmp + "/ex.ics"),
        ("ours.svg", here + "/mark.svg"), ("theirs.png", here + "/other-mark.svg"), ("...", "")]
bad = n = 0
for path in sorted(glob.glob(root + "/references/*.md")) + [root + "/SKILL.md"]:
    for cmd in re.findall(r"`(scripts/\w+\.py [^`]*)`", open(path, encoding="utf-8").read()):
        line = cmd
        for a, b in subs:
            line = line.replace(a, b)
        if "<" in line or "--verify" in line:
            continue
        for f in (tmp + "/ex-ledger.txt", tmp + "/ex.ics"):
            if os.path.exists(f):
                os.remove(f)
        n += 1
        argv = [py, os.path.join(root, shlex.split(line)[0])] + shlex.split(line)[1:]
        r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120, env=dict(os.environ, LOGO_RENDERER="builtin"))
        if r.returncode not in (0, 1) or b"usage:" in r.stdout[:200]:
            bad += 1
            print("does not run (%s): %s  [exit %d] %s" % (os.path.basename(path), cmd, r.returncode, r.stdout.decode("utf-8", "replace").strip().splitlines()[-1][:120]))
print("examples run: %d, broken: %d" % (n, bad))
sys.exit(1 if bad or not n else 0)
PYEOF5
expect 0 "P3 examples: every script command shown in the references and SKILL.md runs" sh -c "tail -1 '$TMP/examples.txt' | grep -q 'broken: 0'"
cat "$TMP/examples.txt" | sed 's/^/        /'

echo "== damaged and random inputs (examples/fuzz.py)"
expect 0 "every script either works or refuses with a message: no traceback, hang, stray write or changed input" "$PY" "$HERE/fuzz.py" --scripts "$S"
sed -n '1p;$p' "$TMP/out.txt" | sed 's/^/        /'

echo "== the fixed report form"
F="$ROOT/assets/report-form.md"
expect 0 "form has its five sections in order" sh -c "grep -n '^## ' '$F' | cut -d' ' -f2 | tr -d '\n' | grep -q '^1.2.3.4.5.$'"
expect 0 "hits table asks for number, owner, status, classes, link" grep -q "| Name | Where found | Record no. | Owner | Status | Classes / goods | Link | Opened or quoted | Risk |" "$F"
expect 0 "searches table present" grep -q "| Query | Where | Result |" "$F"
expect 0 "SKILL.md requires the form" grep -q "assets/report-form.md\`: required" "$ROOT/SKILL.md"
K="$ROOT/SKILL.md"
expect 0 "SKILL.md: the job table has its seven rows" sh -c "[ \$(grep -cE '^\| (Name or logo check|Judge hits handed over|Out-of-date hit|Descriptive name; filing plan|\"Just confirm it\", in a hurry|Cost or deadline|Filing pack) \|' '$K') = 7 ]"
expect 0 "      the table comes before the order of work" sh -c "[ \$(grep -n '^## Which job is this' '$K' | cut -d: -f1) -lt \$(grep -n '^## Order of work' '$K' | cut -d: -f1) ]"
expect 0 "      only the first row names the form" sh -c "[ \$(grep -c '^| .*report-form' '$K') = 1 ]"
expect 0 "      a requested length wins" grep -q "length the person asked for always wins" "$K"
expect 0 "      US attorney point is in the plan row" sh -c "grep '^| Descriptive name' '$K' | grep -q 'US-licensed attorney'"
expect 0 "      statement-of-use fee is in the plan row" sh -c "grep '^| Descriptive name' '$K' | grep -q 'statement of use'"
expect 0 "      logo application point is in the plan row" sh -c "grep '^| Descriptive name' '$K' | grep -q 'protects the picture'"
expect 0 "      deciding hit: live record and site, in the judging row" sh -c "grep '^| Judge hits' '$K' | grep -q 'live record'"
expect 0 "      last step: reread for contradictions" grep -q "Last step, every job: reread once" "$K"
expect 0 "      the 44(e) basis the table names is in the US reference with its official page" sh -c "grep -q '§44(e)' '$ROOT/references/filing-us.md' && grep -q 'uspto.gov/trademarks/apply/basis' '$ROOT/references/filing-us.md'"
expect 0 "      ordinary procedure dates: explained in assess.md with a source" grep -q "Ordinary procedure is not a warning sign" "$ROOT/references/assess.md"
expect 0 "      SKILL.md has not grown (v2.0.0 was 9,274 bytes)" sh -c "[ \$(wc -c < '$K') -le 9274 ]"
expect 0 "      step 1: every address on the plan" grep -q "every address it lists" "$K"
expect 0 "      'none' names its limit" grep -q '"None" always names its limit' "$K"
expect 0 "      the final check is the last step of a name check" grep -q "variants.py --verify <ledger> <draft>" "$K"
expect 0 "      version 2.2.1" grep -q 'version: "2.2.1"' "$K"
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

echo
echo "passed $pass, wrong $fail, skipped groups $skip"
[ "$fail" = 0 ]
