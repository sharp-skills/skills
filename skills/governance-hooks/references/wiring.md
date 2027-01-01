# Wiring governance hooks

Facts about Claude Code on this page were read in its documentation on 2027-01-01:
[hooks](https://code.claude.com/docs/en/hooks), [permissions](https://code.claude.com/docs/en/permissions),
[sandboxing](https://code.claude.com/docs/en/sandboxing),
[sandbox setup](https://code.claude.com/docs/en/sandbox-setup).

## Three layers, and what each one is for

| Layer | What it sees | What it is for |
|---|---|---|
| This hook | The path field of a file-tool call; the **text** of a shell command | Stops the accident and tells the model why. Of a shell command it reads only the names the text writes out (the table "What this check reads" in `SKILL.md`), so a command that reaches the file another way passes. |
| Permission rules (`Edit(...)`, `Read(...)` deny) | File tools always; shell commands where the harness can analyse them | The harness's own refusal, which also feeds the sandbox. |
| Operating-system sandbox | Every shell command and the programs it starts | Limits what a command can write and read while it runs, whatever its text says. |

The Claude Code documentation is plain about the limits of text matching: command patterns that
constrain arguments "are fragile", and a rule on a command "isn't a security boundary around the
program". It says the same of its sandbox ("isn't a security boundary": a command can be rerun
outside it unless you turn that off) and points to a container or virtual machine for an agent that
must be contained. Use all three layers; do not present the hook alone as enforcement.

## zones.json shape

```json
{
  "override_env": "GOVERNANCE_OVERRIDE",
  "when_unsure": "ask",
  "no_touch": [
    {"path": "config/registry.json", "reason": "single source of truth"},
    {"path": "config/protocols/*",   "reason": "core protocol files"},
    {"path": "migrations/*",         "reason": "immutable once applied"},
    {"path": "**/auth/**",           "reason": "needs a security review: ask the owner"}
  ],
  "secret_globs": [".env", ".env.*", "*.pem", "*.key", "*credentials*", "*token*", "id_rsa*"],
  "secret_cmd_patterns": ["\\bcat\\b[^|;&]*\\.env\\b", "printenv", "\\benv\\b\\s*($|\\|)"],
  "drift_files": ["config/*.json", "config/protocols/*.md"],
  "write_tools": ["Edit", "Write", "NotebookEdit"],
  "read_tools": ["Read", "Grep"],
  "shell_tools": ["Bash", "PowerShell"]
}
```

Field notes:

- `no_touch[].path` and `secret_globs` are globs matched against the path relative to `--root`
  and against the file name. `*` crosses folders (`migrations/*` covers `migrations/2026/001.sql`
  and the folder `migrations` itself). Each `**/` may stand for no folder, on its own: `**/auth/**` covers
  `auth/login.py` and `src/auth/login.py`. Letter case is ignored.
- A rule may also be written from the top of the disk (`/etc/app/*`) or from the home folder
  (`~/.aws/*`); it is then matched against the full path. A leading `./` is ignored.
- Of a shell command the hook reads names: each word (the text between blanks and the characters
  `; | & < > ( ) ' " = , : @ { } $` and the backquote; a blank written `\ ` stays inside the word)
  and the whole text between a pair of `"` or of `'`. Each name is tried as a path against both
  lists. That is how a name with a blank is read (`echo x > "My Documents/payroll.csv"`). The
  table "What this check reads" in `SKILL.md` is the full list, with what is not read.
- A shell wildcard or a variable in a command is not expanded: `cat .e*` does not write out `.env`. Keep a
  `secret_cmd_patterns` entry for the commands you most fear (the sample has one for `cat … .env`),
  and rely on the sandbox for the rest.
- A relative path, in a file tool or among the names of a command, is tried from three folders:
  the `cwd` field of the tool call, `--root`, and the folder the hook runs in.
  A hit from one of them counts. A `cd` inside the command is not followed:
  `cd config && rm registry.json` passes.
- A command that names only a folder **above** a zone is not read: with the zone
  `config/registry.json`, `rm -rf config` and `mv config old` pass. (Asking for them would mean
  asking for `ls config` too.) Protect the folder itself with a zone such as `config/*`
  where that matters, and with the `Edit(...)` deny rules below.
- `no_touch[].reason` is not decoration — it is what the blocked model reads.
  Write it as an instruction ("request a review via the owner"), not a label.
- In a shell command a name that fits a precise
  secret glob (`.env`, `.env.*`, `*.pem`, `id_rsa*`) blocks the command. A glob with a star on
  both sides (`*token*`, `*credentials*`) also fits ordinary words such as `jsonwebtoken`, so in a
  command it only asks a person (or blocks with `when_unsure: "block"`); `head token.json` is
  asked about too. On a file tool a two-star glob blocks like the others, so `*token*` stops a read of `token.json`
  and of `src/tokenizer.py`. For a file that a command must never touch, add a precise glob
  (`credentials.json`, `*token*.json`).
- `secret_cmd_patterns` are regexes over the raw command text, for commands that expose secrets
  without naming a file (`printenv`). Keep them few: a pattern that misfires on routine commands
  gets the hook removed by an annoyed human.
- `when_unsure` is what the hook does when it cannot decide: a shell command names a no-touch
  path (it may only read it), a name in a command fits only a two-star secret glob, a tool in `write_tools` has no path field the hook knows
  (`file_path`, `notebook_path`, `path`), or a tool in `shell_tools` has no `command`. `"ask"` (the default) hands the call to a person through
  Claude Code's `permissionDecision: "ask"`; in a run where nobody can answer, Claude Code denies
  the call. `"block"` refuses it (exit 2). **On a harness that does not read that JSON, set
  `"block"`**: there `"ask"` would be an allow.
- `write_tools`, `read_tools`, `shell_tools` say how to read a tool's input. A tool the matcher
  sends and no list names is read like this: its path field as a write; without
  one, each text in its input, whole and as a command. An MCP tool that writes files is covered that way;
  list it in `write_tools` to have only its path field read.
- `drift_files` are globs relative to `--root`. Put the sources of truth
  here (registry, protocols) — and `zones.json` itself.
- The config is read against a fixed shape before any rule is used: only the
  keys above; a glob, path or tool name is non-empty text on one line without
  control characters (a NUL in a glob is damage, not a glob that matches
  nothing); a pattern must compile; a no-touch rule is an object with a `path`
  and at most a `reason`; a `drift_files` entry is a relative pattern that
  stays under `--root`. Anything else is named as `file: place: what is wrong`,
  whichever list it is in and whether or not an earlier rule already matched.
  A direct command then exits 2 and gives no other answer; `hook` prints a
  `WARNING`, applies the healthy rules and otherwise allows. The same goes for
  the tool call the hook reads: a field of the wrong type is named in the warning
  and treated as absent.

## Hook wiring (Claude Code, `PreToolUse`)

In `.claude/settings.json` of the project, with the skill folder installed at
`.claude/skills/governance-hooks/` and `zones.json` in the project root:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Edit|Write|NotebookEdit|Read|Grep|Bash|PowerShell",
        "hooks": [{"type": "command",
                   "onFailure": "block",
                   "command": "S=\"${CLAUDE_PROJECT_DIR}/.claude/skills/governance-hooks/scripts/governance_check.py\"; [ -f \"$S\" ] && command -v python3 >/dev/null || { echo \"governance hook: python3 or the script $S is missing, so nothing can be checked. Every matched tool call is refused until the hook settings are fixed.\" >&2; exit 2; }; python3 \"$S\" hook --config \"${CLAUDE_PROJECT_DIR}/zones.json\" --root \"${CLAUDE_PROJECT_DIR}\""}]
      }
    ]
  }
}
```

Why the command looks like this:

- **Absolute paths through `${CLAUDE_PROJECT_DIR}`.** A hook runs in the agent's current folder,
  which changes after `cd`. A relative script path then fails, and a relative `--root` quietly
  points at the wrong folder, so protected files stop matching. `${CLAUDE_PROJECT_DIR}` is "the
  directory the session started in": start Claude Code in the project root, or replace the three
  placeholders with the absolute path of the project. Without `--root`, `hook` uses
  `$CLAUDE_PROJECT_DIR` when it is set.
- **A missing script is said out loud.** Without the test, `python3` answers a wrong path with exit
  code 2 and "can't open file", and exit 2 blocks every matched call with no hint why. The test
  keeps the block (nothing can be checked) and names the cause.
- **`"onFailure": "block"`** (Claude Code v2.1.295 or later): a hook that ends with any code other
  than 0 or 2, for instance because a file of the skill is missing, is by default a "non-blocking
  error" and the call goes ahead with only a `hook failed` notice. This line turns that into a
  block. On an older version, leave the line out and watch for that notice.
- **The matcher** is a list of exact tool names. To cover tools of an MCP server that write
  files, add a second entry with the matcher `mcp__<server>__.*` and the same command.
- Installed elsewhere (`.agents/skills/…`, a shared folder)? Change the path in `S=`.

What the adapter answers:

- stdin: `{"tool_name": "...", "tool_input": {...}}`, and `cwd` if the harness sends it
- exit 2 = block; stderr goes to the model as the reason
- exit 0 with `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", ...}}`
  on stdout = ask a person
- exit 0 with nothing on stdout = allow
- input that is not JSON, a damaged rule or a fault in a check = exit 0, with a `WARNING` on stderr
  and as `systemMessage` on stdout, which Claude Code shows to the user (stderr of a hook that
  exits 0 is not shown to the model; it is in the debug log)
- missing or unreadable `zones.json` = exit 2 (blocks: without rules nothing is guarded)

For another harness, compare these points with its own hook contract before relying on the
adapter; nothing here was tested outside Claude Code's documented contract, and the hook was not
run inside a live session for this guide, only fed tool calls by hand.

Test the wiring once: from a subfolder of the project, ask for an edit of a protected file
(expect a block that names the zone) and for `echo x >> <protected file>` (expect a question).

Keep the hook settings and `zones.json` themselves in a no-touch zone — otherwise the first
thing a confused agent edits is the guard.

## Permission rules and sandbox next to the hook

Deny the same paths in the harness itself. In `.claude/settings.json`:

```json
{
  "permissions": {
    "deny": [
      "Edit(/config/registry.json)",
      "Edit(/migrations/**)",
      "Read(./.env)",
      "Read(./.env.*)"
    ]
  }
}
```

A path that starts with one `/` is relative to the settings source (for a project's settings
file, the project); `./` is relative to the current folder. `Edit` rules cover every built-in tool that edits files; `Read`
deny rules are applied to `Grep` and `Glob` too, on a best-effort basis. In a shell command that
Claude Code can analyse, the rules also cover redirections and file commands it recognises, but a
script that opens the file itself is not stopped by them. That is the sandbox's job.

Turn the sandbox on with `/sandbox`, or in `~/.claude/settings.json` (or the project's
`.claude/settings.local.json`):

```json
{
  "sandbox": {
    "enabled": true,
    "allowUnsandboxedCommands": false,
    "failIfUnavailable": true
  }
}
```

- `enabled`: shell commands (Bash, PowerShell, Monitor) and the programs they start run under
  operating-system limits. File tools, hooks and local MCP servers do not: for file tools the
  permission rules above decide.
- Claude Code can apply `Edit(...)` and `Read(...)` deny rules from the settings files to sandboxed
  commands as write and read limits, so the rules above also stand between shell commands and the
  zones. Check it once with a test command on a protected file.
- `allowUnsandboxedCommands: false` (strict sandbox mode): a failed command cannot be retried
  outside the sandbox.
- `failIfUnavailable: true`: Claude Code refuses to start when the sandbox cannot run, instead of
  running commands without it.
- Secrets outside the project: `sandbox.credentials.files` with `{"path": "~/.npmrc", "mode": "deny"}`
  entries; see the sandbox setup page.
- The sandbox runs on macOS, Linux and WSL2. By the documentation's own words it "isn't a security
  boundary"; to contain an agent you do not trust, run Claude Code in a container or virtual machine.

## CI wiring (drift)

```yaml
- name: Governed config drift check
  run: |
    python3 .claude/skills/governance-hooks/scripts/governance_check.py drift-check \
      --config zones.json --lock governance.lock.json
```

`drift-check` reports files of the snapshot that were changed or deleted. With `--config` it
also reports files that match `drift_files` now and are not in the snapshot (added since the
review); without `--config` added files are not looked for, and the success line says so. A
change of the `drift_files` list itself is seen only if `zones.json` is one of the governed files.

Commit `governance.lock.json`. Refreshing it (`drift-snapshot`) must be a
reviewed change: the diff of the lock file *is* the review of the config
change. A CI job that re-snapshots automatically is a gate that agrees with
everything.

## Session-start pattern

Run `drift-check` at session start as well as in CI: an agent session that
begins on drifted config should know before it builds on it. Pair with the
registry validator from `registry-ssot` — drift says "something changed",
the validator says whether what changed is still coherent.

## Override discipline

- One env var, named in the config, default off.
- Set it in the shell for a maintenance window; never export it in profiles,
  CI configs, or wrapper scripts.
- Grep for the variable name in the repo as part of security review — any
  committed occurrence is a finding.
