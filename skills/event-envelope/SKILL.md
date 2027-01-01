---
name: event-envelope
description: Define one wire contract for every event that crosses the bus — required correlation fields, a runtime tag, a mode tag — so a single control plane can re-enter a run identically no matter which runtime (local model, remote worker, browser, or plain code) emitted the event. Ships a sample JSON Schema and a Python checker for recorded events; it changes no event itself. Use this when agents run on more than one runtime and you need cross-runtime tracing and routing to stay consistent, when adding a new runtime keeps breaking event handling somewhere downstream, or when you want a small check of the envelope's few bus fields that runs without a schema library (it is not a JSON Schema validator; the table in the skill lists what it reads).
license: Apache-2.0
metadata:
  version: "1.1.0"
---

# Event Envelope

The moment a multi-agent system spans more than one runtime — an agent in Claude Code, another on an OpenAI Codex worker, a step driven by an orchestrator like Hermes or LangGraph, a deterministic code handler, a browser driver — every one of them has to put its output on the same bus, and the control plane has to pick each event up and route it *without knowing or caring where it came from*. That only works if every event shares one shape. The envelope is that shape: a thin outer object with the fields the bus and the tracer need, wrapping an opaque agent-specific `payload` the bus never inspects.

In the source system this is the wire contract every runtime honors so the dispatcher re-enters identically wherever an agent ran. The shipped checker needs only Python 3.9+ and its standard library — no schema library — because a dependency one runtime has and another lacks would mean the same envelope is "valid" in one place and rejected in another. The price is that it reads a few parts of the schema, not the schema (see "What this check reads"). A runtime without Python (a browser, Node) cannot run it: check its events after they reach the bus, or port the rules.

## The envelope, minimally

Required on every event (the bus and tracer cannot function without them):

- **`trace_id`** — the correlation id carried across every local and remote step of one run. This is what makes cross-runtime tracing possible at all (see `observability-tracing`).
- **`agent`** — who emitted it (matches the registry short id).
- **`event`** — the event type / output status; this is what routing subscribes on (see `status-gates`).
- **`runtime`** — where it ran, from a closed enum.
- **`ts`** — ISO-8601 UTC emission time, such as `2026-07-06T10:15:00Z`. The checker applies this to a top-level field whose schema says `"format": "date-time"`, as the sample schema does for `ts`: `"yesterday at noon"` and a local offset such as `+03:00` are violations. Remove the `format` from your schema and only non-empty text is wanted.

Optional, checked when present: **`pipeline_mode`** (closed enum, set once at phase 0), **`confidence_score`** (0–100 or null — decision agents score, infra agents don't) and **`payload`** (opaque body: the checker wants an object, because the schema's `type` says so, and does not look inside; validate the content separately against the per-event schema, never on the bus).

`additionalProperties` stays **true**: the envelope is a floor, not a cage. Runtimes may add fields; they must never drop a required one or invent a runtime.

## The one bug this prevents: enum drift

The envelope's `runtime` enum and the dispatcher's routable runtime set are **the same fact written twice**. The failure mode is silent and delayed: you add a sixth runtime to the dispatcher, it routes fine, but the envelope schema still lists five — so events from the new runtime route correctly yet fail envelope validation (or the reverse). It only bites the runtime you added *last*, which is exactly the one you're not testing hard yet.

The fix is not vigilance, it's a check: treat one of the two as canonical (export the dispatcher's set to `runtimes.source`) and assert the schema enum equals it in CI. Now the pair can't drift without a red build. The same discipline is why `prompt-contracts` exists for prompt/schema enums — this is its runtime-vocabulary twin.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/envelope_check.py` | **RUN** | Two checks, each only if you pass its option: `--runtimes-source` compares the schema's runtime enum with a file listing the dispatcher's set (drift); `--events` checks a JSONL stream against the parts of the schema in the table below. |
| `references/envelope-design.md` | **READ** | Field-by-field rationale, why stdlib validation, how to run a full JSON Schema validator beside it, versioning the envelope, what belongs in the envelope vs the payload. |
| `examples/selftest.sh` | **RUN** | Shows the drift check and the wire check on shipped good/drifted/bad fixtures. |

```bash
python3 .../envelope_check.py --schema envelope.schema.json \
    --runtimes-source runtimes.source --events run.jsonl
```

The runtimes file is a copy that you export. If it is older than the dispatcher, the check passes on old data.

## What this check reads

This table is the whole promise (`--help` prints the same). The checker is not a JSON Schema validator: a keyword of your schema that is not in the table is not applied, and the output names each one it met on a line that begins `Not checked:`.

| | Part of the schema | What is checked | Example |
|---|---|---|---|
| E1 | `required` | each field named there is present and holds non-empty text, whatever `type` it has | `{"agent": ""}` is a violation |
| E2 | `properties.runtime.enum` | a `runtime` that is present is one of the list; with `--runtimes-source` the list equals the file | `"runtime": "gpu-farm"` |
| E3 | `properties.pipeline_mode.enum` | a `pipeline_mode` that is present is one of the list | `"pipeline_mode": "TURBO"` |
| E4 | `properties.confidence_score.minimum` / `.maximum` | a score that is present is `null`, or a number (not `true`) within the bounds; 0 and 100 where the schema gives none | `"confidence_score": 150` |
| E5 | `properties.<field>.type` | `string`, `number`, `integer`, `boolean`, `object`, `array`, `null`, or a list of them; `1.0` is an integer, `true` is not a number | `"payload": "text"` |
| E6 | `properties.<field>.enum` | the value equals one of the list as JSON Schema compares: `1` equals `1.0`, `true` does not equal `1`, lists and objects part by part | `"attempt": 1.0` passes `[1]` |
| E7 | `properties.<field>.format` | only `"date-time"`, and stricter than JSON Schema: text of the form `2026-07-06T10:15:00Z`, with an optional fraction, ending in `Z` or `+00:00` | `"ts": "2026-07-06T10:15:00+03:00"` |
| E8 | a line of the stream | one JSON object; a key twice, `NaN` or infinity is a violation, like a line that is not JSON | `[1]` |
| E9 | the runtimes file | one name per line; blank lines and lines that begin with `#` are left out; spaces and tabs around a name are not part of it | `main` |

E5, E6 and E7 apply to a field that is present, whatever it holds: `null` or a number is a value, not "absent". A part of the table that has the wrong kind in the schema (`"format": ["date-time"]`, an `enum` that is no list, a `type` name JSON Schema does not have) is bad input, exit 2, and so is a stream with no envelope in it.

**Not checked:** other keywords of the schema (`minLength`, `pattern`, `additionalProperties`, `minimum` on another field, `$ref`, `oneOf`, nested `properties`, other formats) and fields of an envelope that the schema does not list, so a misspelt optional field (`pipeline_mod`) shows on the `Not checked:` line. What is inside `payload` is not looked at. Numbers with a fraction or an exponent are read as ordinary floating-point numbers (about 15 to 17 digits): `2.0000000000000001` is taken as `2.0`. To apply your whole schema, run a JSON Schema validator yourself, for example python-jsonschema: `references/envelope-design.md` shows how.

## Common pitfalls

- **Two copies of the runtime enum with no check binding them.** The whole point; without the `--runtimes-source` assertion in CI, drift is a matter of time.
- **Putting agent-specific fields in the envelope.** If the bus doesn't route or trace on it, it belongs in `payload`. A bloated envelope couples every runtime to every agent's body.
- **Depending on a schema library for the bus rules.** The few rules the bus lives on must run identically under every runtime; a library one runtime lacks reintroduces the "valid here, invalid there" split the envelope exists to kill. Stdlib checks for those, or a validator vendored into every runtime. A full validator run in CI over recorded events is a good second check, not a replacement.
- **`additionalProperties: false`.** Turns every additive change into a breaking one for the slowest-to-update runtime. Keep the envelope a floor.
- **Skipping `trace_id` on "internal" events.** An event without the correlation id is invisible to the tracer the moment it crosses a runtime — precisely when you most need it.
- **Booleans as scores.** `confidence_score: true` is `1` in a naive numeric check; the validator rejects bool explicitly.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes (aligned enum + good stream → 0, drift → 1, malformed stream → 1, no-args or empty stream → 2).
- [ ] The runtime enum in the schema is asserted equal to the dispatcher's set in CI, not by eye.
- [ ] Every required field is present on every emitted event across all runtimes (spot-check a real trace).
- [ ] Validation of the bus fields is stdlib-only or vendored identically into each runtime.
- [ ] The keywords named on the `Not checked:` line are either not needed or applied by a JSON Schema validator you run.
- [ ] Your schema keeps `"format": "date-time"` on `ts`; without it the checker accepts any text there.
- [ ] The content of `payload` is validated against its per-event schema separately; the envelope check only wants an object.

## Related skills in this bundle

- `registry-ssot` — the registry is the source of truth for agents and events; the envelope is the source of truth for their *shape on the wire*.
- `status-gates` — routing subscribes on `event`; the gate checks that value where it becomes a routing decision. The envelope check finds events where the field is missing.
- `observability-tracing` — `trace_id` is what stitches one run's events into a timeline across runtimes.
- `prompt-contracts` — same anti-drift discipline, applied to prompt/schema enums instead of the runtime vocabulary.
- `mechanize-agents` — a `code` runtime handler emits the identical envelope an LLM agent did; that's what makes a flip invisible.
