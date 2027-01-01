# Searching: own market first, then registers

Facts checked 2026-12-28 (registers: 2026-12-27; query forms measured 2026-12-28). Forms change: if a field named here is missing, read the site's help and say what you used.

## 1. The exact name where such products live

Registers show who filed, not who is trading. Rights from earlier use can limit a later registration (USPTO: https://www.uspto.gov/trademarks/search/comprehensive-clearance-search-similar-trademarks; UK: passing off, Trade Marks Act 1994 s.5(4)(a)). So look first, in the person's own country.

**A web search alone misses exact namesakes.** Search engines ignore the quotes and rank small listings out of sight: tried on 2026-12-28 with a coined name, two web searches returned nothing bearing it, while the addresses below showed three App Store apps, two Google Play apps, GitHub accounts and repositories, a Gumroad shop and both domains registered. So the plan is a list of addresses, not a list of ideas:

**Looking the name up needs no further consent**: the person asked for the check. Web searches, store and register searches and domain lookups run without a question; ask first only for uploading unreleased artwork, posting anywhere, a paid or account service, or a name the person called confidential.

1. `variants.py "<name>" --kind <software|goods|local|media> --what "<what is sold>" --countries <uk us> --ledger <file>` prints the web searches and the addresses for that kind and writes the ledger.
2. **Web searches, exactly as printed**: the quoted name alone, with the person's capitals; the same query a second time; the other spelling (joined or two words) as its own quoted query; only then the name with what it is. Why: over some 440 searches measured in real runs, the quoted name alone with its capitals returned an exact-name page in 65% of calls, with extra words 31%, lowercased in quotes 9%; and results differ from call to call. No `OR`, no lowercase, no added words in the first three. Variant spellings (section 3) the same way: quoted, alone, with a capital.
3. **Addresses: page-fetch or browser tool, never curl or a script.** A sandboxed shell has no network; its failure says nothing about the site and is not a refusal. After each, fill its ledger line, which has five fields (`outcome | place | address | code | what was seen`): `found` with the name as shown, who, and the link you will cite in the last field; `none`; or `not checked` with a code in the fourth field and a free note in the last. "Not checked" is for a site's own refusal, a fetch that failed twice, or a permission denied by the person or a hook. Write the link bare: in the ledger a link is read whole, up to the next space, so a bracket or full stop typed straight after it becomes part of it. The report must then carry that link character for character (paste it, do not retype it): `www.`, a final `/`, a capital or a parameter more or less makes it another link, and only closing punctuation may follow it before the next space.
4. `found` means a product, company, shop, account or package bears the exact name, in **any** line of business: it goes into the report (unrelated field: one row, risk Low, unless the well-known marks rule in assess.md rates it higher). A page bearing the exact name in **any** search result, also on a site that is not in the plan, gets a `found` line of its own. A registered domain is `found` too and goes under Domains.
5. Open the listing or site of each namesake in the person's own field before rating it.
6. Before sending: `variants.py --verify <ledger> <draft report>`. It fails, saying what to run or change, when a planned place has no outcome, the web searches were not run or more than half the addresses are "not checked" (unless the ledger carries the `no tools` line: a session with neither web search nor page fetch), a found namesake's link is not in the report, a not-checked place is not named in the report (it prints the lines to paste), or the report says "none" without naming what was read (it knows common English wordings only: check other wordings and other languages yourself).

**Added in 2.2.1** (the plan for an ordinary Latin name in the UK or US is unchanged):

- **A real refusal is a legitimate outcome.** If the person said no or called the name confidential, a hook or permission denied the request, there is no web-search tool, or a site refused (403, robot check, login), write `not checked` and, in the fourth field, the code that says why. The codes are a fixed list, printed at the top of every ledger: `the person declined`, `denied by permission`, `site refused`, `for the person to open` (the plan's own, for sites that defeat automated reading), `failed twice` (it failed, was run again and failed again), `no tool`, `no address` (the plan's own, where the name has no address to open). The plan's own two stand only on the lines the plan wrote them on: on any other line the check refuses them. A web search takes only `the person declined`, `denied by permission`, `site refused`, `failed twice` or `no tool`. The last field is a free note and is never judged; a `not checked` line without one of the codes fails the check. The check then passes, and tells you to open the report with "no web search was run" when none was. Addresses that end as `failed twice` or `no tool` are counted: when they are more than half, too little was read. A failed shell download, a single timeout or "I should ask first" has no code: the check still fails on those. Never write a code for something that did not happen. A ledger written by an earlier version (four fields, no code) is still read, and is checked against the places as that version planned them. A web search in it is closed only by the exact form: the last field must be one of `the person declined`, `denied by permission`, `site refused`, `no web-search tool`, `failed twice`, `timed out twice`, then a colon and what happened; any other wording on a web search fails the check. On an address of such a ledger any stated reason is read: the line passes, and is counted among the addresses not opened unless its reason has that exact form with `the person declined`, `denied by permission` or `site refused`; when more than half the addresses are counted so, too little was read. `for the person to open` stands only on the lines the plan wrote it on.
- **A finding is named by its own link.** A `found` line needs the link of the found page itself (the app's store page, the account, the company record) in the last field; the search address in the third field is not the finding, and a report that cites only the search address does not pass. What counts as a search address is a fixed table, not a guess from the link's parameters: the search pages this plan prints (the part before the first `?`: `itunes.apple.com/search`, `play.google.com/store/search`, `api.github.com/search/users` and `/search/repositories`, Companies House `/search/companies`, `nominatim.openstreetmap.org/search`, and the other search addresses in the table below), Google Maps `/maps/search/...`, and the search pages of Google, Bing, DuckDuckGo, Brave, Yahoo, GitHub, npmjs.com and PyPI. Any other link is a page: `https://x.com/<account>/status/123?s=20` is a finding link.
- **Names with accents or in another alphabet** are searched as written (`"Café Luna"`, `"Сокол"`), percent-encoded in addresses; a name with accents is also searched without them, and its domain is looked up both ways (the registries' `xn--` form for the name's own letters). Places whose address is the name itself (npm, PyPI, Gumroad, Shopify, itch.io) take Latin letters only: for a name with no Latin spelling the ledger lists them as not checked. The script does not transliterate: if the person also writes the name another way, run the plan for that spelling too.
- **Store country.** A store address always carries a real country code: `uk` → GB, `us` → US; for `eu` the German and French stores, and with no country the US store, are used and the plan says so. `--store es it` names the person's own app and podcast stores instead. The map follows `--countries`, whatever `--store` says.
- **US register queries**: the first ten as before, and always the exact dead-mark query (`LD:false`) after them.

**Addresses and what "none" looks like.** Each was opened on 2026-12-28 with a name that exists there and one that does not, by shell and by page-fetch tool; only those that told the two apart are used. No key or login. Keep to one or two requests per site.

| Place (kind) | Address | Name exists | "None" |
|---|---|---|---|
| App Store (software, media) | `itunes.apple.com/search?term=&country=&entity=software&limit=10` | a `trackName` bearing the name | `resultCount` 0, **or look-alikes only**: it pads with loose matches (16 results for a nonsense word) |
| Google Play (software, media) | `play.google.com/store/search?q=&c=apps&gl=` | listing with the name | "No results for ..." |
| GitHub accounts, repositories (software) | `api.github.com/search/users?q=`, `/search/repositories?q=...+in:name`; `OR` joins two spellings | items so named | `total_count` 0 |
| npm, PyPI (software) | `registry.npmjs.org/<name>/latest`, `pypi.org/pypi/<name>/json` | package record | HTTP 404. npm's own search is not used: it left an exact-name package out of its first ten |
| Gumroad shop (software, media) | `<name>.gumroad.com` | shop page | HTTP 404 |
| itch.io creator (media) | `<name>.itch.io` | creator page | HTTP 404 |
| Steam (media; software if a game) | `store.steampowered.com/api/storesearch/?term=&cc=&l=en` | items so named | `total` 0 |
| Apple Podcasts, Music (media) | `itunes.apple.com/search?term=&country=&media=podcast` | `collectionName` bearing it | `resultCount` 0 |
| Open Library (books) | `openlibrary.org/search.json?title=` | titles | `numFound` 0 |
| Shopify shop (goods) | `<name>.myshopify.com` | shop page, or a redirect to the shop's own domain | HTTP 404 "Store unavailable" |
| OpenStreetMap places (local) | `nominatim.openstreetmap.org/search?q=&countrycodes=&format=jsonv2` | places so named, with address | `[]` |
| Wikidata (goods) | `wikidata.org/w/api.php?action=wbsearchentities&search=` | labelled entries | empty `search`; "too busy" error: retry once |
| Companies House (UK) | `find-and-update.company-information.service.gov.uk/search/companies?q=` | companies with number | "There are no results that match your search" |
| Domains | `rdap.verisign.com/com/v1/domain/<name>.com`, `rdap.nominet.uk/uk/domain/<name>.co.uk` | record with registration date | HTTP 404 |
| By words in `--what` (two at most) | Open VSX, WordPress plugins, Docker Hub, crates.io, Hugging Face | items so named | count 0 or `[]` |

Also tested and working, but left out of the plan since 2.2.0 to keep it near ten addresses: Hacker News search (`hn.algolia.com/api/v1/search`), Bluesky account search, GLEIF company identifiers, a second spelling in the App Store, npm and PyPI.

On the addresses marked HTTP 404, a 404 **is** the answer "none"; any other failure (timeout, 403, 5xx, certificate error) is "not checked". Other endings (.io, .app ...): open `https://<name>.<ending>`; no keyless lookup was verified for them. The US has no single company register (state registries): the ledger carries it as not checked unless you search the person's state. A company name is not a trade mark (https://www.uspto.gov/trademarks/basics/trademark-process), and a domain gives no trade mark right; "not registered" does not mean it can be bought. Apple's Search API: no key, "approximately 20 calls per minute" (https://performance-partners.apple.com/search-api, read 2026-12-27).

**For the person to open** (the ledger carries them as not checked; name them, with the link, under "Not checked"; do not work around them). When tried on 2026-12-28: Etsy, Product Hunt, OpenCorporates and Crunchbase answered 403 with a browser check; LinkedIn and Instagram forbid automated access in robots.txt; itch.io search and Visual Studio Marketplace publisher pages are disallowed in robots.txt; YouTube sent every request to a consent page; Chrome Web Store, Google Maps, Facebook and TikTok build the page by script, so the fetched text did not show the name. Amazon: not verified as readable; treated the same.

For each real user note: URL, who, what they sell, where, earliest use visible, date seen. Skip pages that merely contain the word.

## 2. Registers

Only for the countries the person named. About ten queries each; `scripts/variants.py` orders them. Name the Nice classes first (1-34 goods, 35-45 services), each with its reason, plus those a competitor would file in.

| Register | Covers | Notes |
|---|---|---|
| USPTO, https://tmsearch.uspto.gov | US federal, live and dead | The old TESS system is retired. Full record of one mark: TSDR, linked from each result. |
| UK IPO, https://www.gov.uk/search-for-trademark | UK; by number, owner, keyword, phrase or image | |
| TMview | EUIPO, EU national offices, partner offices | |
| WIPO Global Brand Database, Madrid Monitor | International registrations, many national collections | |

All are free and browser-driven; no keyless API is assumed. Do not use paid scrapers or bulk copies; no paid service without the person's agreement on the cost; keep keys and personal details out of URLs and reports. A connected legal-research tool: test it on a known mark first and attribute each hit to it. Some of these sites refuse automated fetches: then that register is "not checked (site refused)"; give the link and the query, do not work around it. That is different from a tool failing: if a shell download is blocked or times out, open the same address with the page-fetch or browser tool before giving up, and carry on with the remaining lookups either way.

**USPTO field tags** (office handout: https://www.uspto.gov/sites/default/files/documents/TM-FederalTrademarkSearching-FieldTags-handout.pdf; full list https://tmsearch.uspto.gov/help): tags in capitals with a colon, **terms in lowercase**, straight quotes. `CM:` word mark incl. pseudo mark and translation · `LD:true` live / `LD:false` dead · `IC:025` class · `CC:009` coordinated (related) classes · `GS:` goods text · `DS:` disclaimer · `DC:` design code · `DE:` description · `OW:` owner · `SN:` / `RN:` numbers. Wildcards `?` one character, `*` any, not inside quotes. `AND`, `OR`, `AND NOT`, brackets. Example: `CM:*dog* AND LD:true AND IC:(009 042)`. Field tags cannot be mixed with the drop-down search.

**Other registers**: use the advanced form: mark text as exact, "contains", and the fuzzy/phonetic option where offered; territory; Nice class; status. Option names were not verified here; read them off the form.

Pitfalls:

- Search **dead** marks too: not a bar on the register, but the former owner may still trade. Keep them apart from live ones.
- A famous mark in **any** class that the name contains or resembles matters.
- Many disclaimers of a word (`DS:word`) or a crowd of live marks sharing it mean the word is weak: narrow rights for everyone, including the person.
- For the closest hits open the full record, not the result row. Record: mark, number, owner, status, classes, goods wording (quoted), dates, URL, date opened.
- If a result list was longer than what you opened, say which part you opened.

## 3. Variants: run a handful yourself

At least one each of: **spelling** (plural, joined or split, a dropped or doubled letter), **sound** (another spelling said the same way), **meaning** (a synonym, a translation into the market's languages, the parts of a coined word). Run each in one web search and any register that opens (the exact-name addresses of section 1 are not repeated for variants), and list them under "Searches run". Do not hand the reader a list of spellings to search. Meaning variants that only the person can judge: ask.

## Without a browser or search tool

Say "No register was searched in this session." Give the two or three queries most worth running per country named (from `variants.py`), the links, and offer to read what the person brings back. The strength rating still stands by itself; label the answer "analysis only".

A query log is kept only when the person asks for one: `variants.py --log FILE`, then `--check FILE` (a failed or refused search has blank counts, never 0; a search that was `run` or `cut off` needs its date, the query or image, and the counts). The log is a CSV file with exactly the columns the new log carries; a row with a cell too many or too few, a quote left open or a line break inside a cell makes the whole file unreadable (exit 2), because no row of it can then be trusted. A row counts as a register search only if its source is one of the names the new log carries (USPTO trademark search, UK IPO search, TMview, WIPO Global Brand Database, Madrid Monitor) or is written `register: <office>` for any other office; anything else is a web or store search, and a log without a register row that was run says "No register was searched".
