#!/usr/bin/env python3
"""A short, prioritised search plan for a name. Standard library only, no network:
it searches nothing and its output is for you, not for the report.

  variants.py "Bright Harbour" --classes 9 42 --countries uk us

Order: (1) the exact name where such products live in the person's own market,
as a short list of ready addresses chosen by --kind (software, goods, local,
media) and --what; (2) about ten register queries per country named, most
telling first; (3) further spellings only if time remains.

  --ledger FILE          also write the list as a ledger to fill while searching
  --verify LEDGER REPORT at the end: fails if a planned place has no outcome, a
                         found namesake is missing from the report, or the report
                         says "none" without naming what was read (common
                         English wordings only: check other wordings and
                         other languages yourself)

USPTO syntax follows the office's field-tag handout (read 2026-12-27):
https://www.uspto.gov/sites/default/files/documents/TM-FederalTrademarkSearching-FieldTags-handout.pdf

Only when the person asks for a query log: --log FILE writes one (every row
"not run"), and --check FILE validates a filled one: result counts may be
filled in only for rows that were run and showed a count; a failed or refused
search has BLANK counts, never 0.
"""
import argparse
import csv
import datetime
import io
import os
import re
import sys

sys.dont_write_bytecode = True
import places  # noqa: E402
import strict_read as S  # noqa: E402

# What this script reads: the query log (a CSV file with exactly these columns) and, through places.py, the
# ledger and the report (text). Numbers on the command line are Nice classes.
COLUMNS = ("date_run", "source", "query_or_image", "filters", "total_results", "results_opened", "status", "notes")
CLASS = S.whole(1, 45)

SWAPS = [("ph", "f"), ("f", "ph"), ("c", "k"), ("k", "c"), ("ck", "k"), ("qu", "kw"), ("kw", "qu"),
         ("x", "ks"), ("ks", "x"), ("s", "z"), ("z", "s"), ("y", "i"), ("i", "y"), ("ee", "ea"),
         ("ea", "ee"), ("ou", "o"), ("our", "or"), ("or", "our"), ("re", "er"), ("er", "re"),
         ("ie", "y"), ("ight", "ite"), ("ite", "ight")]
DIGITS = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five",
          "6": "six", "7": "seven", "8": "eight", "9": "nine"}
WORDS_TO_DIGIT = {"to": "2", "too": "2", "two": "2", "for": "4", "four": "4", "ate": "8", "eight": "8"}
AFFIXES_PRE = ("the", "my", "get", "go", "i", "e")
AFFIXES_SUF = ("ly", "ify", "io", "app", "hq", "hub", "labs", "ai")
STATUSES = ("run", "not run", "failed", "cut off", "refused by site")
OFFICES = {
    "us": "USPTO trademark search, https://tmsearch.uspto.gov (field-tag mode): the queries above",
    "uk": "UK IPO search, https://www.gov.uk/search-for-trademark (search by keyword, phrase or image)",
    "eu": "TMview (EUIPO and national offices): mark text, territory EU, your Nice classes",
    "intl": "WIPO Global Brand Database and Madrid Monitor: mark text, designated countries, your classes",
}


# The rows of a log that searched a trade mark register, not the web or a store: the source is one of the
# names this script writes into a new log, or it is marked by the person as "register: <office>". The
# source is not searched for telling words: "web search for trademarks" is a web search.
REGISTERS = ("USPTO trademark search", "UK IPO search", "TMview", "WIPO Global Brand Database", "Madrid Monitor")
REGISTER_MARK = "register:"


def is_register(source):
    low = re.sub(r"\s+", " ", source.strip().lower())
    return low in [r.lower() for r in REGISTERS] or (low.startswith(REGISTER_MARK) and places.words_of(low[len(REGISTER_MARK):]) != [])


def is_date(text):
    """A real calendar day written YYYY-MM-DD, and nothing after it."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def cell(text):
    """A CSV cell that a spreadsheet shows as text: one starting with = + - @ would be run as a formula."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


class LogRow(S.Shape):
    """One row of a query log, {column: cell}: its status is one of STATUSES, and the other cells agree
    with it. The rules run across cells, so they are written here and not as a record of cells."""
    def problems(self, r):
        """What is wrong with the row, each as a sentence; empty if nothing is."""
        num = lambda v: re.fullmatch(r"[0-9]{1,9}", v) is not None       # isdigit() also accepts signs int() cannot read
        st = r["status"].strip().lower()
        tot, op = r["total_results"].strip(), r["results_opened"].strip()
        if st not in STATUSES:
            return ["status %r is not one of: %s" % (r["status"], ", ".join(STATUSES))]
        found = []
        if st in ("run", "cut off"):
            if not r["query_or_image"].strip():
                found.append("status %r needs the query typed, or the image searched with, in query_or_image" % st)
            if not is_date(r["date_run"].strip()):
                found.append("status %r needs date_run (YYYY-MM-DD)" % st)
            if not num(tot):
                found.append("status %r needs the result count seen on the page in total_results; "
                             "if no count was seen, the status is 'failed'" % st)
            elif not num(op):
                found.append("results_opened must be a number (0 if none were opened)")
            elif int(op) > int(tot):
                found.append("results_opened (%s) is more than total_results (%s)" % (op, tot))
        else:
            if tot or op:
                found.append("status %r but counts are filled in (%r, %r). Leave them BLANK: "
                             "a number here reads as a search result nobody saw" % (st, tot, op))
            if st in ("failed", "refused by site") and not r["notes"].strip():
                found.append("status %r needs a note saying what happened" % st)
        return found

    def __call__(self, value, place=""):
        found = self.problems(value)
        if found:
            raise S.Damaged((place + ": " if place else "") + found[0])
        return value


# The query log as a whole: what a filled log must be for --check to count its searches.
LOG = S.table(COLUMNS, LogRow())


def check_log(path):
    """Validate a filled-in query log. Returns (problems, summary_lines). A file that is not a log at all
    (another heading, a row with too many or too few cells, an open quote, a line break inside a cell)
    is S.Damaged: no row of it is trusted. A row that breaks the rules of LogRow is a problem, named
    with its line: every such row is listed, and its numbers are not added to the totals."""
    rows = S.csv_file(places.regular(path, places.MAX_LEDGER), LOG.columns)
    problems, by_status, per_source = [], {}, {}
    register_run = False
    for r in rows:
        st = r["status"].strip().lower()
        tot, op = r["total_results"].strip(), r["results_opened"].strip()
        found = LOG.row.problems(r)
        problems += ["line %d: %s  (%s: %s)" % (r["line"], p, r["source"], r["query_or_image"][:40]) for p in found]
        if st not in STATUSES:
            continue
        by_status[st] = by_status.get(st, 0) + 1
        src = per_source.setdefault(r["source"], {"run": 0, "cut": 0, "other": 0, "total": 0, "opened": 0, "seen": 0})
        register_run = register_run or (st == "run" and is_register(r["source"]))
        if st in ("run", "cut off"):
            src["run" if st == "run" else "cut"] += 1
            if found:               # LogRow alone decides which numbers may be read
                continue
            if st == "run":
                src["total"] += int(tot)
                src["opened"] += int(op)
            else:                   # not all of these results were read: they stay out of the totals
                src["seen"] += int(tot)
        else:
            src["other"] += 1
    lines = ["Queries: %d in the log; %s." % (len(rows), "; ".join("%d %s" % (by_status[k], k)
                                                                     for k in STATUSES if k in by_status))]
    for name, v in per_source.items():
        cut = "; %d CUT OFF before the end: name each under 'Not checked'" % v["cut"] if v["cut"] else ""
        if v["run"]:
            lines.append("%s: %d run, %d results returned, %d opened%s%s." % (
                name, v["run"], v["total"], v["opened"],
                "; %d not completed" % v["other"] if v["other"] else "", cut))
        elif v["cut"]:
            lines.append("%s: NOT CHECKED, no query was completed (%d results shown by the cut-off searches%s)." % (
                name, v["seen"], cut))
        else:
            lines.append("%s: NOT CHECKED (%d queries not run, failed or refused)." % (name, v["other"]))
    if not register_run:
        lines.append("No register was searched. Title the report 'analysis only: no register searched'. (A row counts "
                     "as a register search when its status is 'run' and its source is exactly one of: %s; for any other "
                     "office write the source as '%s <office>'.)" % (", ".join(REGISTERS), REGISTER_MARK))
    return problems, lines


def write_new(path, text):
    """Create a NEW file and nothing else: exclusive create, which fails if anything is already at
    that name, a link included, so no existing file is ever replaced or written through."""
    path = os.path.abspath(path)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    except FileExistsError:
        sys.stderr.write("error: %s already exists; this script only creates new files: give another name\n" % path)
        sys.exit(2)
    except OSError as exc:
        sys.stderr.write("error: cannot create %s (%s)\n" % (path, exc.strerror or exc))
        sys.exit(2)
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    return path


def variants(name):
    # Register syntax wants lowercase terms. Each letter is lowered on its own, and only where that
    # gives one letter back, so no name is changed on the way (the web searches keep the capitals).
    base = "".join(c.lower() if len(c.lower()) == 1 else c for c in re.sub(r"\s+", " ", name.strip()))
    words = places.words_of(base)       # letters and their marks, any script: nothing is dropped
    joined = "".join(words)
    out = {}
    if not words:
        return base, joined, words, out

    def add(v, why):
        v = v.strip()
        if v and v != base and v not in out:
            out[v] = why

    if len(words) > 1:
        add(joined, "joined")
        add("-".join(words), "hyphenated")
        add(" ".join(reversed(words)), "word order reversed")
        for w in words:
            if len(w) > 2:
                add(w, "single word (crowding and dominant-part check)")
    last = words[-1]
    if last.endswith("s") and len(last) > 3:
        add(base[:-1], "singular")
    elif len(last) > 2:
        add(base + "s", "plural")
    for a, b in SWAPS:
        if a in joined:
            add(joined.replace(a, b, 1), "sound/spelling swap %s->%s" % (a, b))
            if len(words) > 1 and a in base:
                add(base.replace(a, b, 1), "sound/spelling swap %s->%s" % (a, b))
    for d, w in DIGITS.items():
        if d in joined:
            add(joined.replace(d, w), "digit as word")
    for w in words:
        if w in WORDS_TO_DIGIT:
            add(base.replace(w, WORDS_TO_DIGIT[w]), "word as digit")
    add(re.sub(r"(.)\1", r"\1", joined), "doubled letter dropped")
    for p in AFFIXES_PRE:
        if joined.startswith(p) and len(joined) - len(p) > 3:
            add(joined[len(p):], "prefix '%s' stripped" % p)
    for s in AFFIXES_SUF:
        if joined.endswith(s) and len(joined) - len(s) > 3:
            add(joined[:-len(s)], "suffix '%s' stripped" % s)
    return base, joined, words, out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="?")
    ap.add_argument("--check", metavar="LOG", help="validate a filled-in query log and print the scope summary")
    ap.add_argument("--countries", nargs="*", default=[], choices=sorted(OFFICES),
                    help="also print where to run the list for each: us uk eu intl")
    ap.add_argument("--classes", nargs="*", default=[], help="Nice classes, e.g. 9 42 (commas are fine: 9,42)")
    ap.add_argument("--log", help="write an empty query log (CSV) here")
    ap.add_argument("--kind", choices=places.KINDS, help="what the name is for: picks the places to open")
    ap.add_argument("--what", default="", help='what is sold, in a few words, e.g. "invoicing app for plumbers"')
    ap.add_argument("--store", nargs="*", default=[], metavar="CC",
                    help="two-letter country codes of the app and podcast stores to search (default: from --countries); "
                         "the map is always searched in the countries of --countries")
    ap.add_argument("--ledger", metavar="FILE", help="write the places as a ledger to fill while searching")
    ap.add_argument("--verify", nargs="+", metavar=("LEDGER", "REPORT"),
                    help="check a filled ledger against the finished report (give both files); of its sentences only common "
                         "English 'none' wordings are recognised")
    a = ap.parse_args()
    if a.verify:
        if len(a.verify) > 2:
            ap.error("--verify takes the ledger and the report")
        problems, tally = places.verify(a.verify[0], a.verify[1] if len(a.verify) == 2 else None)
        print(tally)
        for pr in problems:
            print("FIX: " + pr)
        if problems:
            print("FAIL (%d): fix each line above in the ledger or the report, then run this again." % len(problems))
            sys.exit(1)
        print("PASS: the planned places were done%s. Keep 'none' limited to the places read, in the summary too."
              % ("" if len(a.verify) == 1 else " and the report agrees with the ledger"))
        if len(a.verify) == 1:
            print("NOTE: no report was given; run again with the report before sending it.")
        return
    if a.check:
        problems, lines = check_log(a.check)
        for line in lines:
            print(line)
        for pr in problems:
            print("LOG ERROR: " + pr)
        if problems:
            print("FAIL: fix the log before reporting; the report must repeat the lines above, not better ones.")
            sys.exit(1)
        print("PASS: log is consistent. Paste the lines above under Scope; anything not 'run' goes under Not checked.")
        return
    if not a.name:
        ap.error("give a name, or --verify LEDGER REPORT, or --check LOG")
    try:
        a.classes = [S.json_text(c, CLASS, "--classes") for part in a.classes for c in re.split(r"[,;\s]+", part) if c]
    except S.Damaged:
        ap.error("--classes takes Nice class numbers from 1 to 45, written plainly, e.g. --classes 9 42")
    try:
        a.name = places.clean_name(a.name)
    except ValueError as exc:
        ap.error(str(exc))
    a.what = re.sub(r"[\x00-\x1f\x7f|]+", " ", a.what)[:200].strip()
    a.store = [c.lower() for part in a.store for c in re.split(r"[,;\s]+", part) if c]
    if any(not re.fullmatch(r"[a-z]{2}", c) for c in a.store) or len(a.store) > 5:
        ap.error("--store takes up to five two-letter country codes, e.g. --store de fr")
    base, joined, words, var = variants(a.name)
    ic = " AND IC:(%s)" % " ".join("%03d" % c for c in a.classes) if a.classes else ""
    quoted = '"%s"' % base
    swaps = [v for v, why in var.items() if why.startswith("sound/spelling") and " " not in v][:3]
    others = [v for v in var if v not in swaps and v != joined and v not in words]
    pats = [w[0] + re.sub(r"[aeiouy]+", "*", w[1:]) for w in (words if len(words) > 1 else [joined])]
    sound = None
    if any("*" in p_ for p_ in pats) and all(len(p_.replace("*", "")) >= 2 for p_ in pats):
        sound = " AND ".join("CM:%s" % p_ for p_ in pats)
    # USPTO: about ten, most telling first
    queries = [("exact, live", "CM:%s AND LD:true" % quoted),
               ("contains, live", "CM:*%s* AND LD:true" % joined)]
    if ic:
        queries.append(("contains, live, your classes and related ones",
                        "CM:*%s* AND LD:true AND (%s)" % (joined, " OR ".join("CC:%03d" % c for c in a.classes))))
    if sound:
        queries.append(("sounds alike (vowels open)", "%s AND LD:true%s" % (sound, ic)))
    for v in swaps:
        queries.append(("spelled differently, same sound", "CM:*%s* AND LD:true" % v))
    if len(words) > 1:
        queries.append(("both words, any order", "%s AND LD:true" % " AND ".join("CM:*%s*" % w for w in words)))
        w = max(words, key=len)
        queries.append(("how crowded is '%s'%s" % (w, " in your classes" if ic else ""), "CM:%s AND LD:true%s" % (w, ic)))
        queries.append(("is '%s' disclaimed as weak" % w, "DS:%s%s" % (w, ic)))
    elif len(joined) > 4:
        cut = max(3, len(joined) * 2 // 3)
        queries.append(("same start", "CM:%s* AND LD:true%s" % (joined[:cut], ic)))
    # the first ten, then ALWAYS the dead-mark query: cutting it would hide a former owner who still trades
    queries = queries[:10] + [("exact, dead (a former owner may still trade)", "CM:%s AND LD:false" % quoted)]
    plain = [base] + ([joined] if joined != base else []) + swaps
    countries = a.countries or []
    print("Name: %s%s" % (base, "   classes: %s" % ", ".join(str(c) for c in a.classes) if a.classes else ""))
    args = {"name": a.name, "kind": a.kind, "what": a.what, "countries": countries, "stores": a.store}
    kind, rows = places.plan(a.name, a.kind, a.what, countries, a.store)
    store_note = places.stores_for(countries, a.store)[2]
    lat = places.latin(words)
    todo = [r for r in rows if r["outcome"] == "?"]
    print("\n1. FIRST: the exact name where such products live, in the person's own market (kind: %s)" % kind)
    print("   Asking for this check is the consent to look the name up: run all of it, ask nothing first.")
    print("   ONE EXCEPTION: the person called the name confidential. Then ask before the first search.")
    print("   WEB SEARCHES: type each query exactly as printed (capitals and quotes kept, nothing added).")
    print("   ADDRESSES: open each with the PAGE-FETCH or BROWSER tool. NEVER curl, wget or a script: a sandboxed")
    print("   shell has no network, and its failure says nothing about the site. After each, fill its ledger line.")
    for n, r in enumerate(todo, 1):
        print("   [%2d] %-30s %s" % (n, r["place"], r["address"]))
        if r["address"].startswith("http"):
            print("        none = %s" % r["none"])
    print("   found = a product, company, shop, account or package bears the exact name, in ANY line of business.")
    print("   A page bearing the exact name in ANY search result, also on a site not listed here: add a 'found' line.")
    print("   HTTP 404 on an address marked so is the answer 'none'; any other failure is 'not checked'.")
    print("   Not opened by you (already 'not checked' in the ledger). Paste these lines under 'Not checked':")
    for r in rows:
        if r["outcome"] != "?":
            print("        " + places.nc_line(r))
    if store_note and any("store" in r["place"].lower() or "podcast" in r["place"].lower() for r in rows):
        print("   stores: " + store_note)
    if lat != words:
        print("   letters: the name is searched in its own letters%s. This script does not transliterate: if the "
              "person also\n   writes it another way, run the plan for that spelling too."
              % (" and without accents" if lat else "; places that take Latin letters only are listed as not checked"))
    if not a.kind:
        print("   kind was not given (%s): pass --kind software|goods|local|media for the right list"
              % ("guessed from --what" if kind != "general" else "general list"))
    print("\n2. THEN the registers of the countries named (run these; about ten per country is enough)")
    print("   any other country (China, Japan ...): not researched by this skill; search TMview and the WIPO Global Brand "
          "Database, and take filing rules from that office on the day")
    if not countries:
        print("   no country given: pass --countries (uk us eu intl) for the person's market; home country only by default")
        print("       terms, in this order: %s" % " \u00b7 ".join(plain))
    if "us" in countries:
        print("   US  https://tmsearch.uspto.gov  (field-tag mode)")
        for label, q in queries:
            print("       %-46s %s" % (label, q))
    for c, where in (("uk", "UK  https://www.gov.uk/search-for-trademark  (keyword or phrase)"),
                     ("eu", "EU  TMview: mark text, territory EU%s" % (", Nice classes " + " ".join(map(str, a.classes)) if a.classes else "")),
                     ("intl", "INTL  WIPO Global Brand Database / Madrid Monitor: mark text, designated countries")):
        if c in countries:
            print("   " + where)
            print("       terms, in this order: %s" % " · ".join(plain))
            print("       each as exact, then 'contains', then the similar/phonetic option where the form has one%s"
                  % ("; then limit to your classes" if a.classes else ""))
    if others:
        print("\n3. Variants to RUN yourself (one web search each, and any register that opens): at least one spelling, one sound, one meaning")
        print("   spelling / sound, as web searches (quoted, alone, with a capital): %s"
              % "  ".join('"%s"' % places.cap(v) for v in (swaps + others)[:6]))
    print("   meaning: a synonym, a translation, the parts of a coined word (yours to choose)")
    print("\nNothing was searched by this script. In the report list every search you ran with its result; "
          "under 'Not checked' name each gap and the two or three queries most worth running.")
    print("A request that fails (blocked download, timeout): try once more with the page-fetch tool before 'not checked'. "
          "A robot check, login or refusal of automated access is final.")
    if a.ledger:
        path = write_new(a.ledger, places.ledger_text(base, kind, rows, args))
        print("wrote the ledger %s (%d places). Fill it as you go; before sending the report run:" % (path, len(rows)))
        print("   python3 %s --verify %s <report file>" % (os.path.abspath(__file__), path))
    else:
        print("No ledger was written: pass --ledger FILE for a name or logo check.")
    if a.log:
        path = os.path.abspath(a.log)
        buf = io.StringIO(newline="")
        wr = csv.writer(buf)
        wr.writerow(COLUMNS)
        for label, q in queries if "us" in countries else []:
            wr.writerow(["", REGISTERS[0], q, label, "", "", "not run", ""])
        registers = [REGISTERS[n] for c, n in (("uk", 1), ("eu", 2), ("intl", 3), ("intl", 4)) if c in countries]
        for v in plain:
            for src in ["web search", "app stores"] + registers:
                wr.writerow(["", src, cell(v), "", "", "", "not run", ""])
        path = write_new(path, buf.getvalue())
        print("wrote %s (every row starts as 'not run'; statuses: %s). Keep the source names as written; a search "
              "of another office's register gets the source '%s <office>'" % (path, ", ".join(STATUSES), REGISTER_MARK))


if __name__ == "__main__":
    S.run(main)
