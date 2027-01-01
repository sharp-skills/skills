---
name: prompt-contracts
description: >-
  Check that a multi-agent system's agent prompts, output JSON schemas, and routing registry agree on status names — a static check for a schema that lists, or a prompt that writes down, a status the router will reject — and keep each prompt under change control: pinned by content hash, changelogged, with a named rollback version. Use this when a run dies in a reject/retry loop on a "valid-looking" output, when schemas or prompts drift from the registry, when a prompt's reference example contradicts the schema, before flipping a contract from warn to enforce, or when a prompt edited in place makes a regression untraceable to a version.
license: Apache-2.0
metadata:
  version: "1.1.0"
---

# Prompt Contracts for Multi-Agent Pipelines

In an event-driven multi-agent system the agent's output `status` is not decoration — it usually **is the routing event**. The dispatcher reads it and decides who runs next. That means three artifacts must agree at all times: the **registry** (which events each agent may publish), the **schema** (which statuses the output validator accepts), and the **prompt** (which statuses the model is taught to emit, explicitly or by example). Any two of them drifting apart produces the worst failure class: outputs that look valid, validate locally, and are rejected by the router every single time.

This skill exists because of a production incident: the first live run of a multi-agent pipeline died on `status: "SUCCESS"`. The schema offered `SUCCESS` in its enum, the model dutifully picked it, and the dispatcher — which only accepts statuses listed as that agent's publishable events — rejected every retry. Nothing was "broken" in any single file; the contract between files was.

## Use this when

- A pipeline run loops on reject/retry although each output "looks fine".
- Prompts, schemas, or the routing registry are edited by different people (or different agents) without a cross-check.
- A prompt contains worked examples ("reference output") that were written before the current schema.
- You are about to flip a soft contract (log-and-warn) to hard enforcement and need to know the prompts won't fight the gate.
- You inherited a pipeline and want to know whether its three layers still agree.

Do not use this as a substitute for output validation at runtime. The contract check is static and looks at one field, `status`: it finds disagreement in the forms it reads (listed under "What the checker enforces"), not that the model will comply. Keep the runtime gate; this skill helps keep the gate and the prompts on the same side.

## The contract rule

> **One layer is the source of truth (the registry). Every other layer may only narrow it, never extend it.**

Concretely, for every non-observer agent:

1. Every value in the schema's `status` enum must be a registry-published event of that agent, an allowed skip form (e.g. `*_SKIPPED`), or the shared failure event (e.g. `PIPELINE_FAILED`).
2. Every status literal a prompt teaches — including inside worked examples — must satisfy the same rule.
3. Exemptions are explicit and named (observer/delivery agents whose status is an ack, not a bus event), never implicit.
4. Workaround supersets ("temporarily also allow X") are deleted, not accumulated. A relaxed shim that outlives its incident becomes the next incident.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/contract_check.py` | **RUN** | Static check of status names across registry, schemas, and prompts; CI-friendly exit codes. |
| `scripts/prompt_version_check.py` | **RUN** | Versioning: prompt on-disk hash matches its active version's pin, active resolves, every version has a changelog, `rollback_to` (if given) names a recorded version. |
| `references/failure-catalog.md` | **READ** | The real drift incidents this skill encodes — what leaked past naive checks and why. |
| `references/config.md` | **READ** | The JSON config shape: how to map your registry, schemas, prompts, and exemptions. |
| `references/versioning-design.md` | **READ** | The version manifest shape, promotion/rollback flow, A/B via versions, and how prompt versions ride with the code that reads them. |
| `examples/selftest.sh` | **RUN** | Runs the contract checker AND the versioning checker on shipped fixtures with planted incidents (exits 0 / 1 / 2). |

The commands below are run from this skill's folder: `.claude/skills/prompt-contracts` after the README installation (or your agent's skills directory), `skills/prompt-contracts` in a clone of the repository. From elsewhere, put that folder in front of `scripts/`, and give `--config` and `--manifest` the path to your own file.

Start with help (it lists exactly what is read):

```bash
python3 scripts/contract_check.py --help
```

Run against a config (the shipped example; use the path to your own):

```bash
python3 scripts/contract_check.py --config examples/config.clean.json
```

Fail CI on any violation:

```bash
python3 scripts/contract_check.py --config examples/config.clean.json && echo OK
```

Check prompt versioning (pins, changelog, rollback):

```bash
python3 scripts/prompt_version_check.py --manifest examples/versioning/prompts.good.json
```

## What the checker enforces

1. **Enum subset (schemas).** For each agent, collect every value of `enum`/`const` of the `status` property in its output schema — **through `$ref` (in the file, or to another file by relative path), `$defs`/`definitions`, `oneOf` / `anyOf` / `allOf`, `if`/`then`/`else`** (and the rarer places `--help` lists) — and require each value to be allowed by the registry. Recursion is not optional: in production, a forbidden `["SUCCESS"]` sat inside a `oneOf` branch and escaped a top-level-only check for weeks. A listed value that is not text (`null`, a number) is a violation: it cannot be a routing event. A reference the check cannot follow (a URL, an anchor, `$dynamicRef`) is printed as **NOT CHECKED** and the run ends with exit 2; it is not passed. A `status` schema with no enum or const lists nothing, and nothing is checked there; `true` or `false` in place of a schema lists nothing either (earlier versions ended with exit 2 on it). Statuses inside other properties and in array items are not read.
2. **Prompt exemplars: a text search.** Each agent's prompt files are searched for values written after the word `status`: after `:` or `=`, a quoted value (`"status": "success"`, any case) or a word that begins with two CAPITALS; after `->`, "to", "is", "of", "as", "be", "must be", or directly, a word that begins with two CAPITALS, bare or quoted ("set status to SUCCESS"). Lists are read on: `"X" | "Y"`, `"X|Y"`, `X / Y`, `X, Y or Z`, `["X", "Y"]`. Every value is compared whole with the allowed set, so a placeholder (`"status": "<one of your events>"`), a phrase in quotes or a word such as `SUCCESSful` is reported like any other status the registry does not list: reword it, or name it in `extra_allowed`. It is a search, not a reading of the prompt. **Not seen:** unquoted lower case (`status: success`), a capitalised word (`Success`), a value on the line after `status`, a value after any other word or sign ("and", "else", `;`, `{`), a status described in words. And a capital word after "status is" is taken for a status. `--help` has the full list. Prompts teach by example more strongly than by instruction; a stale example beats a correct rule.
3. **Explicit wiring.** The config maps agents to schemas and prompts explicitly. This is a deliberate design choice: a previous version derived the mapping by transforming IDs between layers, and one agent whose alias didn't match was silently skipped — a fail-open hole found only by audit. Explicit maps fail loudly (`unknown agent`, `missing file`) instead of silently checking nothing.
4. **Named exemptions only.** Observer/ack agents are listed in the config under `exempt`. `exempt` takes config ids and registry ids; an agent named either way is skipped whole, with whatever schema or prompts it is mapped to. A registry agent that is neither mapped under `agents` nor named in `exempt` is reported and the run ends with exit 2 (with `--agent`, only that one agent is looked at). A mapped agent that is not exempt and has neither schema nor prompts is reported the same way.

Exit 0 means: no forbidden status in the forms listed above. It does not mean the prompts cannot teach one.

## Repair procedure (when the checker fails)

1. **Registry wins.** Do not widen the registry to make a schema pass — that inverts the source of truth. First ask: *should* this agent publish that event? If yes, that's a routing design change (review it as one); if no, fix the schema.
2. Align the schema enum to exactly the allowed set, or drop the enum entirely and let the runtime gate be the sole enforcer — an enum that repeats the registry adds a second copy of the truth that can drift.
3. Grep the prompt for the removed statuses, **including worked examples and "reference output" blocks** — that is where stale statuses hide.
4. Delete any relax-shims added during the incident.
5. Re-run the checker, then run one live/recorded pipeline pass before declaring the contract restored — static agreement first, behavioral confirmation second.

## Versioning: the same rigor for the prompt you *change*

Contracts keep the prompt you *have* aligned with the registry. But the prompt is the most load-bearing configuration in the system and the least likely to be under real change control: it gets edited in the file, in place, on a Tuesday, and every run's behavior shifts with no version, no changelog, no way back — so when a run regresses, the first question, *did the prompt change?*, has no answer. `scripts/prompt_version_check.py` narrows that gap by treating each prompt as a **released artifact**, with four checks:

1. **Pinned by content hash.** The on-disk prompt's hash must equal the hash recorded for its active version. A mismatch means the file was edited without a version bump — the exact silent drift that makes regressions unattributable. **A version number is a claim; a content hash is a fact** — pin the bytes, and review any changed hash: the check compares the file with the hash in the manifest, so a hash replaced under the same version number passes.
2. **Active resolves.** The version marked live actually exists in the history — no dangling pointer to a prompt no record describes.
3. **Changelog per version.** Every version says *what changed and why*. "v3" tells you nothing; "v3: forbid inventing files after the hallucinated-path incident" tells the next person whether to trust it.
4. **Rollback target is recorded.** If given, `rollback_to` names a version in the history. The manifest keeps hashes, not old texts: to roll back, restore that version's text from git (its recorded hash tells you that you found the right one) and move `active`. Moving the pointer alone fails the pin check. A missing `rollback_to`, or one equal to `active`, is not reported.

Contracts and versioning are the two halves of **prompt governance**: contracts check the prompt is *sound* (it agrees with the registry today); versioning checks it is *governed* (you know which version is live, what changed, and how to revert). Wire both in CI on any change to a prompt.

## Common pitfalls

- **Checking only top-level enums.** Composed schemas (`oneOf`/`anyOf`/`allOf`) hide status variants; always collect recursively.
- **Trusting ID transformations between layers.** `MY_AGENT` → `my-agent` → `MA` conversions rot; one unmatched alias = one agent silently unchecked. Map explicitly.
- **Fixing the schema but not the prompt's examples.** The model imitates the example, the gate rejects it, and the loop returns.
- **Widening the registry under incident pressure.** The registry is the contract; widen it only as a reviewed routing change.
- **Exempting agents implicitly.** "The check skips what it can't map" is how fail-open holes are born. Exemptions must be a named list.
- **Keeping the relaxed shim.** Temporary supersets become permanent unless deletion is part of the incident's definition of done.
- **Editing the prompt file in place (versioning).** The default failure; the content-hash pin exists precisely to make it a red build instead of silent drift. Bump the version, don't overwrite.
- **A version number people bump by hand.** It drifts the moment someone forgets. Pin the *content* so a changed file is noticed; an empty or cosmetic changelog ("update") is the same failure one layer up.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes — contract (clean → 0, planted `oneOf` + prompt-example violations → 1, empty glob → 2) AND versioning (well-versioned → 0, edit-in-place/empty-changelog/dangling-rollback/missing-active → 1, missing manifest → 2).
- [ ] `python3 scripts/contract_check.py --help` works (from the skill's folder).
- [ ] Each live prompt is pinned by content hash to its active version, with a changelog and a recorded rollback version whose text is still in git.
- [ ] The config maps every non-observer agent to its schema and prompt files (an agent of the registry left out is exit 2).
- [ ] A deliberately planted forbidden status in a `oneOf` branch is caught (exit 1).
- [ ] A deliberately planted `"status": "BOGUS"` inside a prompt's worked example is caught (exit 1).
- [ ] Missing files or unparseable JSON exit 2, not 0.
- [ ] CI runs the checker on every change to prompts, schemas, or the registry.

## Related skills in this bundle

- `registry-ssot` — the layer below: makes the registry the machine-read source of truth this contract narrows from. Establish it first; without it there is nothing canonical to check against.
- `observability-tracing` — records the reject/retry loops this skill prevents; use a trace to confirm behavior after repair.
- `eval-harness` — the runtime complement: scores recorded outputs against the structural contract this skill keeps aligned.
