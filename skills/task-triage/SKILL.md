---
name: task-triage
description: Route each task to a smaller crew of agents chosen by task type, instead of firing the whole multi-agent graph on every request — an LLM proposes the crew, deterministic rules add the groups whose words you list, and a reachability check catches scopes that cannot reach the end or hold an agent that can never start. Use this when every small task runs all N agents and burns tokens/time, when a "write a blog post" request wakes the engineering pipeline, when compliance agents get skipped on tasks that legally need them, or when a scoped run stalls before reaching a terminal event.
license: Apache-2.0
metadata:
  version: "1.1.0"
---

# Task Triage / Crew Scoping

A multi-agent system tuned for its hardest task overcharges every easier one: a request for a small utility function does not need market research, financial gating, UX design, and growth analytics. Triage decides **which agents a task actually needs** and hands the dispatcher a *scope* — the set of agents it may offer. Measured effect in the source system: a routine task dropped from 33 pipeline steps to 16 with an identical deliverable.

The danger is equally real in the other direction: an over-eager triage that drops a compliance agent from a payments task, or breaks the event chain so the scoped pipeline stalls mid-run. So the design is **hybrid, with the LLM proposing and rules disposing**.

## Use this when

- Small tasks pay the full-crew cost in tokens, latency, and review noise.
- Task classes are recognizably different (content vs feature vs infra) but all take the same route.
- You tried LLM-only routing and it under-scoped something that mattered (the classic: legal skipped on a billing task).
- A scoped run once stalled silently — an agent's trigger event was published by someone outside the scope.

## The hybrid rule

> **A cheap LLM classifies; deterministic rules override; the spine is non-negotiable; unknown means everyone.**

1. **Mandatory spine.** Each route keeps the core chain you configure; its links must publish each other's triggers all the way to a terminal event. Cutting a spine agent doesn't degrade the pipeline — it stalls it. The script takes `core` as written: only `--check-registry` tells you that a spine is broken.
2. **Templates over free choice.** The classifier picks from named crew templates (task class → optional groups), not from 2^N agent subsets. Bounded choices = bounded failure modes.
3. **Force rules trump the LLM.** Keyword guards add groups last, on every route (short routes included), regardless of the classification: the payments/PII words you list force the legal group in even if the model said "simple feature". The list is yours and it is all there is: the example config knows `billing` and `stripe`, and does not know "credit card", "passport" or "HIPAA". A goal that uses a word you did not list gets no forced group, and nothing says so. Keep the list long, in every language goals arrive in, and treat it as a floor, not as compliance.
4. **Fail soft to rules.** If the classifier call fails, exits non-zero or returns anything but one JSON object naming a defined template, keyword routing takes over and the output carries a `note` saying why. Triage must never become a pipeline dependency.
5. **Unknown or unclear → default template.** A keyword rule counts only where it matches whole words (`post` does not match `postgres`; write `posts?` or `оплат\w*` for other forms). A goal whose words match exactly one template takes it. A goal that matches several templates, or none, takes the default template, and the output's `note` says which. Make the default template everyone: scoping is an optimization; safety is the default.
6. **Scope, not surgery.** The output is a *filter the dispatcher applies* (`scope=None` = legacy full-graph behavior). The registry and routing graph are untouched — triage is removable in one line.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/triage.py` | **RUN** | Classify a goal → scope JSON; `--check-registry` fails a scope that cannot reach a terminal event or holds an agent that can never start, and lists what it could not decide. |
| `references/design.md` | **READ** | Template/force-rule design, short routes, the stall class, external-classifier wiring, rollout. |
| `examples/selftest.sh` | **RUN** | Runs routing, force rules, the default for unclear goals, and stall detection on shipped fixtures. |

```bash
# classify a goal (rules-only; add an external classifier later)
python3 .../triage.py "write a blog post about our Q3 launch" --config triage-config.json

# with the anti-stall check against the routing registry
python3 .../triage.py "add a billing endpoint" --config triage-config.json --check-registry registry.json
```

Output is JSON: the scope (agent ids), the chosen template, which groups were forced in by rules, the classification source (`llm` or `rules`) and a `note` when a classifier's answer was not used or the goal matched several templates or none. The script prints a list of agents; your dispatcher has to apply it.

**What `--check-registry` decides.** It walks the events inside the scope, counting one subscribed event as enough to start an agent. Exit 2: no terminal event can be reached, or an agent in the scope (a forced `legal`, say) subscribes only to events nobody in the scope publishes, so it would never run. It cannot know whether an agent needs *all* of its events: an agent that starts on one event while another is never published in the scope is listed under `not_decided`. An agent that subscribes to nothing is listed there too: the registry does not say what starts it. Read that list; an empty one means every agent subscribes to something and every subscribed event is an entry event or published in the scope. Even then, agents that each wait for all of their events and for each other in a circle are not found. Reaching one terminal event is enough for it, and it does not run the pipeline.

## Common pitfalls

- **Letting the LLM own the decision.** The classifier is a suggestion engine; rules own compliance and the spine. Reversing that ratio re-creates the under-scoping incident.
- **Scoping without a reachability check.** A scope that severs the event chain fails as a silent stall, the worst failure class. Run `--check-registry` in CI for every template, and read `not_decided`.
- **Defaulting to the smallest crew.** Unknown tasks get the full crew; the burden of proof is on scoping down, never up.
- **Encoding routes in code.** Templates, groups, force rules, and keywords are config — tuning triage must be an edit + review, not a deploy.
- **Monolingual keyword rules.** If goals arrive in more than one language, force rules must cover all of them — a Russian-language payments task must still force legal in.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes (content route, forced legal, full-crew default, stall detection).
- [ ] Every template passes `--check-registry`, and each line under `not_decided` has been looked at.
- [ ] A goal containing one of your listed payments/PII words forces the compliance group regardless of classifier output; goals from real logs that should have forced it do.
- [ ] Killing the classifier (no external command) still routes via keywords.
- [ ] Disabling triage (`scope=None`) restores full-graph behavior with no other change.

## Related skills in this bundle

- `registry-ssot` — the registry is what makes the reachability check possible; triage reads it, never edits it.
- `status-gates` — scoped runs still pass every status through the gate; triage narrows *who runs*, not *what they may say*.
- `observability-tracing` — compare traces before/after scoping; the 33→16 measurement is exactly a trace diff.
- `eval-harness` — baseline the scoped pipeline to prove the deliverable didn't degrade with the crew.
