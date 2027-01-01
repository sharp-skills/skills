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
| secret command block / allow | `cat .env`, `cp .env /tmp/x` / `ls -la` | exit 2 / exit 0 |
| named override | `GOVERNANCE_OVERRIDE=1` + protected path | exit 0 |
| hook adapter | tool-call JSON on stdin (block, allow, own failure) | exit 2 / 0 / 0 with a warning |
| hook, shell command naming a no-touch path | `echo bad > config/registry.json` | exit 0 with an `ask` answer on stdout; exit 2 with `when_unsure: "block"` |
| hook, command word that fits only a two-star secret glob | `npm install jsonwebtoken`, `cat config/credentials.json` | asked (blocked with `when_unsure: "block"`); `Read` of the same file: exit 2 |
| hook, write tool with no known path field | `Write` with `target` | the same: asked or blocked, never passed in silence |
| hook started in another folder than the project (`--root demo`) | relative paths in commands and edits; `cwd` of the call | the same answers as from inside |
| not read (stated in the table of `SKILL.md`) | `cd config && echo x > registry.json`, `rm -rf config`, `rm config/"my file.json"`, `rm $DIR/registry.json`, `rm data/a,b.csv` | silent |
| `**/` zone | `auth/login.py`, `src/auth/login.py`; `**/auth/**/login.py` with none, one or both `**/` empty | exit 2 |
| name with a blank in a command | `echo test > "My Documents/payroll.csv"`, also in single quotes, with `\ `, and relative to the call's `cwd` (`rm "my file.json"`) | asked |
| shell wildcard | `cat .env*` (caught by the listed pattern) / `cat .e*` | exit 2 / silent (a stated limit) |
| drift | snapshot → clean → mutate `demo/config/app.json`, or add `demo/config/new.json` → dirty | 0 → 0 → 2 |

Every call is listed in `cases.json` with the files it reads and the result it must give. The hook has
more than one answer to a bad config, so its cases list them: a damaged rule inside the config is
skipped with a warning (exit 0, or exit 2 if a healthy rule still blocks), and a config that cannot
be read at all blocks (exit 2).

`zones.json` here is a minimal working config; the full field reference is in
`references/wiring.md`.
