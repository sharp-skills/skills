#!/usr/bin/env python3
"""One way to ask a helper model through a command, and to decide whether its answer counts.

    answer, why = ask(command, prompt, shape, seconds=120)

The prompt is added to the command as its last argument. The answer counts only if all of this holds:
  - the command started, ended in time and ended with exit 0;
  - its output holds exactly one JSON object at the top level. Prose around it is fine, and so is a
    code fence. A JSON list is stepped over whole, so an object inside a list is not the answer. Text in
    square brackets such as "[INFO]" is prose if it is not JSON and closes on its line with no "{"
    inside; any other bracket or brace that cannot be read as JSON means there is no answer;
  - the object matches `shape` (strict_read.py): every name in it is one the caller knows.
Otherwise the answer is None and `why` says which of these failed. A caller then goes on as it would
without a helper, and prints `why`: nothing is dropped in silence.

The same file, byte for byte, in every skill that asks a helper. Python 3.9, standard library only.
"""
import json
import re
import shlex
import subprocess

import strict_read


def the_object(text):
    """(object, None), or (None, why not)."""
    decoder, found, at = json.JSONDecoder(), [], 0
    while at < len(text):
        if text[at] in "{[":
            try:
                _, end = decoder.raw_decode(text, at)
            except RecursionError:
                return None, "the output is nested too deep to be read"
            except ValueError:
                label = re.match(r"\[[^\]\[{}\n]*\]", text[at:]) if text[at] == "[" else None
                if not label:
                    return None, "the output has a bracket or brace that is not JSON (character %d)" % (at + 1)
                at += label.end()
                continue
            if text[at] == "{":
                found.append(text[at:end])
            at = end
        elif text[at] in "}]":
            return None, "the output has a closing bracket or brace with no opening one (character %d)" % (at + 1)
        else:
            at += 1
    if len(found) != 1:
        return None, "the output holds %s JSON object%s, not exactly one" % (len(found) or "no", "" if len(found) == 1 else "s")
    return found[0], None


def ask(command, prompt, shape, seconds=120):
    """(answer, None) if the helper's answer counts, else (None, why it does not)."""
    try:
        done = subprocess.run(shlex.split(command) + [prompt], stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds)
    except subprocess.TimeoutExpired:
        return None, "the command did not end within %d s" % seconds
    except (OSError, ValueError) as exc:
        return None, "the command could not be started: %s" % (str(exc)[:200])
    if done.returncode != 0:
        return None, "the command ended with exit %d" % done.returncode
    try:
        found, why = the_object(done.stdout.decode("utf-8"))
        if found is None:
            return None, why
        return strict_read.json_text(found, shape, "the answer"), None
    except UnicodeDecodeError:
        return None, "the output is not UTF-8 text"
    except strict_read.Damaged as exc:
        return None, str(exc)
