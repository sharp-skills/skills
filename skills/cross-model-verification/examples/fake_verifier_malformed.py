#!/usr/bin/env python3
"""A stand-in verifier that answers with JSON of the wrong shape: its first argument, or a number and an object.
Proves that a malformed verdict fails soft like a dead verifier does, instead of ending the run."""
import sys
print(sys.argv[1] if len(sys.argv) > 2 else '{"gaps": 5, "contradictions": {"a": 1}}')
