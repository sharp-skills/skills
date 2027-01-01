#!/bin/sh
# Scan the whole repository with Semgrep. Exit 0 = clean, 1 = findings, 2 = the scan cannot be trusted.
#   sh scripts/ci/semgrep_check.sh [repository]      (default: the one this file is in)
# A scan that skipped files also ends "clean", so two things are checked before the result is believed:
#   - a file with a known bad line is reported (the rules did load);
#   - every program file git knows about was scanned: the list Semgrep reports is compared with
#     `git ls-files`, name by name. One file left out, by .semgrepignore, by a size limit or by
#     Semgrep's own defaults, is exit 2. There is no list of allowed omissions.
# Program files: the extensions below, and files without one of them that start with "#!".
# INFO findings (style, such as unquoted variables in self-tests) are not counted.
cd "${1:-$(dirname "$0")/../..}" || exit 2
SEMGREP=${SEMGREP:-semgrep}
T=$(mktemp -d) || exit 2
trap 'rm -rf "$T"' EXIT
scan() { # scan <json file> <path...>
  out=$1; shift
  "$SEMGREP" scan --timeout 60 --metrics off --disable-version-check --config p/python --config p/javascript --config r/bash \
    --config p/github-actions --severity WARNING --severity ERROR --json --output "$out" "$@" >"$T/log" 2>&1 \
    || { cat "$T/log"; echo "Semgrep itself failed"; exit 2; }
}

git ls-files -z --cached --others --exclude-standard >"$T/files" \
  || { echo "Not a git checkout: the list of files to compare the scan with is missing"; exit 2; }
mkdir "$T/canary"
printf 'import subprocess, sys\nsubprocess.run(sys.argv[1], shell=True)\n' >"$T/canary/bad.py"
scan "$T/canary.json" "$T/canary"
scan "$T/repo.json" .

python3 - "$T/canary.json" "$T/repo.json" "$T/files" <<'PY'
import json, os, sys
PROGRAMS = (".py", ".sh", ".bash", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".yml", ".yaml")
NOT_CODE = (".md", ".json", ".jsonl", ".txt", ".csv", ".svg", ".png", ".jpg", ".in", ".source")
NOT_CODE_NAMES = {".gitignore", ".semgrepignore", "LICENSE"}   # whole file names, not endings
canary, repo = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:3])
if not canary["results"]:
    sys.exit(print("The known bad line was not reported: the rules did not load") or 2)


def program(path):
    if path.endswith(PROGRAMS):
        return True
    with open(path, "rb") as fh:
        return fh.read(2) == b"#!"


known = [f for f in open(sys.argv[3], encoding="utf-8", errors="surrogateescape").read().split("\0") if f and os.path.isfile(f)]
wanted = sorted(f for f in known if program(f))
scanned = {os.path.normpath(f) for f in repo["paths"]["scanned"]}
missed = [f for f in wanted if os.path.normpath(f) not in scanned]
unknown = [f for f in known if not program(f) and not f.endswith(NOT_CODE)
           and os.path.basename(f) not in NOT_CODE_NAMES]
if unknown:
    print("The rules used here do not cover these kinds of file. Add rules for them, or list the ending as not code:")
    sys.exit(print("\n".join("  " + f for f in unknown)) or 2)
if not wanted:
    sys.exit(print("No program file found to scan") or 2)
if missed:
    print("%d of %d program files were NOT scanned (.semgrepignore, a size limit or a Semgrep default):" % (len(missed), len(wanted)))
    sys.exit(print("\n".join("  " + f for f in missed)) or 2)
if repo["errors"]:
    sys.exit(print("Scan errors:", json.dumps(repo["errors"])[:1500]) or 2)
for r in repo["results"]:
    print("%s:%d: %s %s\n    %s" % (r["path"], r["start"]["line"], r["extra"]["severity"], r["check_id"].split(".")[-1],
                                  r["extra"]["message"][:300].replace("\n", " ")))
print("%d of %d program files scanned, %d findings" % (len(wanted), len(wanted), len(repo["results"])))
sys.exit(1 if repo["results"] else 0)
PY
