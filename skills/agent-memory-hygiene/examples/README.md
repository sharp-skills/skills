# agent-memory-hygiene examples

Fixtures that prove the lint offline. Run `sh selftest.sh` (stdlib only; passes a
fixed `--now` so the freshness check is deterministic).

| File | Role |
|---|---|
| `store.good.json` | Four entries the lint finds nothing in when run with `--now 2026-07-06T00:00:00Z` — each has a source and a date, no known secret form, and the one untrusted-sourced entry is typed `note`, not `fact`. Without `--now` they are reported as too old. |
| `store.bad.json` | One entry per rot: a secret (password + API key), a missing `source`, a 2024 entry (stale vs `--now` 2026-07-06), an inbound-DM "fact" (poison), and a duplicate of another entry. |
| `cases.json` | The calls `selftest.sh` makes: the two stores, and small inline stores. The cases named `M1 …` to `M23 …` back the rows of the table "What this check reads" in `SKILL.md`. The key-like strings in it are made up. |
| `selftest.sh` | Asserts nothing found → 0; each finding and the size cap → 1; missing store → 2. |

Try it:

```bash
python3 ../scripts/memory_lint.py --store store.bad.json --now 2026-07-06T00:00:00Z
python3 ../scripts/memory_lint.py --store store.good.json --now 2026-07-06T00:00:00Z --max-entries 2   # trip the size cap
```

The secret patterns are a list of known forms (rows M8–M19 of the table), so a
clean run means "none of these found", not "no secrets". Extend `SECRETS` in `scripts/memory_lint.py` for
your own credential formats; tune `--max-age-days` to how fast your facts go stale.
