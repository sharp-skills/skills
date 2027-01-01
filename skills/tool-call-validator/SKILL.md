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

1. **Unknown tool.** The tool isn't in the declared schema — a typo or a hallucinated tool name. You never dispatch to a tool you didn't allow; an unrecognized tool is a hard stop, not a best-effort guess.
2. **Incomplete or placeholder arguments.** A required argument is missing or empty, or an argument still carries one of the listed placeholder forms — a whole value in angle brackets (`<path>`), `TODO`, `FIXME`, `assumed`, `xxx`, `your-key-here`, an empty string — also inside a list or an object (its keys too), so an empty text anywhere in the arguments is reported, even one that was meant. "Empty" for a required argument means null, `""`, `[]`, `{}` or a list or object holding only those; a null elsewhere is not reported. It is a list of known forms: other placeholders pass, and real text that uses one of these words is reported too. Executing on a guessed value is exactly how the wrong file is overwritten or the wrong record deleted. Reject and make the model resolve it first.
3. **Unapproved destructive call.** The tool is marked destructive, or the arguments match a destructive pattern you listed (the sample lists the command `rm`, `drop table`, `truncate`, `mkfs`). Patterns are tried on every value in the arguments, however deep (keys, numbers, `true`/`false`; not null), and on the values joined into one line, so `["rm", "-rf", "data"]` is seen like `rm -rf data`. A pattern list catches the forms it lists and nothing else — not `find -delete`, not a script file, not an encoded command. Where one miss is costly, mark the tool `destructive` so every call needs approval, or run it in a sandbox. Destructive calls require explicit approval — a flag a human or a policy sets — not the model's confidence. This is the same "dry-run by default, execution by explicit consent" discipline `mechanize-agents` applies to side-effectful handlers.
4. **Redundant repeat.** The same tool with exactly the same arguments (key order aside) came earlier in the batch. The "it didn't seem to work, run it again" loop is caught by comparing each call against the ones before it in the file; a repeat that differs in spacing, letter case or an extra flag counts as a different call, and calls from earlier batches are not seen. Redundant reads waste budget; redundant writes and requests cause real double-effects.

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
| `scripts/tool_call_check.py` | **RUN** | Checks a JSONL batch of proposed calls against a tool schema: unknown tool, missing/empty/placeholder args, unapproved call that is marked destructive or matches a listed pattern, exact repeat. Exit 0 = no violation found, 1 = violations, 2 = bad input; dispatch only on 0. |
| `scripts/extract_tools.py` | **RUN** | Build the allowlist schema from a real MCP `tools/list` (names + required args), so the source of truth is the server, not your memory. Flags for human destructive-review in two buckets — general executors (`bash` → add `destructive_patterns`, or mark `destructive` if a miss is costly) vs side-effecting names (→ mark `destructive`) — but never guesses destructiveness. Two tools with one name are refused (exit 2), not merged. The name lists are hints: a tool that is not flagged may still be destructive. |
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
- **Placeholder blindness.** Models emit `<path>` and `TODO`; without the placeholder check they go straight into the executor. The check knows a short list of forms — extend it for your domain.
- **Dedup across the wrong scope.** The script compares calls inside one file only, and only exact repeats. Deduping within one batch/turn catches the tight loop; a legitimate retry after a genuine failure is different — scope the window so you flag the "to be sure" repeat, not a deliberate re-run.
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
