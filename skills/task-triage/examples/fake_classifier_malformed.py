#!/usr/bin/env python3
"""A stand-in classifier that names a real template but answers extra_groups with a number, not a list.
Proves that a malformed answer fails soft to the keyword rules, like a dead classifier does."""
import sys
print('{"template": "feature", "extra_groups": %s}' % (sys.argv[1] if len(sys.argv) > 2 else 5))
