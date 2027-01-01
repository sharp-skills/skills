#!/usr/bin/env python3
"""Where an exact name would show up, as ready-to-open addresses; the ledger; the final check.
Standard library only, no network: this file opens nothing. Used through variants.py:

  variants.py "Bright Harbour" --kind software --what "invoicing app" --countries uk --ledger L.txt
  variants.py --verify L.txt REPORT.md

Every address here was opened on 2026-12-28 with a name that exists there and one that does
not, and kept only if the two answers differ (references/search.md has the table). Sites that
refuse automated access are listed for the person to open and are never worked around.
"""
import json
import os
import re
import sys
import unicodedata
import stat
from urllib.parse import quote

sys.dont_write_bytecode = True
import strict_read as S     # noqa: E402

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
# Why a place is "not checked": one of these codes, in the ledger's fourth field. The note after the code
# is free text and is never judged. A web search has a shorter list: it is never left for the person, and
# it always has an address.
CODES = ("the person declined", "denied by permission", "site refused", "for the person to open",
         "failed twice", "no tool", "no address")
WEB_CODES = ("the person declined", "denied by permission", "site refused", "failed twice", "no tool")
# Codes that close an address for good. The other two (failed twice, no tool) are counted by the final
# check: when more than half the addresses end that way, too little was read.
CLOSED = ("the person declined", "denied by permission", "site refused", "for the person to open", "no address")
# The plan's own codes: each stands only on a line where the plan itself wrote it. On a line the plan
# gave an address to open, neither is a reason for not opening it.
PLAN_CODES = ("for the person to open", "no address")
# A ledger written before the codes has four fields, with the reason in the last one. It is still read,
# in its exact form only: one of these openings, a colon, an explanation.
OLD_OPENINGS = {"the person declined": "the person declined", "denied by permission": "denied by permission",
                "site refused": "site refused", "for the person to open": "for the person to open",
                "no web-search tool": "no tool", "failed twice": "failed twice", "timed out twice": "failed twice"}
OLD_FORM = re.compile(r"(%s)\s*:\s*\S" % "|".join(re.escape(o) for o in OLD_OPENINGS), re.I)
FORM = 2        # the ledger with a code field; its '# args:' line says so
REFUSES = ("for the person to open", "site refuses or defeats automated reading")
# The '# args:' line of a ledger: what the plan was made from. The final check rebuilds the plan from it.
ARGS = S.record({"name": S.line}, {"kind": S.nullable(S.choice(*KINDS)), "what": S.document,
                                   "countries": S.list_of(S.choice("uk", "us", "eu", "intl")),
                                   "stores": S.list_of(S.line), "form": S.choice(FORM)})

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
             "a parked or for-sale page; a live shop or product = found; no answer or a timeout = not checked"),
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
    "steam": ("Steam store {CCL}", "https://store.steampowered.com/api/storesearch/?term={s}&cc={cc}&l=en",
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
# Addresses that are the page of one thing (a package, a shop, a domain), not a search.
PAGES = ("rdap_com", "rdap_uk", "site", "npm", "pypi", "gumroad", "shopify", "itch")
PERSON_PAGES = ("Instagram", "YouTube channel")
# Search pages of sites the plan does not use; with the plan's own search addresses they make the fixed
# table of search pages (SEARCH_PAGES, below). A link is a search only if its site and path are in it.
OTHER_SEARCHES = ("https://www.google.com/search", "https://www.bing.com/search", "https://duckduckgo.com/",
                  "https://html.duckduckgo.com/html/", "https://search.brave.com/search", "https://search.yahoo.com/search",
                  "https://github.com/search", "https://www.npmjs.com/search", "https://pypi.org/search/")
NO_TOOLS = "no tools"   # ledger line for a session with neither web search nor page fetch
# Places whose address IS the name (a host or a path): they take Latin letters, digits and hyphens only.
HOSTED = ("npm", "pypi", "gumroad", "shopify", "itch")
FOLD = {"\u00df": "ss", "\u00f8": "o", "\u00e6": "ae", "\u0153": "oe", "\u0142": "l", "\u0111": "d", "\u0131": "i"}
MAX_NAME = 80


def is_word_char(ch):
    """Letters, digits and the marks that belong to them (vowel signs, accents written separately).
    A regex \\w would drop the marks and turn one name into another."""
    return unicodedata.category(ch)[0] in "LNM"


def words_of(text):
    """The runs of word characters in text, unchanged."""
    out, cur = [], []
    for ch in text:
        if is_word_char(ch):
            cur.append(ch)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return out


def plain_ascii(name):
    return all(ord(ch) < 128 for ch in name)


def clean_name(name):
    """The name as one line of text, or ValueError saying what is wrong with it."""
    name = re.sub(r"\s+", " ", unicodedata.normalize("NFC", name)).strip().replace('"', "")
    if any(unicodedata.category(ch) in ("Cc", "Cs", "Co", "Cn") for ch in name) or "|" in name:
        raise ValueError("the name holds a control character or '|': give it as plain text")
    if len(name) > MAX_NAME:
        raise ValueError("the name is longer than %d characters" % MAX_NAME)
    if not words_of(name):
        raise ValueError("name has no letters or digits")
    return name


def name_forms(name):
    """(split words, joined). A name in plain ASCII is lowercased and split at inner capitals
    ('BrightHarbour' and 'Bright Harbour' both give ['bright','harbour']). Any other name is taken
    exactly as written: no case change, no letter or mark removed, in any script."""
    name = name.strip()
    if plain_ascii(name):
        words = words_of(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).lower())
    else:
        words = words_of(name)
    return words, "".join(words)


def latin(words):
    """The words in plain a-z0-9 (accents folded), or None if the name is not in the Latin alphabet."""
    out = []
    for w in words:
        w = "".join(FOLD.get(ch, ch) for ch in w.lower())
        w = "".join(ch for ch in unicodedata.normalize("NFKD", w) if not unicodedata.combining(ch))
        if not re.fullmatch(r"[a-z0-9]+", w):
            return None
        out.append(w)
    return out


def idn(label):
    """A domain label in the form the registries store (xn--...), or None if it cannot be one or
    if the conversion would change the name (the codec folds some letters)."""
    label = unicodedata.normalize("NFC", label.lower())
    if "\u00df" in label or "\u03c2" in label:
        # today's rules (IDNA 2008) keep these two letters; Python's codec still turns them into ss and sigma
        if idn(label.replace("\u00df", "s").replace("\u03c2", "\u03c3")) is None:
            return None
        out = "xn--" + label.encode("punycode").decode("ascii")
        return out if re.fullmatch(r"[a-z0-9-]{1,63}", out) else None
    try:
        out = label.encode("idna").decode("ascii")
        back = out.encode("ascii").decode("idna")
    except (UnicodeError, ValueError):
        return None
    same = unicodedata.normalize("NFC", back) == label
    return out if same and re.fullmatch(r"[a-z0-9-]{1,63}", out) else None


def cap(text):
    """Capitalise each word of an all-lowercase term that starts with a plain a-z letter; leave the
    person's own capitals, and every other alphabet, exactly as written."""
    if text != text.lower():
        return text
    return " ".join(w[:1].upper() + w[1:] if "a" <= w[:1] <= "z" else w for w in text.split())


def regular(path, limit):
    """The path, if it is a regular file of at most `limit` bytes. A device, a pipe, a folder or a bigger
    file is refused before it is opened, so nothing is read from it and nothing can hang."""
    try:
        found = os.stat(path)
    except OSError as exc:
        raise S.Damaged("%s: cannot be read: %s" % (path, exc.strerror or exc)) from None
    if not stat.S_ISREG(found.st_mode):
        raise S.Damaged("%s: not a regular file" % path)
    if found.st_size > limit:
        raise S.Damaged("%s: larger than %d KB" % (path, limit // 1024))
    return path


def shown_forms(name):
    """(the name as the person writes it, the other spelling or None), both with capitals, for web searches.
    Measured over some 440 searches: the quoted name alone, with its capitals, surfaced an exact-name page
    far more often than a lowercased one or one with extra words."""
    typed = re.sub(r"\s+", " ", name.strip())
    shown = cap(typed)
    parts = [p for p in re.split(r"[\s_-]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", shown)) if p]
    if len(parts) < 2:
        return shown, None
    if re.search(r"[\s_-]", shown):                    # two words, or joined by a hyphen: also all in one
        return shown, re.sub(r"[\s_-]+", "", shown)
    return shown, " ".join(parts)


def guess_kind(what):
    toks = re.findall(r"[a-z]+", (what or "").lower())
    best, key = None, (0, 0)
    for k in KINDS:
        hits = [i for i, t in enumerate(toks) if t in KIND_WORDS[k].split()]
        if hits and (len(hits), -hits[0]) > key:      # most keywords; on a tie, the one named first
            best, key = k, (len(hits), -hits[0])
    return best


def stores_for(countries, stores=None, form=FORM):
    """(country codes for the app and podcast stores, codes for the map search, note or None).
    A store address always carries a real code: with no country, or only the EU or 'intl', a default is
    used and said, never a placeholder. --store chooses the app and podcast stores only: the map is
    searched in the countries named, whatever stores were chosen. (In a ledger written before the
    codes, form None, the map followed --store, and was without a country limit only when neither
    the UK nor the US was named.)"""
    own = [{"uk": "gb", "us": "us"}[c] for c in countries if c in ("uk", "us")]
    wide = [None] if not own or any(c in ("eu", "intl") for c in countries) else []      # the map without a country limit
    if form != FORM:
        return (list(stores) if stores else own + (["de", "fr"] if "eu" in countries else []) or ["us"],
                list(stores) if stores else own or [None], None)
    if stores:
        return list(stores), own + wide, None
    ccs, note = list(own), None
    if "eu" in countries:
        ccs += ["de", "fr"]
        note = ("the EU has no single store: the German and French ones are used. "
                "Pass --store with the two-letter codes of the person's own markets (e.g. --store es it)")
    if not ccs:
        ccs = ["us"]
        note = ("no country store was named: the US one is used. "
                "Pass --store with the two-letter codes of the person's markets (e.g. --store ca au)")
    return ccs, own + wide, note


def plan(name, kind=None, what="", countries=(), stores=None, form=FORM):
    """Ordered list of rows: dict(place, address, none, outcome, code, seen). outcome '?' = to be filled.
    `form` None gives the places as a ledger written before the codes has them, so that such a ledger
    can still be checked: the same addresses, under the names they had then."""
    old = form != FORM
    name = name.strip()
    words, joined = name_forms(name)
    multi = len(words) > 1
    lat = latin(words)                      # None for a name with no Latin spelling
    plain = lat == words
    split = " ".join(words)
    typed_split = any(m.start() > 0 and m.end() < len(name) and is_word_char(name[m.start() - 1]) and is_word_char(name[m.end()])
                      for m in re.finditer(r"[\s_-]+", name))     # written as two words (space, hyphen, underscore)
    typed = split if typed_split else joined
    # A name with signs in it (C++, AT&T, C#) goes to every search whole; the form without them
    # is only one more web search, and the places whose address is the name say what they hold.
    signs = any(not (is_word_char(c) or c in " -_") for c in name)
    whole = (name.lower() if plain_ascii(name) else name) if signs else None
    bare_tag = ", written without its signs" if signs else ""
    kind = kind or guess_kind(what) or "general"
    ccs, osm_ccs, _ = stores_for(countries, stores, form)
    q = lambda s: quote(s, safe="")
    rows = []

    def add(place, address, none="", outcome="?", seen="", code=None):
        if all((r["place"], r["address"]) != (place, address) for r in rows):
            rows.append({"place": place, "address": address, "none": none, "outcome": outcome, "code": code, "seen": seen})

    def fill(key, cc=None, form=None, host=None, tag=""):
        label, url, none = P[key]
        if form:
            label += ", other spelling"
        j = host or q(whole or joined)
        h = host or (q(whole) if whole else "-".join(q(w) for w in words) if typed_split else q(joined))
        f = {"j": j, "s": q(whole or form or typed).replace("%20", "+"), "h": h,
             "b": "%22" + q(whole) + "%22" if whole else
                  q(joined) + ("+OR+%22" + "+".join(q(w) for w in words) + "%22" if multi else ""),
             "r": "%22" + q(whole) + "%22" if whole else
                  q(joined) + ("+OR+" + "-".join(q(w) for w in words) if multi else ""),
             "cc": cc or "", "CC": (cc or "").upper(),
             "CCL": (cc or "").upper(), "osmcc": "&countrycodes=" + cc if cc else ""}
        if old and key == "steam":
            label = "Steam store"           # it carried no country then
        add(re.sub(r"\s+", " ", label.format(**f)).strip() + tag, url.format(**f), none)

    def hosted(key):
        """A place whose address is the name itself: Latin letters only, so use the Latin spelling."""
        if lat is None:
            return False
        host = "-".join(lat) if typed_split and key in ("npm", "pypi") else "".join(lat)
        if len(host) > 63 and key not in ("npm", "pypi"):
            return too_long(key)
        fill(key, host=host, tag=bare_tag if plain else ", written without accents")
        return True

    def too_long(key):
        add(P[key][0], "-", "", "not checked", "the name is longer than a domain label can be (63 characters)", "no address")
        return True

    def domain(key):
        if lat is not None and len("".join(lat)) > 63:
            too_long(key)
        elif lat is not None:
            fill(key, host="".join(lat), tag=bare_tag if plain else ", written without accents")
        if not plain:
            own = idn(joined)
            if own:
                fill(key, host=own, tag=", in the name's own letters (%s)" % joined)
            elif lat is None or not old:       # the older plan left this line out when a Latin spelling stood above it
                add(P[key][0] + ("" if lat is None else ", in the name's own letters (%s)" % joined), "-", "",
                    "not checked", "the name cannot be written as a domain label", "no address")

    shown, alt = shown_forms(name)
    wnone = "no result bearing the exact name (say how many results were read)"
    add("web search, the name alone", '"%s"' % shown, wnone)
    add("web search, the same query a second time (results differ between calls)", '"%s"' % shown, wnone)
    if alt:
        add("web search, other spelling", '"%s"' % alt, wnone)
    if lat is not None and not plain:       # Caf\u00e9 -> also Cafe: many sites and people drop the accent
        bare = "".join(c for c in unicodedata.normalize("NFKD", "".join(FOLD.get(c, c) for c in shown))
                       if not unicodedata.combining(c))
        add("web search, written without accents", '"%s"' % bare, wnone)
    if signs:
        bare = re.sub(r"\s+", " ", "".join(c for c in shown if is_word_char(c) or c in " -_")).strip()
        if len(joined) > 2:
            add("web search, written without its signs", '"%s"' % bare, wnone)
    add("web search, name + what it is", '"%s" %s' % (shown, what.strip() or "<what it is>"), wnone)
    keys = list(CORE[kind])
    toks = set(re.findall(r"[a-z-]+", (what or "").lower()))
    extra = [k for trig, k in EXTRA.get(kind, []) if toks & set(trig.split())][:2]
    left_out = []
    for key in keys + extra:
        if key in ("apple", "play", "podcast", "music", "steam"):
            for cc in ccs:
                fill(key, cc)
        elif key == "osm":
            for cc in osm_ccs:
                fill(key, cc)
        elif key in HOSTED:
            if not hosted(key):
                left_out.append(P[key][0])
        else:
            fill(key)
    if "uk" in countries:
        fill("ch")
    if "us" in countries:
        add("US state business registries", "the registry of the state where the person trades", "",
            "not checked", "no single US register; no state registry was searched", "no address")
    if any(c in ("eu", "intl") for c in countries):
        add("national company registers", "the company register of each country named", "",
            "not checked", "no single register; none was searched", "no address")
    domain("rdap_com")
    if "uk" in countries:
        domain("rdap_uk")
    site = "".join(lat) if lat is not None else idn(joined)
    if site and len(site) > 63:
        too_long("site")
    elif site:
        fill("site", host=site, tag=bare_tag if plain else (", written without accents" if lat is not None else ""))
    if left_out:
        add("places whose addresses take Latin letters only (%s)" % ", ".join(left_out), "-", "", "not checked",
            "the name has no Latin spelling here: give the Latin spelling the person uses and run the plan for it too",
            "no address")
    handle = "".join(lat) if lat is not None else q(joined)
    for label, url in PERSON[kind]:
        add(label, url.format(j=handle, s=q(whole or typed).replace("%20", "+")), "", "not checked", REFUSES[1], REFUSES[0])
    return kind, rows


def reason(r):
    """Why a row is not checked, as one text: its code and note, or the last field of an old ledger."""
    return ": ".join(t for t in (r.get("code"), r["seen"]) if t)


def nc_line(r):
    """One ready line for the report's 'Not checked' section."""
    link = (" " + r["address"]) if r["address"].startswith("http") else ""
    return "- %s:%s (%s)" % (r["place"], link, reason(r) or "why")


def ledger_text(name, kind, rows, args=None):
    out = ["# Ledger for the exact name: %s (kind: %s). places planned: %d" % (name, kind, len(rows)),
           "# args: " + json.dumps(dict(args or {}, form=FORM), ensure_ascii=False, sort_keys=True),
           "# (the line above lets the final check rebuild the plan and look for every planned place by name)",
           "# Web-search lines: run with the web-search tool. Addresses: open with the page-fetch or browser tool,",
           "# NEVER with curl or a script (a sandboxed shell has no network; its failure says nothing about the site).",
           "# Every line has five fields. After each search, replace its ? with one of:  found  /  none  /  not checked",
           "#   found       = a product, company, shop, account, package or page bears the exact name (joined,",
           "#                 split or as a handle), in ANY line of business. Last field: the name as shown, who,",
           "#                 and the link you will cite in the report. Write the link bare, with a space or the",
           "#                 end of the line after it: every character up to there is read as part of the link,",
           "#                 and the report must carry the link exactly as written here.",
           "#   none        = the answer was read and nothing in it bears the exact name.",
           "#   not checked = the site refused, the fetch failed twice, or a person or hook denied it. Replace the",
           "#                 - in the fourth field with the code that says why, exactly as spelt here:",
           "#                 %s." % " / ".join(c for c in CODES if c not in PLAN_CODES),
           "#                 (%s are the plan's own: they stay on the lines" % " and ".join("'%s'" % c for c in PLAN_CODES),
           "#                 that carry them below and are written on no other line.)",
           "#                 For a web search only: %s." % " / ".join(WEB_CODES),
           "#                 A refusal is a legitimate outcome when it is real; never write a code for something",
           "#                 that did not happen. The last field is a free note (what the site answered, the",
           "#                 person's words); the final check reads the code, never the note.",
           "# A page bearing the exact name in ANY search result, also on a site not listed here, gets its own line:",
           "#   found | where | link | - | name, who",
           "# Only if this session has neither a web-search nor a page-fetch tool, add the line:",
           "#   %s | - | - | - | this session has no web search and no page fetch" % NO_TOOLS,
           "# outcome | place | address | code | what was seen"]
    for r in rows:
        out.append("%s | %s | %s | %s | %s" % (r["outcome"], r["place"], r["address"], r.get("code") or "-", r["seen"]))
    return "\n".join(out) + "\n"


# A link in the ledger is taken whole: every character up to the next space. Nothing is trimmed from it,
# because a bracket, an apostrophe, a full stop or a "!" can be part of a page's address.
LEDGER_LINK_RE = re.compile(r"https?://\S+")
# In the report the same characters must stand, in the same order. Before the link: the start of a line, a
# space, or a mark that opens a bracket, a quote, emphasis or a table cell. After it, up to the next space
# or the end: nothing but marks that close one, or end the sentence.
BEFORE_LINK, AFTER_LINK = "([<>\"'|*`", ".,;:!?)]<>\"'|*`"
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


def site_path(u):
    """(site, path) of an address, cut from its text: the site is what stands between :// and the first
    / ? or #, in lowercase and without a leading www.; the path runs to the first ? or #, without a final /."""
    m = re.match(r"https?://([^/?#\s]+)([^?#\s]*)", u, re.I)
    if not m:
        return None
    site = m.group(1).lower()
    return site[4:] if site.startswith("www.") else site, m.group(2).rstrip("/")


# The fixed table of search pages: the search addresses of the plan, up to their first parameter, and
# OTHER_SEARCHES. One entry is a beginning, not a whole path: Google Maps keeps the question in the path.
SEARCH_PAGES = frozenset(site_path(t) for t in OTHER_SEARCHES + tuple(
    url for key, (_, url, _) in P.items() if key not in PAGES) + tuple(
    url for label, url in sum(PERSON.values(), []) if label not in PERSON_PAGES and "?" in url))
SEARCH_BEGINNINGS = (("google.com", "/maps/search/"),)


def is_search(u):
    """True for an address that asks a question, not the page of one thing: its site and path are in the
    table of search pages. The parameters are not looked at: ?s=20 on the page of a post does not make
    it a search. Text that is not an address at all is no finding link either."""
    found = site_path(u)
    return found is None or found in SEARCH_PAGES or any(
        found[0] == site and (found[1] + "/").startswith(start) for site, start in SEARCH_BEGINNINGS)


def cited(link, report):
    """True if the link stands in the report character for character, with only closing punctuation
    between it and the next space or the end. Nothing else counts as the same link: not another
    capital, not a missing www. or final slash, not another parameter."""
    return re.search(r"(?<![^\s%s])%s(?=[%s]*(?:\s|$))" % (re.escape(BEFORE_LINK), re.escape(link), re.escape(AFTER_LINK)),
                     report) is not None


def read_ledger(path):
    """(the plan's arguments, rows). A row of a ledger with codes has five fields; one with four, and
    every row of an older ledger, has no code and keeps its reason in the last field."""
    args, lines = None, []
    for n, line in enumerate(S.text_file(regular(path, MAX_LEDGER)).split("\n"), 1):
        line = line.rstrip("\r")
        if line.startswith("# args: ") and args is None:
            args = S.json_text(line[len("# args: "):], ARGS, "%s: line %d, the plan's arguments" % (path, n))
        if line.strip() and not line.startswith("#"):
            lines.append((n, line))
    if args is None or not lines:
        raise S.Damaged("%s: not a ledger written by variants.py --ledger (its '# args:' line or its rows are "
                        "missing): write a new one with the same arguments and copy your outcomes into it" % path)
    rows = []
    for n, line in lines:
        parts = [p.strip() for p in line.split(" | ", 4 if args.get("form") == FORM else 3)]
        code = re.sub(r"\s+", " ", parts[3].lower()) if len(parts) == 5 else None
        parts += [""] * (4 - len(parts))
        rows.append({"line": n, "outcome": parts[0].lower(), "place": parts[1], "address": parts[2],
                     "code": None if code in ("", "-") else code, "coded": len(parts) == 5, "seen": parts[-1] if len(parts) == 5 else parts[3]})
    return args, rows


def stated(r):
    """The code a row states: the fourth field if it is one of the codes, or, in a row without that
    field, the opening of a reason written in the exact old form. None if it states none."""
    if r["coded"]:
        return r["code"] if r["code"] in CODES else None
    m = OLD_FORM.match(re.sub(r"\s+", " ", r["seen"]))
    return OLD_OPENINGS[m.group(1).lower()] if m else None


def why(r, own):
    """The code that says why a row is not checked, or None. One of the plan's own codes counts only
    on a line where the plan wrote it: `own` is {(place, address): code} of the plan."""
    code = stated(r)
    return None if code in PLAN_CODES and own.get((r["place"], r["address"])) != code else code


MAX_LEDGER = 2 * 1024 * 1024
MAX_REPORT = 5 * 1024 * 1024


def finding_links(r):
    """Links that identify the finding itself: its own page, written in the last field, or the address
    when the address is the found page (a package, a shop, a domain). A search address is never the
    finding, wherever it is written."""
    urls = [u for u in LEDGER_LINK_RE.findall(r["seen"]) if not is_search(u)]
    if r["address"].startswith("http") and not is_search(r["address"]):
        urls.append(r["address"])
    return urls


def _named(key, low):
    """A place's name occurs in the report as whole words."""
    return bool(key) and re.search(r"(?<![\w-])" + re.escape(key) + r"(?![\w-])", low) is not None


def _found_in(r, report):
    if any(cited(u, report) for u in finding_links(r)):
        return True
    m = re.search(r"/domain/([a-z0-9.-]+)$", r["address"].lower())      # a domain may be cited by its name alone
    return bool(m) and re.search(r"(?<![\w@/.-])" + re.escape(m.group(1)) + r"(?!\.?[\w-])", report.lower()) is not None


def planned_rows(args, path):
    """The plan rebuilt from the ledger's own '# args:' line."""
    stores = args.get("stores", [])
    try:
        name = clean_name(args["name"])
    except ValueError as exc:
        raise S.Damaged("%s: the plan's arguments: name: %s" % (path, exc)) from None
    if len(stores) > 5 or any(not re.fullmatch(r"[a-z]{2}", c) for c in stores):
        raise S.Damaged("%s: the plan's arguments: stores: must be up to five two-letter country codes" % path)
    return plan(name, args.get("kind"), args.get("what", ""), args.get("countries", []), stores, args.get("form"))[1]


def verify(ledger_path, report_path=None):
    """Returns (problems, tally_line). Each problem says what to do now. A ledger or a report that cannot
    be read at all is S.Damaged."""
    args, rows = read_ledger(ledger_path)
    wanted = planned_rows(args, ledger_path)
    no_tools = any(r["outcome"] == NO_TOOLS for r in rows)
    rows = [r for r in rows if r["outcome"] != NO_TOOLS]
    problems = []
    read = [r for r in rows if r["outcome"] in ("found", "none")]
    if no_tools and read:
        problems.append("the ledger says '%s', yet %d place(s) are 'found' or 'none', which means they were read. Delete "
                        "the '%s' line, or mark these 'not checked' if nothing was opened:\n%s"
                        % (NO_TOOLS, len(read), NO_TOOLS, "\n".join("      ledger line %d (%s)" % (r["line"], r["place"]) for r in read)))
    own = {(w["place"], w["address"]): w["code"] for w in wanted if w["code"]}
    have = {(r["place"], r["address"]) for r in rows}
    gone = [w for w in wanted if (w["place"], w["address"]) not in have]
    if gone:
        problems.append("%d planned place(s) are missing from the ledger or were renamed (each planned line is looked "
                        "for by its place and address; an added line does not make up for it). Put these back, each "
                        "with an outcome; a place you did not open is 'not checked | ... | <code> | note':\n%s"
                        % (len(gone), "\n".join("      ? | %s | %s |%s" % (w["place"], w["address"], " - |" if args.get("form") == FORM else "") for w in gone)))
    found, nc, none, blank = [], [], [], []
    for r in rows:
        where = "ledger line %d (%s)" % (r["line"], r["place"] or "?")
        if r["outcome"] not in OUTCOMES:
            blank.append(r)
        elif r["outcome"] == "found":
            found.append(r)
            if not finding_links(r):
                problems.append("%s is 'found' but the last field has no link to the found page itself%s. Add the "
                                "page's own https:// link (its store, profile or company page) in the last field."
                                % (where, " (the address in the third field is the search, not the finding)"
                                   if r["address"].startswith("http") else ""))
            elif not r["seen"]:
                problems.append("%s is 'found' but the last field is empty. Write the name as shown and who it is." % where)
        elif r["outcome"] == "not checked":
            nc.append(r)
            if stated(r) in PLAN_CODES and why(r, own) is None:
                problems.append("%s is 'not checked' with '%s', which is the plan's own code: it stands only on the "
                                "lines the plan wrote it on, and this is not one of them. %s"
                                % (where, stated(r), "Open the address now, or write the code for what happened: %s."
                                   % " / ".join(c for c in CODES if c not in PLAN_CODES) if r["address"].startswith("http")
                                   else "Write the code for what happened: %s." % " / ".join(c for c in CODES if c not in PLAN_CODES)))
            elif r["coded"] and stated(r) is None:
                problems.append("%s is 'not checked', but its fourth field (%s) is not one of the codes. Write there, "
                                "exactly as spelt, one of: %s. What happened goes in the last field."
                                % (where, r["code"] or "-", " / ".join(c for c in CODES if c not in PLAN_CODES)))
            elif not r["coded"] and not r["seen"]:
                problems.append("%s is 'not checked' with no reason. Write why in the last field." % where)
            elif not r["coded"] and stated(r) is None and (r["place"], r["address"]) not in own:
                problems.append("%s is 'not checked', but its reason is not in the form of a ledger without the code "
                                "field: one of %s, then a colon and what happened. Any other wording is read as work "
                                "left undone: open the address now, or write what happened in that form."
                                % (where, ", ".join("'%s'" % o for o in OLD_OPENINGS)))
        else:
            none.append(r)
    is_web = lambda r: r["place"].lower().startswith("web search")
    if blank:
        problems.append("%d place(s) have no outcome. Do them now (web-search tool for the searches; page-fetch or "
                        "browser tool for the addresses, never curl), then write found, none or not checked + why:\n%s"
                        % (len(blank), "\n".join("      %s  %s" % (r["place"], r["address"]) for r in blank)))
    if not no_tools:
        web_undone = [r for r in rows if is_web(r) and r["outcome"] == "not checked" and why(r, own) not in WEB_CODES]
        if web_undone:
            problems.append("the web searches were not run, so nothing was looked for. Looking the name up is what the "
                            "person asked for: no further consent is needed. Run now with the web-search tool:\n%s\n"
                            "      A real refusal is a legitimate outcome and passes: if the person said no or called the "
                            "name confidential, or a hook or permission denied the search, or the search service itself "
                            "refused (403, 429, robot check: do not retry), or there is no web-search tool, or the search "
                            "failed, was run again and failed again. Say so with a code in the fourth field. For a web "
                            "search the codes are: %s. In a ledger without the code field the last field must be one of "
                            "%s, then a colon and what happened. Any other wording is read as work left undone. Never "
                            "write a code for something that did not happen.\n"
                            "      (only if this session has no web-search and no page-fetch tool at all, add the "
                            "ledger line: %s | - | - | - | this session has no web search and no page fetch)"
                            % ("\n".join("      " + r["address"] for r in web_undone), " / ".join(WEB_CODES),
                               ", ".join("'%s'" % o for o in OLD_OPENINGS if OLD_OPENINGS[o] in WEB_CODES), NO_TOOLS))
        todo = [r for r in rows if not is_web(r) and r["address"].startswith("http")
                and not (r["outcome"] == "not checked" and why(r, own) == "for the person to open")]
        skipped = [r for r in todo if r["outcome"] == "not checked" and why(r, own) not in CLOSED]
        if todo and len(skipped) * 2 > len(todo):
            problems.append("%d of %d addresses are 'not checked' without a refusal: too few were read to say anything. "
                            "A failed shell download is not a refusal: open these now with the page-fetch or browser "
                            "tool (a site's refusal, or the person's or a hook's, passes with the code %s):\n%s"
                            % (len(skipped), len(todo), " or ".join("'%s'" % o for o in CLOSED[:3]),
                               "\n".join("      " + r["address"] for r in skipped)))
    tally = ("Exact name: found at %d place%s \u00b7 none in the results read at %d \u00b7 not checked %d"
             % (len(found), "" if len(found) == 1 else "s", len(none), len(nc)))
    if any(is_web(r) and r["outcome"] == "not checked" for r in rows) and not no_tools and \
            not any(is_web(r) and r["outcome"] in ("found", "none") for r in rows):
        tally += "  (no web search was run: say so in the first line of the report, with the reason)"
    if no_tools:
        tally += "  (no search tool in this session: title the report 'analysis only', nothing was searched)"
    block = "\n".join(nc_line(r) for r in nc)
    if report_path is None:
        if nc:
            tally += "\nReady lines for the report's 'Not checked' section (paste them as they are):\n" + block
        return problems, tally
    report = S.text_file(regular(report_path, MAX_REPORT))
    report = re.sub(r"<!--.*?(?:-->|\Z)", " ", report, flags=re.S)       # a comment is not seen by the reader
    low = re.sub(r"https?://(www\.)?", "", report.lower())
    missing = [r for r in found if finding_links(r) and not _found_in(r, report)]
    if missing:
        problems.append("%d namesake(s) in the ledger are not in the report. Add each with its link (one row in the "
                        "'What was found' table, even for another line of business: risk Low, unless the well-known marks rule in assess.md rates it higher; a registered domain "
                        "goes under Domains), and make the summary line agree. The report must carry the link exactly "
                        "as the ledger has it, character for character: paste the link printed below. A link in the "
                        "ledger is read whole, up to the next space: if a bracket or full stop typed after it was "
                        "taken into the link below, correct the ledger line:\n%s"
                        % (len(missing), "\n".join("      %s: %s  %s" % (r["place"], r["seen"][:90],
                           finding_links(r)[0]) for r in missing)))
    # by its own name or its whole address: a site shared with another place (two countries' stores) names neither
    nc_missing = [r for r in nc if not (_named(r["place"].lower(), low)
                                        or (r["address"].startswith("http") and cited(r["address"], report)))]
    if nc_missing:
        problems.append("%d place(s) not checked are not named in the report. Paste these lines under 'Not checked':\n%s"
                        % (len(nc_missing), "\n".join("      " + nc_line(r) for r in nc_missing)))
    if found or nc:
        for line in report.splitlines():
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
