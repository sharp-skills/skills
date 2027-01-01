#!/usr/bin/env python3
"""A stand-in helper for the self-test: prints the file named in its first argument and ignores the
rest (the prompt). With a second argument that is a number, it then ends with that exit code."""
import sys

sys.stdout.write(open(sys.argv[1], encoding="utf-8").read())
sys.exit(int(sys.argv[2]) if len(sys.argv) > 3 else 0)
