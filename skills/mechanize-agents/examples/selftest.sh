#!/bin/sh
# Self-test of this skill: every call of its scripts is listed in cases.json, with the files it reads
# and the result it must give. The same list is what the repository's damaged-input check works from,
# so this file is the same in every skill and no call can exist here only.
cd "$(dirname "$0")" || exit 2
exec python3 run_cases.py "$@"
