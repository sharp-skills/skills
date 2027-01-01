# Examples — governance-hooks

Run the self-test (no network, stdlib only):

```bash
sh selftest.sh
```

| Check | Fixture / input | Expected |
|---|---|---|
| no-touch allow | `src/main.py` | exit 0 |
| no-touch block | `config/registry.json`, `migrations/001_init.sql` | exit 2, reason on stderr |
| secret read block | `.env` | exit 2 |
| secret command block / allow | `cat .env` / `ls -la` | exit 2 / exit 0 |
| named override | `GOVERNANCE_OVERRIDE=1` + protected path | exit 0 |
| hook adapter | tool-call JSON on stdin (block, allow, fail-open) | exit 2 / 0 / 0 |
| drift | snapshot → clean → mutate `demo/config/app.json` → dirty | 0 → 0 → 2 |

Every call is listed in `cases.json` with the files it reads and the result it must give. The hook has
more than one answer to a bad config, so its cases list them: a damaged rule inside the config is
skipped with a warning (exit 0, or exit 2 if a healthy rule still blocks), and a config that cannot
be read at all blocks (exit 2).

`zones.json` here is a minimal working config; the full field reference is in
`references/wiring.md`.
