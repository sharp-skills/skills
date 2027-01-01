# Triage design notes

## Where triage sits

```
goal ──> [ triage ] ──scope──> dispatcher (offers only scoped agents)
              │
              └─ scope=None  ->  legacy full-graph (triage disabled in one line)
```

Triage is a *filter over the dispatcher*, never an edit to the registry or
the routing graph. That makes it removable, testable in isolation, and
incapable of corrupting the wiring it reads.

## Why hybrid (the two failure modes it balances)

- **LLM-only routing** under-scopes: a cheap classifier reads "add a billing
  endpoint" and proposes the minimal engineering crew — without legal. That
  is not a quality miss, it's a compliance incident. Deterministic force
  rules exist because this exact class of miss is unacceptable at any rate.
- **Rules-only routing** plateaus: keyword lists misclassify novel phrasings
  and everything lands in the full-crew default, which is safe but erases
  the savings. The classifier's job is to beat keywords on recall, not to
  hold authority.

A force rule that is not applied is the same incident by another road, so the
whole config is checked before any goal is routed: every rule is a JSON list
`[name, pattern]` (never an object), the pattern compiles, and every group or
template a rule, a template or a short route names is defined. Anything else is
exit 2, and so is a config key that is not known. Force rules are applied last
and to every route, a short route included: "write a blog post about payments"
takes the content route and still gets the legal group, listed under `forced`.

Hence the asymmetry: the LLM can only *pick a template and add groups*, force
rules can only *add*, and the spine can't be touched by either.

Keyword rules narrow the crew, so they are held to whole words: `post` does
not match `postgres` or `posts` (write `posts?`; for a stem, `оплат\w*`).
Matching ignores case (the goal is put in lower case first), so a keyword
pattern may not begin with a flag such as `(?i)`: such a config ends with
exit 2. A goal that matches the rules of several templates is
not settled by the order of the rules: it takes the default template, as a
goal that matches none does, and the `note` names the templates. Force rules
and a short route's `extras` only add, so they match anywhere in the goal,
also inside a word (`pii` fires on "shipping"; write `\bpii\b` to stop
that). A force rule knows the words you wrote and no others: a payments goal
phrased with words outside the list forces nothing, silently.

## The stall class

The measured savings (33 → 16 steps on a routine task in the source system)
came with one hard lesson: every stall observed during validation was a
missing spine agent — someone whose published event was the only trigger for
a downstream scoped agent. A stalled pipeline reports no error; it simply
stops being scheduled.

The reachability check turns that into CI: within the scope, walk entry
events through publishes/subscribes until fixpoint; require a terminal event
in the reachable set, and require that every agent in the scope that
subscribes to something started. Run
it for **every template** whenever the registry or the triage config changes
— both evolve, and their drift meets in the middle.

What it cannot decide: the registry lists an agent's subscriptions but not
whether it needs one of them or all of them. The walk counts one as enough.
So a closer that waits for both `REVIEW_PASSED` and `LEGAL_CLEARED`, with
legal out of scope, is not failed; it is listed under `not_decided` with the
event nobody in the scope publishes. An agent with no subscriptions is listed
there too. One reachable terminal event is enough for the check, whichever
of several you expected.

## Short routes

Some task classes shouldn't pay for the default spine at all. Pure content
in the source system branches off early: goal → analysis → copy → shipped,
skipping architecture, finance gates, engineering, and QA entirely. A short
route therefore carries its *own* core (with its own terminal), rather than
subtracting from the default spine — subtraction is how spines get severed.
A short route replaces the spine, not the force rules: those still add their
groups to it, and so do a classifier's `extra_groups`. An added agent must
still hear an event on the short route: in the example, `legal` subscribes to
`ANALYSIS_COMPLETE` as well as `PLAN_READY`, because the content route has no
planner. Without that, `--check-registry` ends with exit 2: "can never
start".

## External classifier wiring

`--llm-cmd` takes any CLI; the prompt is appended as the last argument. Its
answer counts only if the command ends with exit 0 in time and its output
holds exactly one top-level JSON object, `{"template": ..., "extra_groups":
[...]}`, naming a template and groups the config defines. Prose, a code fence
or a label such as `[INFO]` around the object is fine; an object inside a
list, two objects, a cut-off object, an unknown key or an undefined name is
no answer. Requirements on the CLI: cheap, fast, and allowed to fail — triage
then falls back to keyword routing, and says why in a `note` in its output
and on stderr, so a misspelt group is reported instead of dropped. Valid
`extra_groups` are added on every route, short routes included. Do not point this at your most capable
model: the classifier holds no authority, so paying premium rates for it
buys nothing (the source system uses its cheapest available tier).

## Rollout

1. Ship with triage **logging only**: compute the scope, log it, run
   unscoped. Diff what *would* have been skipped against what actually
   contributed (traces make this a query — see `observability-tracing`).
2. Enable scoping for the task classes where the log shows clean separation
   (content is usually first).
3. Keep the full-crew default forever. New task classes earn templates by
   appearing in logs, not by speculation.
