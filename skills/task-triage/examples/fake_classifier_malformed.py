#!/usr/bin/env python3
"""A stand-in classifier that names a real template but answers extra_groups with a number, not a list.
Proves that a malformed answer fails soft to the keyword rules, like a dead classifier does."""
print('{"template": "feature", "extra_groups": 5}')
