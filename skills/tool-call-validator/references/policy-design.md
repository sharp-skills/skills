# Tool-call policy design

Loaded on demand. How to write the tool schema, design destructive patterns,
wire the check, and handle a rejection well.

## The tool schema is a source of truth

`tools.json` declares every tool the agent may call and, per tool, its required
arguments, whether it is destructive, and any destructive argument patterns.
Because an unknown tool is rejected, this file is load-bearing: an incomplete
schema blocks legitimate work, a stale one lets a removed tool through. Keep it
where the rest of your wiring truth lives (`registry-ssot`) and update it in the
same change that adds or removes a tool — never as an afterthought in a prompt.

Minimal shape:

```json
{"tools": {
  "bash":       {"required": ["command"],
                 "destructive_patterns": ["(?<![\\w-])rm(?![\\w-])", "\\bdrop\\s+table\\b", "\\btruncate\\b"]},
  "write_file": {"required": ["path", "content"], "destructive": true},
  "read_file":  {"required": ["path"]},
  "http_get":   {"required": ["url"]}}}
```

## Destructiveness lives in the argument, not the tool name

`bash` is not destructive; `bash` running `rm -rf /` is. `write_file` usually
is (it overwrites). So model destructiveness two ways:

- **`destructive: true`** — the tool is *always* side-effectful (write, delete,
  deploy). Every call needs approval.
- **`destructive_patterns`** — regexes, matched ignoring case, for tools that
  are usually safe but can be dangerous (`bash`, `sql`). Each is tried on each
  text in the call's arguments (keys and values, at any depth; a number, `true`
  or `false` as the script prints it; null is skipped), and on the values joined by single spaces — so `["rm", "-rf", "x"]`
  and `{"cmd": "rm", "flags": "-rf"}` are seen like `rm -rf x`. The exact forms
  are in the table "What this check reads" in `SKILL.md`. Cover the
  irreversible verbs you actually run: `rm`, `drop table`, `truncate`, `mkfs`,
  `> /dev/sd`, force-push, `DELETE FROM ... ` without a `WHERE`.

Write the pattern for the command, not for one spelling of it. `rm -rf` misses
`rm -fr`, `rm -r -f` and `rm --recursive`; the sample's
`(?<![\w-])rm(?![\w-])` matches `rm` as a word of its own, with any flags,
and leaves `npm`, `firmware` and `docker run --rm` alone. The price is that a
harmless `rm tmp.txt` asks for approval too. (Version 1.0 of the sample listed
`rm -rf` as plain text, which also fitted a word that only ends in `rm`, as in
`farm -rf x`; the sample no longer reports that.)

A pattern list catches the forms it lists and nothing else. A shell can delete
through `find -delete`, `git clean`, a script it wrote a moment ago, a variable,
an encoded string; no list covers them, and the check's success message says so.
So decide by the cost of one miss:

- a miss is cheap (a scratch folder, a CI box you rebuild) → patterns are enough;
- a miss is costly → mark the tool `destructive: true`, so every call needs
  approval, or run it in a sandbox that cannot reach what matters
  (`agent-isolation`). Keep the patterns only as an early, readable warning.

## Approval must come from outside the model

`approved: true` is the consent signal for a destructive call. It must be set by
a human, a policy engine, or an allowlist rule — **never by the model that
proposed the call**, or you have built self-approval. In practice: the check
runs, a destructive call without approval is surfaced to a human-in-the-loop
(see `agent-isolation`'s irreversible-action gate), the human approves, and only
then does the approved call re-enter the executor.

## Placeholders: more common than you think

Models emit unfilled placeholders — `<path>`, `TODO`, `assumed`,
`your-api-key-here`, `""`. Each is a value the model *intended* to resolve and
didn't. Executing on one writes to the literal path `<path>` or POSTs an empty
body. The placeholder regex (`PLACEHOLDER` in the script) is a list of six known
forms: a text that is, as a whole, in angle brackets, the words `TODO`, `FIXME`, `assumed`,
`xxx`, `your-...-here`, and a blank text. It is tried on the texts of the
arguments: keys and text values, inside lists and objects too, the argument's
own name included. So `["printf", "%s", ""]` is reported for its empty text even though it
was meant; if your tools take empty texts, drop `|^\s*$` from the regex. It does not see `cat <path>` (the brackets are only part of the text) or
forms it was never given, and it does report honest text that contains one of
the words (a file whose content says "TODO"). Extend or narrow it for your
domain (ticket ids like `PROJ-000`, sample hosts like `example.com` when that's
never real for you).

## Where to wire it

- **Pre-dispatch hook / wrapper.** The check belongs *between* the model's
  proposed call and the executor — a `PreToolUse` hook in Claude Code, a
  middleware around function-call dispatch in an SDK, a wrapper on the tool
  runner in LangGraph/CrewAI. The wrapper writes the proposed `{tool, args}`
  (and `approved`, taken from a person or a policy) as JSON lines, runs the
  script, and dispatches only on exit `0`. Exit `1` = violations, with reasons;
  exit `2` = the input could not be read, so nothing was judged — do not
  dispatch on `2` either. The script itself blocks nothing.
- **Batch/plan review.** When an agent emits a *plan* of several calls at once,
  run the whole batch through so the redundant-repeat check has the batch to
  compare against. Checked one call at a time, it has nothing to compare and
  finds no repeats; it does not read earlier batches.

## Handle rejections so the model can recover

A bare "denied" produces retry loops (the same lesson as `status-gates` and
`governance-hooks`). Return *why*, in terms the model can act on:

- placeholder → "arg `path` is still `<path>`; resolve it to a real path and
  re-issue."
- unapproved destructive → "this call matches the pattern for `rm`; request
  approval before it can run."
- redundant → "this exact call is already in this batch; use the prior result."

The model reads the reason and routes around it legitimately, instead of
rephrasing the same bad call.

## What this check is not

It is not a sandbox and not a permission system — it checks the *shape* of a
call against what you declared: names, required arguments, listed placeholder
forms, listed destructive patterns, repeats with equal arguments. It does not know what a
command will do, and it does not contain what a call can do once approved or
once it slips past the patterns.
Containment is `agent-isolation` (what capabilities share a session) and the
runtime's own sandbox. Layer them: this catches the listed kinds of wrong call early
and cheaply; isolation bounds the damage of the ones that get through.
