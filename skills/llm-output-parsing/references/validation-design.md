# Output validation design

Loaded on demand. Where the safe-repair line is, how the bounded retry works,
prompting for cleaner output, and the boundary with schema contracts.

## The safe-repair line

The single decision this skill turns on: a repair is allowed only if it **cannot
change the parsed value**. On the safe side, and roughly all you should do
deterministically:

- Strip a ```json / ``` fence, when there is exactly one.
- Ignore prose before/after a balanced JSON object, when that prose holds no
  second `{` and no `[` before the object. Brackets inside strings do not count.
- Remove a comma that follows a value and stands directly before `}` or `]`,
  outside strings.
- Trim surrounding whitespace.

The forms that are read are rows J1–J4 of the table "What this check reads" in
SKILL.md; the schema keywords applied are rows J5–J8, and no others.

Picking one of two candidates is not a repair. A draft block followed by a final
block, or an object in the reasoning followed by the answer, is a re-ask: taking
the first is the first-match bug again.

On the unsafe side — never do these silently:

- Add a missing required field (you'd be inventing data).
- Quote a bareword or fix a broken string (you'd be guessing intent).
- Insert a missing brace/bracket (you'd be guessing structure).
- Coerce a wrong enum to the "nearest" allowed value (you'd be overriding the
  model's answer with yours).

Everything on the unsafe side is *authorship*, and authorship belongs to the
model. A parser that authors produces output that looks validated but isn't —
the worst failure mode, because nothing downstream knows to distrust it. When in
doubt, fail to a re-ask; a clean failure is cheap, a silent wrong value is not.

## The bounded retry loop

`output_validate.py` is the deterministic core of a small loop the caller owns:

```
for attempt in 1..MAX:
    raw = model(prompt)
    result = run output_validate.py --value   # exit 0 / 1
    if result.exit == 0: return json(result.stdout)   # the object that was checked
    prompt = original + "\nYour previous output was invalid: " + result.stderr
raise NeedsHuman(last_errors)
```

Two properties make it work:

- **Feedback is specific.** Pass the exact validation errors back
  ("field `confidence` = 150 is above maximum 100"), not "invalid". Specific
  feedback fixes on the next attempt most of the time; a bare retry usually
  reproduces the same output.
- **It is bounded.** Two or three attempts is almost always enough; a model that
  can't produce a valid object by then won't at attempt ten, and each retry
  costs tokens and latency. Cap it and escalate to a human or a fallback.

The script deliberately does not run the model — it stays deterministic, offline,
and testable. The loop lives in the caller, which is where the model and the cap
policy belong.

## Prompt for cleaner output (reduce the need)

Validation is the safety net; a good prompt shrinks how often you need it:

- Ask for *only* JSON, explicitly ("Respond with a single JSON object and no
  other text").
- Provide the schema or a filled example in the prompt.
- Use the provider's schema-constrained output when available — it removes the
  fence-and-prose problem at the source and should come before this skill. For
  Claude that is structured outputs
  (<https://platform.claude.com/docs/en/build-with-claude/structured-outputs>).
  Keep a check behind it: that page says a response might in rare cases not
  match the schema, that a refusal or the token limit can end it early (check
  the stop reason before parsing), and that some values are not enforced by the
  API and must be checked in your code. A plain "JSON mode" without a schema
  gives parseable JSON only: an out-of-range number still parses.

Extraction exists precisely because not every model or call supports a strict
mode, and because "and no other text" is a request, not a guarantee.

## Boundary with prompt-contracts and the envelope

Three layers, don't conflate:

- **prompt-contracts** — *static*, pre-runtime: is the output schema itself
  sound (its enums narrow the registry, its examples don't contradict it)?
- **this skill's JSON-validation path** (`output_validate.py`) — *runtime, per
  instance*: does *this* model response conform to that schema?
- **event-envelope** — the envelope treats the agent body as an opaque
  `payload`; this skill is how the receiving side turns that payload text into a
  validated object without trusting it blindly.

You want all three: a sound schema, checked instances, and a wire format that
keeps the body opaque to the bus until a consumer validates it.
