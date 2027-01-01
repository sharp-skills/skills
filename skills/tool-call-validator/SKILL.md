---
name: tool-call-validator
description: Check an agent's proposed tool calls before they execute — known tool, required arguments present, no listed placeholder form, approval for calls that are marked destructive or match a destructive pattern you listed, no exact repeats — so these kinds of model mistake are caught before they become a side effect, and shrink what needs validating by pinning the parameters that never legitimately vary instead of delegating them all to the model. Use this when an agent can run shell commands, write files, call APIs, or otherwise act with consequences; when you see loops of the same call fired repeatedly; when a tool ran on a placeholder path the model never filled in; or when defining a tool's parameters. Works for any runtime whose proposed calls you can write out as JSON lines (Claude Code, OpenAI/Codex function calls, LangGraph/CrewAI tool nodes) — it inspects the call, not the model. It reports; your harness does the blocking.
license: Apache-2.0
metadata:
  version: "1.1.0"
---

# Tool Call Validator

A human calling a tool has intent; a model calling a tool has a probability distribution. Most of the time they coincide — and then the model proposes `rm -rf node_modules`, decides the call "seemed to hang," and proposes it twice more; or it writes to `<path-to-config>` because it never resolved the placeholder; or it fires the same fetch seven times "to be sure." None of these are exotic — they're the ordinary texture of a model driving tools under uncertainty. This skill is a **pre-flight check between the proposed call and the executor**: cheap, deterministic, and it inspects the call, not the model, so it works under any runtime that can hand it the proposed calls. The script reads a file of calls and reports; nothing is blocked until your harness refuses to dispatch on a non-zero exit.

It is the runtime cousin of `mechanize-agents`' rule that LLM-authored payloads are untrusted input — here the untrusted thing is the whole tool call.

## The four rejections

1. **Unknown tool.** The tool isn't in the declared schema — a typo or a hallucinated tool name. An unrecognized tool is a hard stop, not a best-effort guess.
2. **Incomplete or placeholder arguments.** A required argument is missing or empty, or a text in the arguments has one of six listed placeholder forms. Executing on a guessed value is exactly how the wrong file is overwritten or the wrong record deleted. Reject and make the model resolve it first.
3. **Unapproved destructive call.** The tool is marked destructive, or the arguments match a destructive pattern you listed (the sample lists the command `rm`, `drop table`, `truncate`, `mkfs`, `> /dev/sd`). Destructive calls require explicit approval — a flag a human or a policy sets — not the model's confidence. This is the same "dry-run by default, execution by explicit consent" discipline `mechanize-agents` applies to side-effectful handlers.
4. **Redundant repeat.** The same tool with the same arguments came earlier in the batch: the "it didn't seem to work, run it again" loop. Redundant reads waste budget; redundant writes and requests cause real double-effects.

## What this check reads

Of each line of the calls file the script reads `tool`, `args` and `approved`. The table is the whole promise: a form that is not in it is not reported, and the success message says so. Each row is a case in `examples/cases.json`.

| Rejection | The form that is read | Example that is reported |
|---|---|---|
| Unknown tool | `tool` is not a key of the schema's `tools`, compared as written; or the line has no `tool` | `{"tool": "Bash", …}` when the schema lists `bash` |
| Required argument | a name in the tool's `required` is not a key of `args` | `write_file` without `content` |
| | its value is null, `[]`, `{}`, or a list or object that holds only those | `{"path": [null, []]}` |
| Placeholder: a text in `args` — a key or a text value, at any depth, the argument's own name included — that | is, as a whole and on one line, `<…>` | `"<path-to-config>"`, `{"<key>": "val"}` |
| | holds `TODO`, `FIXME`, `assumed` or `xxx` as a word, in any letter case | `"TODO: fill in"` |
| | holds `your-…-here` | `"your-api-key-here"` |
| | is empty or blank | `""`, `["printf", "%s", ""]`, `{"": "val"}` |
| Destructive, when `approved` is not `true` | the tool has `"destructive": true` | any `write_file` call |
| | a pattern of the tool's `destructive_patterns` (a regular expression, letter case ignored) is found in one text of `args`: a key or a value, at any depth; a number, `true` or `false` is read as the script prints it (`1000.0` for `1e3`) | `{"command": "rm -fr data"}`, `{"command": {"rm": ["-rf", "data"]}}` |
| | … or in the values of `args` joined by single spaces, in the order of the file | `["DROP", "TABLE", "users"]`, `["kill", "-9", 4242]` |
| Redundant | an earlier line of the same file has the same `tool` and equal `args`: equal as JSON values, so key order does not count and `true` does not equal `1`; whole numbers are compared exactly, numbers with a fraction or an exponent as floating-point numbers, and a whole number never equals one of those (`1` and `1.0` are not a repeat) | the same `rm -rf node_modules` twice |

Limit of these rows: a number with a fraction or an exponent (`0.5`, `1e3`) is a floating-point number, which the destructive patterns see as Python prints it, and two such numbers that differ only beyond about 17 digits count as equal.

Not read, so the check passes them without a word:

- a placeholder that is only part of a text (`cat <path>`, ` <path> ` with blanks around it), and placeholder forms other than the six;
- a destructive command in a form your patterns do not list: `find -delete`, a script file, an encoded command;
- a repeat that differs in spacing, letter case or an extra flag, and calls in earlier files;
- a null outside a required argument, and keys of a call line other than `tool`, `args`, `approved`.

In the other direction, real text that uses one of the listed words (a file whose content says "TODO") and an empty text that was meant are reported too. Where one missed destructive command is costly, mark the tool `destructive` so that each of its calls needs approval, or run it in a sandbox.

`extract_tools.py` reads two things of each tool in an MCP list: `name` and the `required` list of its input schema. It refuses (exit 2) a second tool with a name already seen, compared as written, and a tool that carries both `inputSchema` and `input_schema` unless the two are the same JSON (key order aside; `1` and `1.0`, `true` and `1` count as different).

## Shrink the surface before you validate it

Validation happens at call time. There is a cheaper control one step earlier, at **tool-definition
time**, and it is routinely skipped: every parameter a tool exposes is either **pinned** — fixed by
whoever wired the tool up — or **delegated** to the model. That choice is yours to make per
parameter, and most tooling defaults to delegating everything, because it is one less decision and
it demos well.

**A pinned parameter is not the model's to get wrong.** It needs no placeholder check, no destructive-pattern scan,
no approval flag, and it cannot be steered by an injected instruction. Every parameter you pin
removes a class of failure instead of catching it.

So decide deliberately, and delegate only what genuinely varies with the task:

| Usually pinned | Usually delegated |
|---|---|
| which calendar, which repo, which table | the event title, the commit message, the query |
| the recipient list of a broadcast | the body of a single reply |
| the root of a write path | the filename under it |
| region, environment, tenant | the record being acted on |

The four rejections above exist for what remains delegated. This section is about not digging the
hole; the validator is the net under it. Related: `prompt-injection-guard` — a pinned parameter is
one an injected instruction cannot reach, which is why the pin/delegate split is a security decision
and not only a correctness one.

## Why a check, not a prompt

You can *ask* a model to double-check its tool calls (many system prompts do — the draft this skill grew from was a "pre-flight checklist" the agent runs on itself). That help is real but it degrades under exactly the pressure that produces bad calls: a crowded context, a retry loop, a long session. A deterministic check outside the model doesn't degrade — it also doesn't understand: it catches the forms it was given. Keep the self-check in the prompt if you like; put the *enforcement* in code.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/tool_call_check.py` | **RUN** | Checks a JSONL batch of proposed calls against a tool schema, in the forms of the table above: unknown tool, missing/empty/placeholder args, unapproved call that is marked destructive or matches a listed pattern, repeat. Exit 0 = no violation found in those forms, 1 = violations, 2 = bad input; dispatch only on 0. |
| `scripts/extract_tools.py` | **RUN** | Build the allowlist schema from a real MCP `tools/list` (names + required args), so the source of truth is the server, not your memory. Flags for human destructive-review in two buckets — general executors (`bash` → add `destructive_patterns`, or mark `destructive` if a miss is costly) vs side-effecting names (→ mark `destructive`) — but never guesses destructiveness. Two tools with one name, or one tool with two input schemas that differ, are refused (exit 2), not merged. The name lists are hints: a tool that is not flagged may still be destructive. |
| `references/policy-design.md` | **READ** | Writing the tool schema, destructive-pattern design, where to wire the check (pre-dispatch hook), and what to do on a rejection. |
| `examples/selftest.sh` | **RUN** | Runs every case in `examples/cases.json`: each rejection, and ordinary calls that must pass. |

```bash
python3 .../tool_call_check.py --schema tools.json --calls proposed.jsonl
```

## Common pitfalls

- **Allowlisting by omission.** A tool not in the schema is rejected — good — but that means the schema must be complete and current, or legitimate tools get blocked. Treat it as the source of truth (see `registry-ssot`).
- **Destructive by name only.** `bash` isn't destructive; `bash` running `rm -rf` is. Detect destructiveness on the *argument value* via patterns, not just a per-tool flag.
- **Trusting the pattern list.** Patterns catch the forms you list and no others. Match the command, not one spelling of it (`rm -rf` misses `rm -fr` and `rm -r -f`), and still expect misses: a shell has many ways to delete. When any miss would be costly, mark the tool `destructive` or sandbox it (`agent-isolation`).
- **Approval as a model-set field.** `approved:true` must come from a human or a policy layer, never from the model itself — otherwise it approves its own destruction.
- **Placeholder blindness.** Models emit `<path>` and `TODO`; without the placeholder check they go straight into the executor. The check knows six forms (see the table) — extend it for your domain.
- **Dedup across the wrong scope.** The script compares calls inside one file only, and only repeats with equal arguments. Deduping within one batch/turn catches the tight loop; a legitimate retry after a genuine failure is different — scope the window so you flag the "to be sure" repeat, not a deliberate re-run.
- **Delegating every parameter because the builder made it the default.** "Let the model decide" is one click in most tool builders and one omitted field in most SDKs, so tools drift toward maximum delegation without anyone choosing it. Audit an existing tool's parameters and pin the ones that never legitimately vary — usually the target, the tenant, the recipient list.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes (batch with no violation → 0; unknown/placeholder/unapproved-destructive/redundant/missing-arg → 1; missing schema → 2).
- [ ] The tool schema lists every allowed tool and its required args, and is kept current.
- [ ] Each parameter was a deliberate pin-or-delegate decision, not the builder's default; the ones that never legitimately vary are pinned.
- [ ] Destructive tools/patterns are declared, and `approved` is set outside the model. Tools where one missed pattern would be costly are marked `destructive` or sandboxed.
- [ ] The check runs pre-dispatch (a hook or wrapper that writes the proposed calls to a file and refuses on exit 1 or 2), not as advice the model may skip.
- [ ] Rejections return a message the model can read and act on (resolve the placeholder, request approval), not a bare denial.

## Related skills in this bundle

- `mechanize-agents` — "LLM-authored payloads are untrusted input" and "dry-run by default"; this skill applies both at the tool-call boundary.
- `governance-hooks` — a `PreToolUse` hook is the natural place to run this check (the hook must write the call as a JSON line first: the script reads files, not the hook's own input); governance guards *which files/zones*, this guards *which calls*.
- `agent-isolation` — a tool call is where an exfil or destructive capability is actually exercised; validating the call complements isolating the session.
- `registry-ssot` — the tool schema is another source of truth; derive it once, don't scatter allowed-tool lists across prompts.
