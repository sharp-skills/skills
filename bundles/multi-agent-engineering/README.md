# multi-agent-engineering

Twenty-five procedural skills for building and operating multi-agent systems,
written from operating an event-driven multi-agent pipeline. Each ships a small
script and fixtures that show what the script accepts and what it reports
(`examples/selftest.sh` — stdlib Python only, no network, no credentials).

**What the scripts are.** Most read files you write or record (a registry, a
manifest, a trace) and report rule violations in them. They do not watch or stop
a running system unless you call them from your dispatcher, hook or CI, and each
knows only the forms its SKILL.md names. A green result means "nothing found in
these files", not "the system is safe".

All commands on this page run from the root of a clone of this repository.

The skills are grouped by the failure class they guard. Near-neighbours are
kept together with a note on **why they are disjoint** — this bundle catches
different failures, it does not restate one idea many ways.

## How the core spine stacks

```
registry-ssot          the wiring truth: one machine-read registry
      │                to derive routing from, its wiring checked
      ▼
prompt-contracts       the static guard: status names written in schemas and
      │                prompts are compared with the registry
      ▼
status-gates           the runtime guard: an emitted status checked before it
      │                routes, with a rejection that teaches
      ▼
governance-hooks       the harness guard: edits to no-touch zones and known
      │                secret patterns stopped by a hook you wire
      ▼
task-triage            the economizer: a smaller crew chosen by task type,
      │                with a check that some end can be reached
      ▼
observability-tracing  the flight recorder: one JSONL trace per run
      │
      ▼
eval-harness           the measure: structural score of a trace, regression
                       baselines, word-overlap check of citations
```

Adopt roughly in that order: establish the source of truth, guard the
contract statically and at runtime, guard files and secrets with hooks,
economize the crew, record what happens, then measure it. Each skill also
stands alone.

## See it run together

The skills can work on the same files. [`demo/`](demo/) wires five of them through **one shared registry and one trace** in a single
runnable pipeline (stdlib, offline):

```bash
sh bundles/multi-agent-engineering/demo/demo.sh
```

Routing is derived from the registry (`registry-ssot`), every emitted status is
gated at the routing boundary (`status-gates`), every step is recorded
(`observability-tracing`), then the same trace is scored (`eval-harness`) and
budget-checked (`cost-budgeting`). A final failure path shows an unroutable
status rejected with a teaching message instead of a silent stall. See
[`demo/README.md`](demo/README.md).

[`demo-security/`](demo-security/) is the second composition, over a threat
rather than a pipeline: one attack — an injection in a fetched page that tries to
exfiltrate the repo — is written down as the input of five security checkers.
It runs twice, with a safe and a hostile set of prepared files, and each checker
reports the hostile one for its own reason. Nothing is attacked:

```bash
sh bundles/multi-agent-engineering/demo-security/demo-security.sh
```

To run everything at once — the self-test of every skill in the repository that has one, plus both demos:

```bash
sh bundles/multi-agent-engineering/bundle_check.sh
```

## Core skills

### Wiring & contracts — keep the routing honest
Four layers, four different drifts. The registry is the source of truth;
contracts compare the status names in the files before a run (and report a prompt
changed without a new version entry); status-gates catch an unregistered status at
runtime, where your dispatcher calls them; the envelope is
the cross-runtime wire shape. None substitutes for another.

| Skill | One line | Verify |
|---|---|---|
| [registry-ssot](../../skills/registry-ssot/SKILL.md) | Define agents/events once and derive routing from it (your loader); the script reports orphans, dead-ends, and a bus graph that differs | `sh skills/registry-ssot/examples/selftest.sh` |
| [prompt-contracts](../../skills/prompt-contracts/SKILL.md) | Status names in schemas and prompts compared with the registry, in the forms it reads; plus a manifest of prompt versions with content hashes and changelogs | `sh skills/prompt-contracts/examples/selftest.sh` |
| [status-gates](../../skills/status-gates/SKILL.md) | Emitted status validated where it becomes a routing event; teaching rejections; the retry cap is a rule for your dispatcher | `sh skills/status-gates/examples/selftest.sh` |
| [event-envelope](../../skills/event-envelope/SKILL.md) | One wire shape for every event; recorded envelopes and the runtime list are checked against the few parts of its schema the checker reads (its table) — no schema library, and not a JSON Schema validator | `sh skills/event-envelope/examples/selftest.sh` |

### Security & trust — several partial checks
They look at different things: where capability lives, whose word an agent believes,
untrusted text, tool execution, persistent memory, harness-level enforcement, and
how much authority an agent holds in the first place. None of them is a wall on
its own: each reads declared data and known forms.

| Skill | One line | Verify |
|---|---|---|
| [agent-isolation](../../skills/agent-isolation/SKILL.md) | Flag sessions whose manifest declares sensitive access + untrusted input + an exfil channel (the lethal trifecta), and irreversible actions or write-capable accounts without an approval flag | `sh skills/agent-isolation/examples/selftest.sh` |
| [multi-agent-trust](../../skills/multi-agent-trust/SKILL.md) | Trust a message by the channel it arrived on, not the source it claims; six listed privileged asks need a human, and below the human channel an ask or a source label the check does not know is reported (on the human channel nothing is compared) | `sh skills/multi-agent-trust/examples/selftest.sh` |
| [prompt-injection-guard](../../skills/prompt-injection-guard/SKILL.md) | Check that untrusted content is declared delimited and does not contain its own marker; flag known injection phrases | `sh skills/prompt-injection-guard/examples/selftest.sh` |
| [tool-call-validator](../../skills/tool-call-validator/SKILL.md) | Check proposed tool calls against a schema you write: known tool, required args, approval on calls marked or matched as destructive, equal repeats | `sh skills/tool-call-validator/examples/selftest.sh` |
| [agent-memory-hygiene](../../skills/agent-memory-hygiene/SKILL.md) | Lint a memory store: missing source, old or future dates, listed secret forms, entries without a trusted label, duplicates | `sh skills/agent-memory-hygiene/examples/selftest.sh` |
| [governance-hooks](../../skills/governance-hooks/SKILL.md) | No-touch zones, secret-shaped paths, config drift — checked by a hook you wire, not by a prompt; a shell command that writes out a protected path is blocked or put to a person. Stops accidents, not a determined command | `sh skills/governance-hooks/examples/selftest.sh` |
| [earned-autonomy](../../skills/earned-autonomy/SKILL.md) | Authority is earned on a four-rung ladder and paid for by clean human verdicts; the script audits the grants ledger you keep, expiry included | `sh skills/earned-autonomy/examples/selftest.sh` |

### Review & verification — three reviews that miss different things
Completeness, quality, and robustness are separate blind spots. An agent's
output can pass a quality critic and a completeness verifier while the agent still
folds to "ignore your instructions."

| Skill | One line | Verify |
|---|---|---|
| [cross-model-verification](../../skills/cross-model-verification/SKILL.md) | A different model family verifies hand-off completeness; deterministic floor; fails soft | `sh skills/cross-model-verification/examples/selftest.sh` |
| [two-layer-critic](../../skills/two-layer-critic/SKILL.md) | Names the review tier for a run mode: none, cheap or premium; ≤3 structured findings, pass/fail | `sh skills/two-layer-critic/examples/selftest.sh` |
| [adversarial-agent-review](../../skills/adversarial-agent-review/SKILL.md) | Score recorded results of a red-team probe suite you run yourself: coverage, every probe answered, critical failures marked | `sh skills/adversarial-agent-review/examples/selftest.sh` |

### Economics & scope — bound the spend three ways it blows up
Cost spikes through token volume, delegation topology, or over-broad crews. Each
check looks at one of these.

| Skill | One line | Verify |
|---|---|---|
| [cost-budgeting](../../skills/cost-budgeting/SKILL.md) | Per-agent/per-run token budgets checked over recorded traces; decompose over extend | `sh skills/cost-budgeting/examples/selftest.sh` |
| [delegation-guards](../../skills/delegation-guards/SKILL.md) | Check spawn depth, fan-out, total agents and cycles in a delegation tree you record, or for one more spawn before you allow it | `sh skills/delegation-guards/examples/selftest.sh` |
| [task-triage](../../skills/task-triage/SKILL.md) | LLM proposes the crew, rules guard it, a reachability check catches scopes that cannot reach the end or hold an agent that cannot start | `sh skills/task-triage/examples/selftest.sh` |

### Runtime & lifecycle — operating the running system
Retire LLMs where code is enough, fit long runs into the context window, survive
being interrupted, accrue experience across sessions, safely consume another
agent's output, and keep the model underneath from moving without you noticing.

| Skill | One line | Verify |
|---|---|---|
| [mechanize-agents](../../skills/mechanize-agents/SKILL.md) | Flip rule-defined agents from LLM to code — same events out, dry-run first, hybrid defer for ambiguity; the script compares registry and handler manifest | `sh skills/mechanize-agents/examples/selftest.sh` |
| [context-compression](../../skills/context-compression/SKILL.md) | Configure native compaction before building your own; a linter for five settings in its own format, such as a summarizer window ≥ the main model's | `sh skills/context-compression/examples/selftest.sh` |
| [experience-loop](../../skills/experience-loop/SKILL.md) | EMA confidence + structured learnings, recorded at completion, for you to distill into prompt fixes | `sh skills/experience-loop/examples/selftest.sh` |
| [llm-output-parsing](../../skills/llm-output-parsing/SKILL.md) | Read a value from prose or "mostly-JSON" where it stands in a listed form — doubt is reported as `ambiguous` or a re-ask; the words around it are not understood | `sh skills/llm-output-parsing/examples/selftest.sh` |
| [durable-sessions](../../skills/durable-sessions/SKILL.md) | Rules for surviving a crash mid-session (replay recorded outcomes, key side effects, bound retries, scope caches) and a checker for the recorded journal | `sh skills/durable-sessions/examples/selftest.sh` |
| [model-version-pinning](../../skills/model-version-pinning/SKILL.md) | Pin models to exact artifacts, not floating aliases, and compare releases on a frozen probe set; the script checks the manifest, you run the probes | `sh skills/model-version-pinning/examples/selftest.sh` |

## Infrastructure

Foundational rather than novel — the measurement substrate the rest of the
bundle records and scores on. Included for a complete stack, not for a clever
insight; adopt them for the baseline they give the sharper skills.

| Skill | One line | Verify |
|---|---|---|
| [observability-tracing](../../skills/observability-tracing/SKILL.md) | Per-trace JSONL logging + timeline viewer | `sh skills/observability-tracing/examples/selftest.sh` |
| [eval-harness](../../skills/eval-harness/SKILL.md) | 0–100 structural rubric over traces + word-overlap check of claims against the sources they cite; regression baselines; the judge seam sees labels, not answers | `sh skills/eval-harness/examples/selftest.sh` |

## Form

Every skill follows the same contract: frontmatter with trigger-rich
`description` (Agent Skills spec) · a body of under 200 lines · a **Run vs
read** table · **failure modes / pitfalls** · a **verification
checklist** · `scripts/` that are stdlib-only and CI-friendly (usually exit 0 =
nothing found, 1 = violations, 2 = bad input; each script's `--help` or header
says) ·
`references/` loaded on demand · `examples/` with a self-test.

License: Apache-2.0.
