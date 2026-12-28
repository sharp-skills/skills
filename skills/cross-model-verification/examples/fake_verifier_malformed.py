#!/usr/bin/env python3
"""A stand-in verifier that answers with JSON of the wrong shape: the lists are a number and an object.
Proves that a malformed verdict fails soft like a dead verifier does, instead of ending the run."""
print('{"gaps": 5, "contradictions": {"a": 1}}')
