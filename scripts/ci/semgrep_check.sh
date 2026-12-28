#!/bin/sh
# Scan the whole repository with Semgrep. Exit 0 = clean, 1 = findings, 2 = the scan cannot be trusted.
# A scan that looked at nothing also ends "clean", so two things are checked first: a file with a known
# bad line is reported, and the real scan read at least one Python, shell and workflow file.
# INFO findings (style, such as unquoted variables in self-tests) are not counted.
cd "$(dirname "$0")/../.." || exit 2
SEMGREP=${SEMGREP:-semgrep}
T=$(mktemp -d) || exit 2
trap 'rm -rf "$T"' EXIT
scan() { # scan <json file> <path...>
  out=$1; shift
  "$SEMGREP" scan --metrics off --disable-version-check --config p/python --config p/javascript --config r/bash \
    --config p/github-actions --severity WARNING --severity ERROR --json --output "$out" "$@" >"$T/log" 2>&1 \
    || { cat "$T/log"; echo "Semgrep itself failed"; exit 2; }
}

mkdir "$T/canary"
printf 'import subprocess, sys\nsubprocess.run(sys.argv[1], shell=True)\n' >"$T/canary/bad.py"
scan "$T/canary.json" "$T/canary"
scan "$T/repo.json" .

python3 - "$T/canary.json" "$T/repo.json" <<'PY'
import json, sys
canary, repo = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:])
if not canary["results"]:
    sys.exit(print("The known bad line was not reported: the rules did not load") or 2)
files = repo["paths"]["scanned"]
for suffix in (".py", ".sh", ".yml"):
    if not any(f.endswith(suffix) for f in files):
        sys.exit(print("No %s file was scanned" % suffix) or 2)
if repo["errors"]:
    sys.exit(print("Scan errors:", json.dumps(repo["errors"])[:1500]) or 2)
for r in repo["results"]:
    print("%s:%d: %s %s\n    %s" % (r["path"], r["start"]["line"], r["extra"]["severity"], r["check_id"].split(".")[-1],
                                  r["extra"]["message"][:300].replace("\n", " ")))
print("%d files scanned, %d findings" % (len(files), len(repo["results"])))
sys.exit(1 if repo["results"] else 0)
PY
