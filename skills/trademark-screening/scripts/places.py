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
from urllib.parse import parse_qsl, quote, urlsplit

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


def read_text(path, limit):
    """The text of a regular file of at most `limit` bytes. Anything else (a device, a pipe, a folder,
    a bigger file) is an OSError; nothing is read from it and nothing can hang."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file")
        chunks, size = [], 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            size += len(chunk)
            if size > limit:
                raise OSError("larger than %d KB" % (limit // 1024))
            chunks.append(chunk)
    finally:
        os.close(fd)
    return b"".join(chunks).decode("utf-8")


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


def stores_for(countries, stores=None):
    """(country codes for the app and podcast stores, codes for the map search, note or None).
    A store address always carries a real code: with no country, or only the EU or 'intl', a default is
    used and said, never a placeholder. --store chooses the app and podcast stores only: the map is
    searched in the countries named, whatever stores were chosen."""
    own = [{"uk": "gb", "us": "us"}[c] for c in countries if c in ("uk", "us")]
    wide = [None] if not own or any(c in ("eu", "intl") for c in countries) else []      # the map without a country limit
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


def plan(name, kind=None, what="", countries=(), stores=None):
    """Ordered list of rows: dict(place, address, none, outcome, seen). outcome '?' = to be filled."""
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
    ccs, osm_ccs, _ = stores_for(countries, stores)
    q = lambda s: quote(s, safe="")
    rows = []

    def add(place, address, none="", outcome="?", seen=""):
        if all((r["place"], r["address"]) != (place, address) for r in rows):
            rows.append({"place": place, "address": address, "none": none, "outcome": outcome, "seen": seen})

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
        add(P[key][0], "-", "", "not checked", "the name is longer than a domain label can be (63 characters)")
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
            else:
                add(P[key][0] + ("" if lat is None else ", in the name's own letters (%s)" % joined), "-", "",
                    "not checked", "the name cannot be written as a domain label")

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
            "not checked", "no single US register; no state registry was searched")
    if any(c in ("eu", "intl") for c in countries):
        add("national company registers", "the company register of each country named", "",
            "not checked", "no single register; none was searched")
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
            "the name has no Latin spelling here: give the Latin spelling the person uses and run the plan for it too")
    handle = "".join(lat) if lat is not None else q(joined)
    for label, url in PERSON[kind]:
        add(label, url.format(j=handle, s=q(whole or typed).replace("%20", "+")), "", "not checked", REFUSES)
    return kind, rows


def nc_line(r):
    """One ready line for the report's 'Not checked' section."""
    link = (" " + r["address"]) if r["address"].startswith("http") else ""
    return "- %s:%s (%s)" % (r["place"], link, r["seen"] or "why")


def ledger_text(name, kind, rows, args=None):
    out = ["# Ledger for the exact name: %s (kind: %s). places planned: %d" % (name, kind, len(rows)),
           "# args: " + json.dumps(args or {}, ensure_ascii=False, sort_keys=True),
           "# (the line above lets the final check rebuild the plan and look for every planned place by name)",
           "# Web-search lines: run with the web-search tool. Addresses: open with the page-fetch or browser tool,",
           "# NEVER with curl or a script (a sandboxed shell has no network; its failure says nothing about the site).",
           "# After each, replace its ? with one of:  found  /  none  /  not checked",
           "#   found       = a product, company, shop, account, package or page bears the exact name (joined,",
           "#                 split or as a handle), in ANY line of business. Last field: the name as shown, who,",
           "#                 and the link you will cite in the report. Write the link bare, with a space or the",
           "#                 end of the line after it: every character up to there is read as part of the link.",
           "#   none        = the answer was read and nothing in it bears the exact name.",
           "#   not checked = the site refused, the fetch failed twice, or a person or hook denied it. Last field: why.",
           "#                 A refusal is a legitimate outcome when it is real. The final check takes a reason as",
           "#                 final only if it STARTS with one of these, then a colon and what happened:",
           "#                 %s." % ", ".join("'%s'" % o for o in FINAL),
           "#                 For a web search also: %s." % ", ".join("'%s'" % o for o in FINAL_WEB),
           "# A page bearing the exact name in ANY search result, also on a site not listed here, gets its own line:",
           "#   found | where | link | name, who",
           "# Only if this session has neither a web-search nor a page-fetch tool, add the line:",
           "#   %s | - | - | this session has no web search and no page fetch" % NO_TOOLS,
           "# outcome | place | address | what was seen"]
    for r in rows:
        out.append("%s | %s | %s | %s" % (r["outcome"], r["place"], r["address"], r["seen"]))
    return "\n".join(out) + "\n"


# A link in the ledger is taken whole: every character up to the next space. Nothing is trimmed from it,
# because a bracket, an apostrophe, a full stop or a "!" can be part of a page's address.
LEDGER_LINK_RE = re.compile(r"https?://\S+")
# A link in the report stands in running text. It ends at a space or at one of the marks that enclose a
# link in text and cannot stand in an address: < > " `. What may or may not belong to it at its end is
# decided by trying both (report_links).
REPORT_LINK_RE = re.compile(r"https?://[^\s<>\"`]+")
MAYBE_END = ".,;:!?*'|"         # may end the address, or the sentence, quote, emphasis or table cell around it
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


SEARCH_KEYS = ("q", "term", "query", "search", "keywords", "search_query", "s", "k", "text")


def address(u):
    """An address taken apart: (site with any port that is not the usual one, path, the parameters that
    matter, the fragment if it names a thing). Two links are the same page only if all four are equal.
    Nothing is cut from the text given: every character of it counts. What is not compared: http or
    https, capitals in the site name, a leading www., the usual port, one final "/", the order of the
    parameters, and parameters that only say where a visitor came from (TRACKING). The path keeps its
    capitals (youtu.be/AbC is not youtu.be/abc), and so do parameter names; a fragment counts when it
    carries a value or a route (#caseNumber=..., #/package), not when it is a place on the page."""
    try:
        p = urlsplit(u.strip())
        host, port = (p.hostname or "").lower(), p.port
    except ValueError:
        return None
    if not host:
        return None
    host = host[4:] if host.startswith("www.") else host
    if p.username is not None or p.password is not None:        # a login in the address is part of it
        host = "%s:%s@%s" % (p.username, p.password, host)
    if port is not None and port != {"http": 80, "https": 443}.get(p.scheme.lower()):
        host += ":%d" % port
    apple = host == "apple.com" or host.endswith(".apple.com")
    query = tuple(sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                         if not TRACKING.match(k.lower()) and not (apple and k == "uo")))
    frag = p.fragment if re.search(r"[=/]", p.fragment) and not p.fragment.startswith(":~:") else ""
    return host, p.path.rstrip("/"), query, frag


def report_links(report):
    """Every address that a link written in the report may stand for. A link in a sentence can be followed
    by a full stop, a closing bracket or a quote that is not part of it, and the text alone does not say
    which. So nothing is decided here: the link as written is one candidate, and so is each shorter form
    made by taking one such character off its end (a closing bracket only while it has no opening one
    inside the link). A finding is cited if its address equals one of the candidates. The price of this
    tolerance, stated: a report that cites only /wiki/Yahoo! also passes for a finding at /wiki/Yahoo."""
    out = set()
    for link in REPORT_LINK_RE.findall(report.replace("](", "] (")):       # [text](link): the text ends at "]"
        out.add(link)
        while link and (link[-1] in MAYBE_END or (link[-1] in ")]" and
                                                 link.count(link[-1]) > link.count("(" if link[-1] == ")" else "["))):
            link = link[:-1]
            out.add(link)
    return out


def is_search(u):
    """True for an address that asks a question, not the page of one thing: a search parameter, or a
    path step 'search' together with parameters. A package or a site that is merely called 'search'
    (registry.npmjs.org/search/latest, searchlight.com) is a page. Google Maps keeps the question in the
    path (/maps/search/<words>)."""
    a = address(u) if u.lower().startswith("http") else None
    if a is None:
        return True
    steps = [seg.split(".")[0].lower() for seg in a[1].split("/")]
    if re.search(r"(^|\.)google\.[a-z.]+$", a[0].split("@")[-1].split(":")[0]) and "/maps/search/" in a[1].lower() + "/":
        return True
    return ("search" in steps and bool(a[2])) or any(
        k in SEARCH_KEYS or "search" in k or (k == "action" and ("search" in v.lower() or "query" in v.lower()))
        for k, v in ((k.lower(), v) for k, v in a[2]))


def report_addresses(report):
    """Every address in the report, taken apart, plus every bare domain name written in it."""
    links = {address(u) for u in report_links(report)}
    links.discard(None)
    domains = {d.strip(".-").lower() for d in re.findall(r"(?<![\w@/.-])(?:[a-z0-9-]+\.)+[a-z]{2,}(?![\w-])", report.lower())}
    domains |= {a[0].split("@")[-1].split(":")[0] for a in links}
    return links, {d[4:] if d.startswith("www.") else d for d in domains}


def read_ledger(path):
    planned, rows = None, []
    for n, line in enumerate(read_text(path, MAX_LEDGER).splitlines(), 1):
        if line.startswith("# args: ") and planned is None:
            planned = line[len("# args: "):].strip()
        if line.startswith("#"):
            continue
        if not line.strip():
            continue
        parts = [p.strip() for p in line.rstrip("\n").split(" | ", 3)]
        parts += [""] * (4 - len(parts))
        rows.append({"line": n, "outcome": parts[0].lower(), "place": parts[1], "address": parts[2], "seen": parts[3]})
    return planned, rows


# Parameters that say where a visitor came from, not which page: these names and no others. (A store link
# of Apple's also carries uo=<number> for the same purpose; address() leaves it out on apple.com only.)
TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|gclsrc|dclid|gbraid|wbraid|msclkid|mc_cid|mc_eid|igshid|yclid|twclid|ttclid)$")
# Reasons that make "not checked" a final outcome rather than work left undone. A reason counts only if it
# STARTS with one of these openings; the ledger header and the final check print them. Free wording was
# read too kindly: "timed out once, did not try again" has the words of a second try.
FINAL = ("the person declined", "denied by permission", "site refused", "for the person to open")
# A web search is also closed when there is no tool for it, or when it failed, was run again and failed again.
FINAL_WEB = ("no web-search tool", "failed twice", "timed out twice")


def is_final(reason, openings=FINAL):
    low = re.sub(r"\s+", " ", reason.strip().lower())
    return any(low == o or (low.startswith(o) and not is_word_char(low[len(o)]) and low[len(o)] != "-") for o in openings)


MAX_LEDGER = 2 * 1024 * 1024
MAX_REPORT = 5 * 1024 * 1024


def finding_links(r):
    """Links that identify the finding itself: its own page, written in the last field, or the address
    when the address is the found page (a package, a shop, a domain). A search address is never the
    finding, wherever it is written."""
    urls = [u for u in LEDGER_LINK_RE.findall(r["seen"]) if not is_search(u)]
    if r["address"].startswith("http") and not is_search(r["address"]):
        urls.append(r["address"])
    return [u for u in urls if address(u)]


def _named(key, low):
    """A place's name occurs in the report as whole words."""
    return bool(key) and re.search(r"(?<![\w-])" + re.escape(key) + r"(?![\w-])", low) is not None


def _found_in(r, links, domains):
    if any(address(u) in links for u in finding_links(r)):
        return True
    m = re.search(r"/domain/([a-z0-9.-]+)$", r["address"].lower())
    return bool(m) and m.group(1) in domains          # a domain may be cited by its name alone


def planned_rows(header_args):
    """The plan rebuilt from the ledger's own '# args:' line, or None if it cannot be."""
    try:
        a = json.loads(header_args)
        name = clean_name(a["name"])
        kind = a.get("kind")
        if kind is not None and kind not in KINDS:
            return None
        countries = [c for c in a.get("countries") or [] if c in ("uk", "us", "eu", "intl")]
        stores = [c for c in a.get("stores") or [] if isinstance(c, str) and re.fullmatch(r"[a-z]{2}", c)][:5]
        return plan(name, kind, str(a.get("what") or "")[:200], countries, stores)[1]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def verify(ledger_path, report_path=None):
    """Returns (problems, tally_line). Each problem says what to do now."""
    try:
        planned, rows = read_ledger(ledger_path)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return ["cannot read the ledger %s (%s)" % (ledger_path, str(e)[:120])], ""
    wanted = planned_rows(planned) if planned else None
    if not wanted or not rows:
        return ["%s is not a ledger written by this version of variants.py --ledger (its '# args:' line is missing "
                "or damaged): write a new one with the same arguments and copy your outcomes into it" % ledger_path], ""
    no_tools = any(r["outcome"] == NO_TOOLS for r in rows)
    rows = [r for r in rows if r["outcome"] != NO_TOOLS]
    problems = []
    read = [r for r in rows if r["outcome"] in ("found", "none")]
    if no_tools and read:
        problems.append("the ledger says '%s', yet %d place(s) are 'found' or 'none', which means they were read. Delete "
                        "the '%s' line, or mark these 'not checked' if nothing was opened:\n%s"
                        % (NO_TOOLS, len(read), NO_TOOLS, "\n".join("      ledger line %d (%s)" % (r["line"], r["place"]) for r in read)))
    have = {(r["place"], r["address"]) for r in rows}
    gone = [w for w in wanted if (w["place"], w["address"]) not in have]
    if gone:
        problems.append("%d planned place(s) are missing from the ledger or were renamed (each planned line is looked "
                        "for by its place and address; an added line does not make up for it). Put these back, each "
                        "with an outcome; a place you did not open is 'not checked | ... | why':\n%s"
                        % (len(gone), "\n".join("      ? | %s | %s |" % (w["place"], w["address"]) for w in gone)))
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
        web_undone = [r for r in rows if is_web(r) and r["outcome"] == "not checked" and not is_final(r["seen"], FINAL + FINAL_WEB)]
        if web_undone:
            problems.append("the web searches were not run, so nothing was looked for. Looking the name up is what the "
                            "person asked for: no further consent is needed. Run now with the web-search tool:\n%s\n"
                            "      A real refusal is a legitimate outcome and passes: if the person said no or called the "
                            "name confidential, or a hook or permission denied the search, or the search service itself "
                            "refused (403, 429, robot check: do not retry), or there is no web-search "
                            "tool, say so. The reason must START with one of these, word for word, then a colon and what "
                            "happened: %s. So does a search that failed, was run again and failed again: start with "
                            "'failed twice' or 'timed out twice'. Any other wording is read as work left undone. Never "
                            "write it if it did not happen.\n"
                            "      (only if this session has no web-search and no page-fetch tool at all, add the "
                            "ledger line: %s | - | - | this session has no web search and no page fetch)"
                            % ("\n".join("      " + r["address"] for r in web_undone),
                               ", ".join("'%s'" % o for o in FINAL[:3] + FINAL_WEB[:1]), NO_TOOLS))
        todo = [r for r in rows if not is_web(r) and r["address"].startswith("http")
                and not r["seen"].startswith("for the person to open")]
        skipped = [r for r in todo if r["outcome"] == "not checked" and not is_final(r["seen"])]
        if todo and len(skipped) * 2 > len(todo):
            problems.append("%d of %d addresses are 'not checked' without a refusal: too few were read to say anything. "
                            "A failed shell download is not a refusal: open these now with the page-fetch or browser "
                            "tool (a site's refusal, or the person's or a hook's, passes when the reason starts with %s):\n%s"
                            % (len(skipped), len(todo), " or ".join("'%s'" % o for o in FINAL[:3]),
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
    try:
        report = read_text(report_path, MAX_REPORT)
    except (OSError, UnicodeDecodeError) as e:
        return problems + ["cannot read the report %s (%s): save the draft answer to a file first" % (report_path, e)], tally
    report = re.sub(r"<!--.*?(?:-->|\Z)", " ", report, flags=re.S)       # a comment is not seen by the reader
    low = re.sub(r"https?://(www\.)?", "", report.lower())
    links, domains = report_addresses(report)
    missing = [r for r in found if finding_links(r) and not _found_in(r, links, domains)]
    if missing:
        problems.append("%d namesake(s) in the ledger are not in the report. Add each with its link (one row in the "
                        "'What was found' table, even for another line of business: risk Low, unless the well-known marks rule in assess.md rates it higher; a registered domain "
                        "goes under Domains), and make the summary line agree. A link in the ledger is read whole, up to "
                        "the next space: if a bracket or full stop typed after it was taken into the link below, correct "
                        "the ledger line:\n%s"
                        % (len(missing), "\n".join("      %s: %s  %s" % (r["place"], r["seen"][:90],
                           finding_links(r)[0]) for r in missing)))
    nc_missing = []
    for r in nc:
        u = address(r["address"]) if r["address"].startswith("http") else None
        # by its own name or its whole address: a site shared with another place (two countries' stores) names neither
        if not (_named(r["place"].lower(), low) or (u is not None and u in links)):
            nc_missing.append(r)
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
