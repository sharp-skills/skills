#!/usr/bin/env python3
"""One strict way to read data: a value is accepted only if it matches a declared shape.

A script declares, at its top, the shape of every file, line, standard input and numeric option it
reads, and uses only what the reader returns. Nothing is guessed and nothing wrong is replaced by a
default: damage is reported as `file: place: what is wrong` (Damaged), and run() turns that into
exit 2.

Reading:   json_file, json_text, json_lines, csv_file, text_file; option() for a command-line number.
           Refused before any shape is looked at: a key given twice, NaN and infinity (also 1e999),
           bytes that are not UTF-8, nesting too deep, a number too long to read.
Shapes:    line (text on one line that is not blank, no control characters), document (any text),
           whole(least, most), number(least, most) (finite; true/false is not a number), flag,
           choice(...), pattern (must compile), path_glob, relative_glob, list_of(shape),
           pair(a, b), mapping(shape), record(required, optional, open=False), nullable(shape),
           one_of(...), anything; table(columns, row) for a CSV file.
           A key a record does not declare is an error, unless the record is open: then it is kept
           as it is, and the declared keys are still checked.

This file is the same, byte for byte, in every skill that reads data (a skill is installed alone).
Python 3.9, standard library only.
"""
import argparse
import csv
import io
import json
import re
import sys

CONTROL = re.compile(r"[\x00-\x1f\x7f\ud800-\udfff]")      # the last range: halves of a character, not text
BROKEN = re.compile(r"[\ud800-\udfff]")
LONGEST_NUMBER = 400        # digits; Python itself stops at 4300 from version 3.11 on, earlier ones never


class Damaged(ValueError):
    """Input that does not match its declared shape."""


def _no(place, what):
    raise Damaged("%s: %s" % (place, what) if place else what)


def _shown(value):
    try:
        return json.dumps(value)[:60]
    except (TypeError, ValueError):
        return "a value of another kind"


def _in(place, key):
    return "%s.%s" % (place, key) if place else str(key)


class Shape:
    def __call__(self, value, place=""):
        raise NotImplementedError


class _Line(Shape):
    blank_allowed = False

    def __call__(self, value, place=""):
        if not isinstance(value, str) or not value or CONTROL.search(value) or not (self.blank_allowed or value.strip()):
            _no(place, "must be non-empty text on one line, without control characters")
        return value


class _Document(Shape):
    def __call__(self, value, place=""):
        if not isinstance(value, str) or BROKEN.search(value):
            _no(place, "must be text")
        return value


class _Flag(Shape):
    def __call__(self, value, place=""):
        if not isinstance(value, bool):
            _no(place, "must be true or false")
        return value


class _Anything(Shape):
    def __call__(self, value, place=""):
        return value


class number(Shape):
    whole_only = False

    def __init__(self, least=None, most=None):
        self.least, self.most = least, most

    def __call__(self, value, place=""):
        kinds = int if self.whole_only else (int, float)
        if isinstance(value, bool) or not isinstance(value, kinds) or value != value or value in (float("inf"), float("-inf")):
            _no(place, "must be a whole number" if self.whole_only else "must be a finite number")
        if (self.least is not None and value < self.least) or (self.most is not None and value > self.most):
            _no(place, "must be %s%s" % ("" if self.least is None else "at least %s" % self.least,
                                         "" if self.most is None else (" and" if self.least is not None else "") + " at most %s" % self.most))
        return value


class whole(number):
    whole_only = True


class choice(Shape):
    def __init__(self, *values):
        self.values = values

    def __call__(self, value, place=""):
        if not any(type(value) is type(v) and value == v for v in self.values):
            _no(place, "is %s, which is not one of: %s" % (_shown(value), ", ".join(json.dumps(v) for v in self.values)))
        return value


class _Pattern(_Line):
    blank_allowed = True        # a space is a pattern

    def __call__(self, value, place=""):
        _Line.__call__(self, value, place)
        try:
            re.compile(value)
        except Exception as exc:        # re.error, and whatever else a pattern too big to build raises
            _no(place, "is not a pattern that compiles: %s: %s" % (type(exc).__name__, str(exc)[:100]))
        return value


class _RelativeGlob(_Line):
    def __call__(self, value, place=""):
        _Line.__call__(self, value, place)
        if value.startswith(("/", "\\", "~")) or re.match(r"[A-Za-z]:", value) or ".." in re.split(r"[/\\]", value):
            _no(place, "must be a relative path or pattern that stays inside the folder")
        return value


class list_of(Shape):
    def __init__(self, item, least=0):
        self.item, self.least = item, least

    def __call__(self, value, place=""):
        if not isinstance(value, list) or len(value) < self.least:
            _no(place, "must be a list" + (" of at least %d" % self.least if self.least else ""))
        return [self.item(v, "%s[%d]" % (place, i)) for i, v in enumerate(value)]


class pair(Shape):
    def __init__(self, first, second):
        self.parts = (first, second)

    def __call__(self, value, place=""):
        if not isinstance(value, list) or len(value) != 2:
            _no(place, "must be a list of exactly two")
        return [shape(v, "%s[%d]" % (place, i)) for i, (shape, v) in enumerate(zip(self.parts, value))]


class mapping(Shape):
    def __init__(self, value, key=None):
        self.value, self.key = value, key or line

    def __call__(self, value, place=""):
        if not isinstance(value, dict):
            _no(place, "must be an object")
        return {self.key(k, _in(place, "(name)")): self.value(v, _in(place, k)) for k, v in value.items()}


class record(Shape):
    def __init__(self, required=None, optional=None, open=False):
        self.required, self.optional, self.open = required or {}, optional or {}, open

    def __call__(self, value, place=""):
        if not isinstance(value, dict):
            _no(place, "must be an object")
        for key in self.required:
            if key not in value:
                _no(_in(place, key), "is missing")
        out = {}
        for key, v in value.items():
            shape = self.required.get(key) or self.optional.get(key)
            if shape is None and not self.open:
                _no(_in(place, key), "is not a known key (known: %s)" % ", ".join(list(self.required) + list(self.optional)))
            out[key] = shape(v, _in(place, key)) if shape else v
        return out


class nullable(Shape):
    def __init__(self, shape):
        self.shape = shape

    def __call__(self, value, place=""):
        return None if value is None else self.shape(value, place)


class one_of(Shape):
    def __init__(self, *shapes):
        self.shapes = shapes

    def __call__(self, value, place=""):
        said = []
        for shape in self.shapes:
            try:
                return shape(value, place)
            except Damaged as exc:
                said.append(str(exc))
        _no(place, "matches none of the %d allowed forms (%s)" % (len(self.shapes), "; or ".join(said)))


line, document, flag, anything, pattern = _Line(), _Document(), _Flag(), _Anything(), _Pattern()
path_glob, relative_glob = _Line(), _RelativeGlob()


def _once(pairs):
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise Damaged("the key %s is given twice" % json.dumps(key))
        seen.add(key)
    return dict(pairs)


def _constant(name):
    raise Damaged("%s is not a number that can be used" % name)


def _float(text):
    value = float(text) if len(text) <= LONGEST_NUMBER else float("inf")
    if value != value or value in (float("inf"), float("-inf")):
        raise Damaged("the number %s is too large to be used" % text[:40])
    return value


def _int(text):
    if len(text) > LONGEST_NUMBER:
        raise Damaged("the number %s... is too long to be read" % text[:40])
    return int(text)


def json_text(text, shape, name):
    """The JSON document in `text`, checked against `shape`. `name` is what the message calls it."""
    try:
        value = json.loads(text, object_pairs_hook=_once, parse_constant=_constant, parse_float=_float, parse_int=_int)
        return shape(value, "")
    except Damaged as exc:
        raise Damaged("%s: %s" % (name, exc)) from None
    except RecursionError:
        raise Damaged("%s: nested too deep to be read" % name) from None
    except json.JSONDecodeError as exc:
        raise Damaged("%s: not valid JSON: %s" % (name, str(exc)[:200])) from None
    except Exception as exc:        # nothing a value makes a shape raise may leave here as anything but damage
        raise Damaged("%s: cannot be read: %s: %s" % (name, type(exc).__name__, str(exc)[:200])) from None


def text_file(path, name=None):
    """The text of a file ("-" is standard input), which must be UTF-8."""
    name = name or ("standard input" if str(path) == "-" else str(path))
    try:
        data = sys.stdin.buffer.read() if str(path) == "-" else open(path, "rb").read()
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Damaged("%s: not UTF-8 text: %s" % (name, exc)) from None
    except (OSError, ValueError) as exc:       # ValueError: a name no file can have
        raise Damaged("%s: cannot be read: %s" % (name, getattr(exc, "strerror", None) or exc)) from None


def json_file(path, shape, name=None):
    name = name or ("standard input" if str(path) == "-" else str(path))
    return json_text(text_file(path, name), shape, name)


def json_lines(path, shape, name=None, comments=False):
    """One JSON document on each line that is not blank; every one must match `shape`. With
    `comments`, a line that begins with # is a comment (the form the case file calls jsonl#)."""
    name = name or ("standard input" if str(path) == "-" else str(path))
    return [json_text(text, shape, "%s: line %d" % (name, n))
            for n, text in enumerate(text_file(path, name).split("\n"), 1)
            if text.strip() and not (comments and text.lstrip().startswith("#"))]


class table(Shape):
    """The shape of a CSV file: its exact columns and, if given, the shape of a row ({column: cell},
    every cell text). A skill may give a shape of its own for the row, for rules across cells."""
    def __init__(self, columns, row=None):
        self.columns, self.row = tuple(columns), row


def csv_file(path, columns, name=None):
    """The rows under the heading, each as {column: cell}. The heading must be exactly `columns`, every
    row must have exactly that many cells, a quote must be closed and no cell may hold a line break.
    `columns` may be a table: then every row must also match its row shape."""
    name = name or str(path)
    row_shape = columns.row if isinstance(columns, table) else None
    columns = columns.columns if isinstance(columns, table) else columns
    rows = []
    try:
        reader = csv.reader(io.StringIO(text_file(path, name), newline=""), strict=True)
        for cells in reader:
            where = "%s: line %d" % (name, reader.line_num)
            if any("\n" in c or "\r" in c or "\x00" in c for c in cells):
                raise Damaged("%s: a cell holds a line break or a NUL character" % where)
            if not rows and cells != list(columns):
                raise Damaged("%s: the heading must be exactly: %s" % (where, ",".join(columns)))
            if len(cells) != len(columns):
                raise Damaged("%s: %d cells where %d are expected" % (where, len(cells), len(columns)))
            row = dict(zip(columns, cells))
            if rows and row_shape:
                try:
                    row = dict(row_shape(row, ""))
                except Damaged as exc:
                    raise Damaged("%s: %s" % (where, exc)) from None
                except Exception as exc:        # as in json_text: a cell makes a row shape raise damage only
                    raise Damaged("%s: cannot be read: %s: %s" % (where, type(exc).__name__, str(exc)[:200])) from None
            rows.append(dict(row, line=reader.line_num))
    except csv.Error as exc:
        raise Damaged("%s: line %d: %s" % (name, reader.line_num, exc)) from None
    if not rows:
        raise Damaged("%s: the heading is missing" % name)
    return rows[1:]


def option(shape):
    """For argparse `type=`: a number on the command line, read as strictly as one in a file."""
    def read(text):
        try:
            return json_text(text, shape, "value")
        except Damaged as exc:
            raise argparse.ArgumentTypeError(str(exc)[len("value: "):]) from None
    return read


def run(main, code=2):
    """Run a script's main(). Damaged input ends in `code`, and so does any failure of the script
    itself: neither may look like a verdict (Python would exit 1 on a traceback)."""
    try:
        sys.exit(main())
    except Damaged as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
    except Exception as exc:        # a fault in the script, not in the input; still never a verdict
        print("ERROR: internal error: %s: %s" % (type(exc).__name__, str(exc)[:200]), file=sys.stderr)
    sys.exit(code)
