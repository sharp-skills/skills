#!/usr/bin/env python3
"""Where an exact name would show up, as ready-to-open addresses; the ledger; the final check.
Standard library only, no network: this file opens nothing. Used through variants.py:

  variants.py "Bright Harbour" --kind software --what "invoicing app" --countries uk --ledger L.txt
  variants.py --verify L.txt REPORT.md

Every address here was opened on 2026-12-28 with a name that exists there and one that does
not, and kept only if the two answers differ (references/search.md has the table). Sites that
refuse automated access are listed for the person to open and are never worked around.
"""
import re
import sys
from urllib.parse import quote

sys.dont_write_bytecode = True

KINDS = ("software", "goods", "local", "media")
KIND_WORDS = {
    "software": "app apps software saas platform api tool tools plugin extension library package sdk cli "
                "online web website service bot ai developer code crm dashboard",
    "goods": "clothing clothes apparel cosmetics skincare food drink drinks beverage coffee tea beer wine toy toys "
             "furniture jewellery jewelry shoes bags candles goods product products supplement supplements device",
    "local": "cafe restaurant bar pub salon barber plumber electrician builder clinic dentist gym bakery studio "
             "local cleaning repair garage hotel nursery tutor tutoring florist",
    "media": "game games podcast book books novel music band album label film video channel magazine newsletter "
             "blog comic comics show series publisher",
}
OUTCOMES = ("found", "none", "not checked")
REFUSES = "for the person to open: site refuses or defeats automated reading"

# (label, address template, what "none" looks like)   {j} joined  {h} hyphenated
# {s} the name as the person wrote it (two words stay two, one word stays one), url-encoded
# {b} joined OR "split"   {r} joined OR hyphenated   {cc}/{CC} country code
P = {
    "apple": ("App Store {CCL}", "https://itunes.apple.com/search?term={s}&country={cc}&entity=software&limit=10",
              "resultCount 0, or only look-alikes (it pads with loose matches): no trackName bearing the name"),
    "play": ("Google Play {CCL}", "https://play.google.com/store/search?q={s}&c=apps&gl={CC}",
             "'No results for ...', or no listing bearing the name"),
    "ch": ("Companies House (UK)", "https://find-and-update.company-information.service.gov.uk/search/companies?q={s}",
           "'There are no results that match your search', or no company name bearing the name"),
    "rdap_com": (".com domain", "https://rdap.verisign.com/com/v1/domain/{j}.com",
                 "HTTP 404: not registered (not proof it can be bought); a record = found: registered, give the date"),
    "rdap_uk": (".co.uk domain", "https://rdap.nominet.uk/uk/domain/{j}.co.uk",
                "HTTP 404: not registered; a record = found: registered, give the date"),
    "site": ("site on the name's own domain", "https://{j}.com",
             "does not load, parked or for sale; a live shop or product = found (try the other registered endings too)"),
    "gh_users": ("GitHub accounts", "https://api.github.com/search/users?q={b}&per_page=10",
                 "total_count 0, or no login or name bearing the name"),
    "gh_repos": ("GitHub repositories", "https://api.github.com/search/repositories?q={r}+in:name&per_page=10",
                 "total_count 0, or no repository so named"),
    # npm's own search did not return an exact-name package in its first ten (tried 2026-12-28): ask by name
    "npm": ("npm package", "https://registry.npmjs.org/{h}/latest", "HTTP 404: no such package"),
    "pypi": ("PyPI package", "https://pypi.org/pypi/{h}/json", "HTTP 404: no such package"),
    "gumroad": ("Gumroad shop", "https://{j}.gumroad.com", "HTTP 404: no such shop"),
    "wikidata": ("Wikidata (companies, products, works)",
                 "https://www.wikidata.org/w/api.php?action=wbsearchentities&search={s}&language=en&format=json&limit=10",
                 "search [] , or no label bearing the name ('too busy' error = retry once, then not checked)"),
    "shopify": ("Shopify shop", "https://{j}.myshopify.com",
                "HTTP 404 (Store unavailable): no such shop; a shop page or a redirect to a shop = found"),
    "osm": ("OpenStreetMap places {CCL}",
            "https://nominatim.openstreetmap.org/search?q={s}{osmcc}&format=jsonv2&limit=10",
            "[] , or no place named so"),
    "steam": ("Steam store", "https://store.steampowered.com/api/storesearch/?term={s}&cc={cc}&l=en",
              "total 0, or no item so named"),
    "itch": ("itch.io creator page", "https://{j}.itch.io", "HTTP 404: no such creator page"),
    "podcast": ("Apple Podcasts {CCL}", "https://itunes.apple.com/search?term={s}&country={cc}&media=podcast&limit=10",
                "resultCount 0, or no collectionName bearing the name"),
    "music": ("Apple Music {CCL}", "https://itunes.apple.com/search?term={s}&country={cc}&media=music&entity=musicArtist&limit=10",
              "resultCount 0, or no artistName bearing the name"),
    "books": ("Open Library titles", "https://openlibrary.org/search.json?title={s}&limit=5&fields=title,author_name,first_publish_year",
              "numFound 0, or no title that is the name"),
    "openvsx": ("Open VSX extensions", "https://open-vsx.org/api/-/search?query={s}&size=10",
                "totalSize 0, or no extension or namespace so named"),
    "wp": ("WordPress plugins", "https://api.wordpress.org/plugins/info/1.2/?action=query_plugins&request%5Bsearch%5D={s}&request%5Bper_page%5D=5",
           "info.results 0, or no plugin so named"),
    "docker": ("Docker Hub", "https://hub.docker.com/v2/search/repositories/?query={j}&page_size=10",
               "count 0, or no repository or owner so named"),
    "crates": ("crates.io", "https://crates.io/api/v1/crates?q={h}&per_page=10", "meta.total 0, or no crate so named"),
    "hf": ("Hugging Face models", "https://huggingface.co/api/models?search={j}&limit=10",
           "[] , or no model or owner so named"),
}
CORE = {  # v2.2: about ten addresses; places a web search already covers, and second spellings, were dropped
    "software": ["apple", "play", "gh_users", "gh_repos", "npm", "pypi", "gumroad"],
    "goods": ["shopify", "wikidata"],
    "local": ["osm"],
    "media": ["apple", "play", "steam", "itch", "podcast", "gumroad"],
    "general": ["apple", "play", "gh_users", "gumroad", "shopify"],
}
EXTRA = {  # chosen by words in --what, at most two
    "software": [("extension vscode plugin addon add-on browser", "openvsx"), ("wordpress", "wp"),
                 ("docker container kubernetes devops image", "docker"), ("rust crate", "crates"),
                 ("model models llm dataset machine", "hf"), ("game games", "steam")],
    "media": [("book books novel ebook author publisher", "books"), ("music band album label artist", "music")],
}
PERSON = {  # refused, or unreadable by a page fetch, when tried 2026-12-28: see references/search.md
    "software": [("Product Hunt", "https://www.producthunt.com/search?q={s}"),
                 ("LinkedIn company pages", "https://www.linkedin.com/search/results/companies/?keywords={s}")],
    "goods": [("Etsy shops", "https://www.etsy.com/search/shops?search_query={s}"),
              ("Instagram", "https://www.instagram.com/{j}/")],
    "local": [("Google Maps", "https://www.google.com/maps/search/{s}"),
              ("Instagram", "https://www.instagram.com/{j}/")],
    "media": [("YouTube channel", "https://www.youtube.com/@{j}"),
              ("Instagram", "https://www.instagram.com/{j}/")],
    "general": [("LinkedIn company pages", "https://www.linkedin.com/search/results/companies/?keywords={s}"),
                ("Instagram", "https://www.instagram.com/{j}/")],
}
NO_TOOLS = "no tools"   # ledger line for a session with neither web search nor page fetch

def name_forms(name):
    """(split words, joined). 'BrightHarbour' and 'Bright Harbour' both give ['bright','harbour']."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name.strip())
    words = re.findall(r"[a-z0-9]+", spaced.lower())
    return words, "".join(words)


def cap(text):
    """Capitalise each word of an all-lowercase term; leave the person's own capitals alone."""
    return " ".join(w[:1].upper() + w[1:] for w in text.split()) if text == text.lower() else text


def shown_forms(name):
    """(the name as the person writes it, the other spelling or None), both with capitals, for web searches.
    Measured over some 440 searches: the quoted name alone, with its capitals, surfaced an exact-name page
    far more often than a lowercased one or one with extra words."""
    typed = re.sub(r"\s+", " ", name.strip())
    shown = cap(typed)
    parts = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", shown).split()
    if len(parts) < 2:
        return shown, None
    if " " in shown or "-" in shown:
        return shown, re.sub(r"[\s-]+", "", shown)
    return shown, " ".join(parts)


def guess_kind(what):
    toks = re.findall(r"[a-z]+", (what or "").lower())
    best, key = None, (0, 0)
    for k in KINDS:
        hits = [i for i, t in enumerate(toks) if t in KIND_WORDS[k].split()]
        if hits and (len(hits), -hits[0]) > key:      # most keywords; on a tie, the one named first
            best, key = k, (len(hits), -hits[0])
    return best


def plan(name, kind=None, what="", countries=()):
    """Ordered list of rows: dict(place, address, none, outcome, seen). outcome '?' = to be filled."""
    words, joined = name_forms(name)
    multi = len(words) > 1
    split, hyphen = " ".join(words), "-".join(words)
    typed = split if re.search(r"[a-z0-9][\s_-]+[a-z0-9]", name.strip().lower()) else joined
    kind = kind or guess_kind(what) or "general"
    ccs = [{"uk": "gb", "us": "us"}.get(c) for c in countries if c in ("uk", "us")] or [None]
    q = lambda s: quote(s, safe="")
    rows = []

    def add(place, address, none="", outcome="?", seen=""):
        if all((r["place"], r["address"]) != (place, address) for r in rows):
            rows.append({"place": place, "address": address, "none": none, "outcome": outcome, "seen": seen})

    def fill(key, cc=None, form=None):
        label, url, none = P[key]
        if form:
            label += ", other spelling"
        f = {"j": joined, "s": q(form or typed).replace("%20", "+"), "h": hyphen if typed == split else joined,
             "b": joined + ("+OR+%22" + "+".join(words) + "%22" if multi else ""),
             "r": joined + ("+OR+" + hyphen if multi else ""),
             "cc": cc or "<country code>", "CC": (cc or "<country code>").upper(),
             "CCL": (cc or "").upper(), "osmcc": "&countrycodes=" + cc if cc else ""}
        add(re.sub(r"\s+", " ", label.format(**f)).strip(), url.format(**f), none)

    shown, alt = shown_forms(name)
    wnone = "no result bearing the exact name (say how many results were read)"
    add("web search, the name alone", '"%s"' % shown, wnone)
    add("web search, the same query a second time (results differ between calls)", '"%s"' % shown, wnone)
    if alt:
        add("web search, other spelling", '"%s"' % alt, wnone)
    add("web search, name + what it is", '"%s" %s' % (shown, what.strip() or "<what it is>"), wnone)
    keys = list(CORE[kind])
    toks = set(re.findall(r"[a-z-]+", (what or "").lower()))
    extra = [k for trig, k in EXTRA.get(kind, []) if toks & set(trig.split())][:2]
    for key in keys + extra:
        if key in ("apple", "play", "podcast", "music", "osm", "steam"):
            for cc in ccs:
                fill(key, cc if key != "steam" else (cc or "us"))
        else:
            fill(key)
    if "uk" in countries:
        fill("ch")
    if "us" in countries:
        add("US state business registries", "the registry of the state where the person trades", "",
            "not checked", "no single US register; no state registry was searched")
    if any(c in ("eu", "intl") for c in countries):
        add("national company registers", "the company register of each country named", "",
            "not checked", "no single register; none was searched")
    fill("rdap_com")
    if "uk" in countries:
        fill("rdap_uk")
    fill("site")
    amz = "co.uk" if "uk" in countries else "com"
    for label, url in PERSON[kind]:
        add(label, url.format(j=joined, s=q(typed).replace("%20", "+"), amz=amz), "", "not checked", REFUSES)
    return kind, rows


def nc_line(r):
    """One ready line for the report's 'Not checked' section."""
    link = (" " + r["address"]) if r["address"].startswith("http") else ""
    return "- %s:%s (%s)" % (r["place"], link, r["seen"] or "why")


def ledger_text(name, kind, rows):
    out = ["# Ledger for the exact name: %s (kind: %s). places planned: %d" % (name, kind, len(rows)),
           "# Web-search lines: run with the web-search tool. Addresses: open with the page-fetch or browser tool,",
           "# NEVER with curl or a script (a sandboxed shell has no network; its failure says nothing about the site).",
           "# After each, replace its ? with one of:  found  /  none  /  not checked",
           "#   found       = a product, company, shop, account, package or page bears the exact name (joined,",
           "#                 split or as a handle), in ANY line of business. Last field: the name as shown, who,",
           "#                 and the link you will cite in the report.",
           "#   none        = the answer was read and nothing in it bears the exact name.",
           "#   not checked = the site refused, the fetch failed twice, or a person or hook denied it. Last field: why.",
           "# A page bearing the exact name in ANY search result, also on a site not listed here, gets its own line:",
           "#   found | where | link | name, who",
           "# Only if this session has neither a web-search nor a page-fetch tool, add the line:",
           "#   %s | - | - | this session has no web search and no page fetch" % NO_TOOLS,
           "# outcome | place | address | what was seen"]
    for r in rows:
        out.append("%s | %s | %s | %s" % (r["outcome"], r["place"], r["address"], r["seen"]))
    return "\n".join(out) + "\n"


URL_RE = re.compile(r"https?://[^\s|<>\")\]]+")
NONE_RE = re.compile(r"\b(no|none|nothing|not any|zero|not find|didn'?t find|couldn'?t find|unable to find)\b", re.I)
SUBJ_RE = re.compile(r"\b(found|seen|exists?|turned up|c[ao]mes? up|identified|namesakes?|match(es)?|conflicts?|hits?|"
                     r"(this|that|the)( exact| same)? name|same name|exact name)\b", re.I)
EXEMPT_RE = re.compile(r"\b(cannot|can ?not|can'?t|does not prove|doesn'?t prove|never|not legal advice)\b", re.I)
# A "none" sentence is limited when it names what was read: one of these phrases, a place or a register.
LIMITERS = ("places read", "place read", "results read", "places checked", "places opened", "places searched",
            "searches listed", "searches run", "listed below", "listed above", "in the results", "of the results",
            "section 3", "app store", "app stores", "the stores", "google play", "github", "npm", "pypi",
            "hacker news", "gumroad", "bluesky", "wikidata", "shopify", "openstreetmap", "steam", "itch.io",
            "companies house", "gleif", "open library", "open vsx", "docker hub", "crates.io", "hugging face",
            "wordpress", "podcasts", "web search", "web searches", "register", "registers", "registry", "uspto",
            "ukipo", "uk ipo", "euipo", "tmview", "wipo", "class", "classes")
LIMIT_RE = re.compile(r"\b\d+ (places|results|searches|sources)\b|" + "|".join(r"\b%s\b" % re.escape(w) for w in LIMITERS), re.I)


def _norm(u):
    u = re.sub(r"^https?://", "", u.strip().lower())
    u = re.sub(r"^www\.", "", u)
    return u.rstrip("/.,;")


def _host(u):
    return _norm(u).split("/")[0].split("?")[0]


def read_ledger(path):
    planned, rows = 0, []
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            m = re.search(r"places planned:\s*(\d+)", line)
            if line.startswith("#"):
                planned = int(m.group(1)) if m else planned
                continue
            if not line.strip():
                continue
            parts = [p.strip() for p in line.rstrip("\n").split(" | ", 3)]
            parts += [""] * (4 - len(parts))
            rows.append({"line": n, "outcome": parts[0].lower(), "place": parts[1], "address": parts[2], "seen": parts[3]})
    return planned, rows


def _found_in(r, low):
    urls = URL_RE.findall(r["address"] + " " + r["seen"])
    keys = [_norm(u) for u in urls] + [_norm(u).split("?")[0] for u in urls]
    m = re.search(r"/domain/([a-z0-9.-]+)$", r["address"].lower())
    if m:
        keys.append(m.group(1))                     # a domain may be cited by its name alone
    return any(k and k in low for k in keys)


def verify(ledger_path, report_path=None):
    """Returns (problems, tally_line). Each problem says what to do now."""
    try:
        planned, rows = read_ledger(ledger_path)
    except (OSError, UnicodeDecodeError) as e:
        return ["cannot read the ledger %s (%s)" % (ledger_path, e)], ""
    if not planned or not rows:
        return ["%s is not a ledger written by variants.py --ledger" % ledger_path], ""
    no_tools = any(r["outcome"] == NO_TOOLS for r in rows)
    rows = [r for r in rows if r["outcome"] != NO_TOOLS]
    problems = []
    if len(rows) < planned:
        problems.append("the ledger has %d lines but %d places were planned: a planned line was deleted. Put it back "
                        "(re-run variants.py with the same arguments to see it) and give it an outcome; a place you "
                        "did not open is 'not checked | ... | why'." % (len(rows), planned))
    found, nc, none, blank = [], [], [], []
    for r in rows:
        where = "ledger line %d (%s)" % (r["line"], r["place"] or "?")
        if r["outcome"] not in OUTCOMES:
            blank.append(r)
        elif r["outcome"] == "found":
            found.append(r)
            if not URL_RE.search(r["address"] + " " + r["seen"]):
                problems.append("%s is 'found' but has no link. Add the page's https:// link in the last field." % where)
            elif not r["seen"]:
                problems.append("%s is 'found' but the last field is empty. Write the name as shown and who it is." % where)
        elif r["outcome"] == "not checked":
            nc.append(r)
            if not r["seen"]:
                problems.append("%s is 'not checked' with no reason. Write why in the last field." % where)
        else:
            none.append(r)
    is_web = lambda r: r["place"].lower().startswith("web search")
    is_person = lambda r: r["seen"].startswith("for the person to open") or not r["address"].startswith("http")
    if blank:
        problems.append("%d place(s) have no outcome. Do them now (web-search tool for the searches; page-fetch or "
                        "browser tool for the addresses, never curl), then write found, none or not checked + why:\n%s"
                        % (len(blank), "\n".join("      %s  %s" % (r["place"], r["address"]) for r in blank)))
    if not no_tools:
        web_undone = [r for r in rows if is_web(r) and r["outcome"] == "not checked"]
        if web_undone:
            problems.append("the web searches were not run, so nothing was looked for. Looking the name up is what the "
                            "person asked for: no further consent is needed. Run now with the web-search tool:\n%s\n"
                            "      (only if this session has no web-search and no page-fetch tool at all, add the "
                            "ledger line: %s | - | - | this session has no web search and no page fetch)"
                            % ("\n".join("      " + r["address"] for r in web_undone), NO_TOOLS))
        todo = [r for r in rows if not is_web(r) and r["address"].startswith("http")
                and not r["seen"].startswith("for the person to open")]
        skipped = [r for r in todo if r["outcome"] == "not checked"]
        if todo and len(skipped) * 2 > len(todo):
            problems.append("%d of %d addresses are 'not checked': too few were read to say anything. A failed shell "
                            "download is not a refusal: open these now with the page-fetch or browser tool:\n%s"
                            % (len(skipped), len(todo), "\n".join("      " + r["address"] for r in skipped)))
    tally = ("Exact name: found at %d place%s \u00b7 none in the results read at %d \u00b7 not checked %d"
             % (len(found), "" if len(found) == 1 else "s", len(none), len(nc)))
    if no_tools:
        tally += "  (no search tool in this session: title the report 'analysis only', nothing was searched)"
    block = "\n".join(nc_line(r) for r in nc)
    if report_path is None:
        if nc:
            tally += "\nReady lines for the report's 'Not checked' section (paste them as they are):\n" + block
        return problems, tally
    try:
        with open(report_path, encoding="utf-8") as fh:
            report = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        return problems + ["cannot read the report %s (%s): save the draft answer to a file first" % (report_path, e)], tally
    low = re.sub(r"https?://(www\.)?", "", report.lower())
    missing = [r for r in found if URL_RE.search(r["address"] + " " + r["seen"]) and not _found_in(r, low)]
    if missing:
        problems.append("%d namesake(s) in the ledger are not in the report. Add each with its link (one row in the "
                        "'What was found' table, even for another line of business: risk Low; a registered domain "
                        "goes under Domains), and make the summary line agree:\n%s"
                        % (len(missing), "\n".join("      %s: %s  %s" % (r["place"], r["seen"][:90],
                           URL_RE.findall(r["address"] + " " + r["seen"])[-1]) for r in missing)))
    nc_missing = []
    for r in nc:
        u = URL_RE.search(r["address"])
        keys = [k for k in ([_host(u.group(0))] if u else []) + [r["place"].lower()] if k]
        if not any(k in low for k in keys):
            nc_missing.append(r)
    if nc_missing:
        problems.append("%d place(s) not checked are not named in the report. Paste these lines under 'Not checked':\n%s"
                        % (len(nc_missing), "\n".join("      " + nc_line(r) for r in nc_missing)))
    if found or nc:
        text = re.sub(r"<!--.*?-->", " ", report, flags=re.S)
        for line in text.splitlines():
            if line.lstrip().startswith("|"):
                continue
            for sent in re.split(r"(?<=[.!?])\s+", line):
                t = sent.lower()
                if not (NONE_RE.search(t) and SUBJ_RE.search(t)) or EXEMPT_RE.search(t) or LIMIT_RE.search(t):
                    continue
                problems.append("flat 'none' statement: \"%s\". The ledger has %d namesake%s and %d place%s not checked, "
                                "so limit it to what was read, e.g. \"none in the results read at %d places (section 3); "
                                "%d not checked (section 4)\", and name any namesake found."
                                % (sent.strip()[:110], len(found), "" if len(found) == 1 else "s", len(nc),
                                   "" if len(nc) == 1 else "s", len(none), len(nc)))
    return problems, tally
