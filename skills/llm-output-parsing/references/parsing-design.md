# Output parsing design

Loaded on demand. Why ambiguity beats first-match, prompting for labels, handling
each outcome, and when to abandon prose parsing for JSON.

## Why ambiguity handling is the whole point

Extracting a signal from prose is easy until the prose disagrees with itself,
which model prose does constantly — it reasons through options before concluding.
"I'd reject this on the edge case, but actually approve given the tests" contains
both verdicts. First-match extraction returns `reject`; last-match returns
`approve`; both are guesses that happen to be right or wrong depending on the
model's rhetorical order, and neither knows it guessed.

Noticing the conflict needs understanding the sentence, and a script has none:
"I cannot approve this" holds one enum word and means the opposite. So the
extractor does not read free text at all. It takes a value only where it stands
alone (on a labeled line, or as the whole reply of a one-target spec), in the
forms listed in the table "What this check reads" in SKILL.md. Where there is
no label and the text mentions a possible value, it reports `ambiguous`, for a
re-ask or a human to decide.
This costs a round-trip occasionally; it saves you from a decision pipeline that
confidently acts on the opposite of what the model meant. The rule: **never
convert uncertainty in the source into false certainty in the output.**

## Prompt for labels — it collapses the ambiguity

The single most effective thing you can do is make the producer *label* its
signals, even while answering in prose:

```
End your response with these lines, exactly:
Verdict: <approve|reject|revise>
Score: <0-100>
Blocking: <yes|no>
```

A labeled value is read from its own line, so the reasoning above it can mention
the enum words freely. Three limits, reported as `ambiguous` rather than
guessed:

- Each place where the name is directly followed by `:`, `=` or `is` counts as
  a label, also inside the reasoning, and they must hold the same value. A
  place of that kind in a form the table does not list (`Score**: 6`,
  `__Score:__ 6`, `subscore: 6`) is reported, not skipped. The name written another way
  (`Score - 6`, `Scores: 6`) is not a label and is not compared. "My first
  verdict is reject, but…" followed by `Verdict: approve` is two labels that
  disagree. So is "The verdict is below." or "Verdict is maybe" followed by
  `Verdict: approve`: a label that holds no value is not skipped in favour of
  one that does. Ask the producer to write each label once and not to use
  "verdict is …" in its reasoning.
- The value must be alone on the line. `Verdict: approve (fairly sure)`,
  `Verdict: approve;`, `Score: 85/100`, `Score: 85%`, `Score: 1,000`,
  `Score: <5` and `Score: ~85` are not read; `Score: 85.5` is, whole (a whole
  number up to 30 digits, a decimal up to 15; a longer one is reported). Only a
  matched pair around the value (quotes, `**bold**`, backticks, square or round
  brackets) and one final full stop are ignored. Angle brackets are not: tell
  the producer to write the bare word, not `<approve>`.
- Words before the label are not read: `Final verdict:` and `Initial verdict:`
  are the same label.

Without a label nothing is read from the text, except a reply that is only the
value when the spec has a single target.

## Handling each outcome

- **ok** — the text stated one value, alone, and it is in the enum or within
  the bounds. That is what the model said, not a check that it is right.
- **not_found** — the signal isn't there. Two honest responses: re-ask (prompt
  the label explicitly), or apply a *documented, deliberate* default. Never
  silently substitute a zero/false — "no verdict" and "reject" are different
  facts, and conflating them hides real failures.
- **ambiguous** — re-ask with a sharper prompt ("Respond with only `Verdict:`
  and one of approve/reject/revise"), or escalate. Bound the retries like any
  model loop (the JSON-validation path of this skill shares this discipline).
- **invalid** — the label holds no allowed value (`Verdict: maybe`), or a
  labeled number is outside its bounds (`Score: 150`). Treat like ambiguous: re-ask with the constraint stated.

## Type constraints make invalid detectable

Declare the constraints in the spec so the extractor can reject nonsense:

- **enum** — the closed set of allowed values; a label that holds none of them
  is `invalid`.
- **number** — `min`/`max` bounds; a labeled out-of-range figure is `invalid`,
  and in unlabeled text only figures inside the bounds are reported as
  candidates (a `0-100` score ignores a "2026" in the prose).
- **boolean** — yes/true/y/1 or no/false/n/0, alone on its labeled line.

Without constraints, everything that parses is "valid", and you lose the
`invalid` outcome that catches the model's out-of-range or off-menu answers.

## When to stop parsing prose and demand JSON

Prose parsing (Half 1) is a fallback, and it has a ceiling. Reach for JSON +
the validation path (Half 2, `output_validate.py`) when:

- You control the producer. Then use the provider's schema-constrained output
  if it has one (for Claude: structured outputs,
  <https://platform.claude.com/docs/en/build-with-claude/structured-outputs>),
  or at least ask for JSON.
- The structure is more than a few flat signals (nested objects, lists of
  records — prose extraction gets brittle fast).
- The cost of a wrong extraction is high and re-asks are cheap (make the format
  strict rather than lean on recovery).

Use this skill when the producer is fixed, the signals are few and flat, and
narrative output is what you've got. It's a good tool for a real situation — not
the situation to design toward.
