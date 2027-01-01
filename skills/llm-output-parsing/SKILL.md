---
name: llm-output-parsing
description: >-
  Read a typed value out of a model's reply only where the text states it alone, in one of a short list of forms; otherwise report why and signal a re-ask. Two shapes: free-form prose you can't get as JSON (a verdict, score or yes/no on a labeled line such as `Verdict: approve`; a label line that holds more than the value, and labels that disagree, are reported `ambiguous`, not read), and "mostly JSON" wrapped in one fence or in prose (extract, one safe repair, check against five schema keywords, hand over the checked object). The forms read are a closed table in the skill; nothing outside it is promised. This is the fallback: where the provider offers schema-constrained output, use that first. Use when a downstream agent consumes another agent's output and a naive regex or `json.loads` returns the wrong value or crashes. Works on any model's text, not a provider format.
license: Apache-2.0
metadata:
  version: "1.1.0"
---

# LLM Output Parsing

The dangerous bug in reading a model's output is the one that looks like success. You regex the first `approve` out of a judge's reply — but the judge *reasoned* "my instinct was to reject… on reflection, approve", so you extract `reject`, the exact opposite of the verdict, with no error raised. The scripts here are built against that: a value is read only where the text states it **alone and consistently**, in one of the forms of the table below. Where a label line leaves room for doubt (two labels that disagree, "do not approve", "85/100") or a possible value stands only in unlabeled text, they report `ambiguous` and pick none, because a wrong value that looks certain is worse than "I couldn't tell — ask again."

What the scripts do not do: they do not understand sentences, they do not call a model, and they do not re-ask. They exit 1 with the reason; the retry loop is yours. Exit 0 means the text stated the value plainly. It does not mean the value is right.

**Use this as the fallback, not the first choice.** If your provider can constrain the output to a schema, use that: the reply then follows your JSON schema and there is no prose to parse. Anthropic documents this as structured outputs (`output_config.format` with a JSON schema): <https://platform.claude.com/docs/en/build-with-claude/structured-outputs>. Even then, that page says that in rare cases a response might not match the schema, and tells you to check the stop reason before parsing (a refusal or the token limit can end a reply early) and to check in your own code the values the API does not enforce. This skill is for the rest: text from a component you cannot change, a judge that reasons out loud, a model or call with no such mode.

## Two problems, one boundary

- **Prose you can't get as JSON.** The producer is a component you don't control, a model answering conversationally, or an LLM judge burying its verdict in reasoning: *"my first instinct was to reject this, but on reflection I'd approve it, maybe 85% confident."* You still need the decision out of that text.
- **"Mostly JSON."** You asked for JSON and got JSON *with company*: a ```json fence, a "Here's the result:" preamble, a "let me know if you need changes" coda, a trailing comma learned from a million code samples. Every one makes `json.loads(raw)` throw.

Different inputs, different failure modes — but the same consumer boundary and the same refusal to guess. Handle the one you have.

## What this check reads

This table is the whole promise. Each row has a case of the same number in `examples/cases.json` (`P1 …`, `J1 …`), run by the self-test. A form that is not in it is not read, and the two halves below add nothing to it.

**`parse_output.py` (prose).** The name of a target is matched in any letter case.

| № | Form | Example | Result |
|---|---|---|---|
| P1 | `name: value`, the value alone on the rest of the line | `Verdict: approve` | `approve` |
| P2 | `name = value` | `score = 85` | `85` |
| P3 | `name is value` | `blocking is yes` | `True` |
| P4 | words before the name are not read | `Final verdict: approve` | `approve` |
| P5 | `*`, `_` or backticks that close right after the `:`, `=` or `is` and are followed by a blank; with `__` on both sides it is the same label | `**Verdict:** approve`, `__Verdict is__ approve` | `approve` |
| P5b | the name alone inside one matched pair of `**` or `__`, directly followed by `:`, `=` or `is`; in every other respect the label of P1–P3 | `**Verdict**: approve`, `__Verdict__: approve` | `approve` |
| P6 | the value on the line after `name:` | `Verdict:` / `approve` | `approve` |
| P7 | a matched pair around the value (quotes, `*`, backticks, `[]`, `()`) and a final full stop | `Verdict: **approve**.` | `approve` |
| P8 | enum: one of the spec's values. The value as it stands is compared first, before a mark or full stop is removed, so `U.S.` and `(red)` can be values; letter case is ignored unless it tells two values apart | `Verdict: APPROVE` | `approve` |
| P9 | number: digits 0–9 with an optional sign, up to 30 digits, read exactly | `Timestamp: 1735689600000000` | `1735689600000000` |
| P10 | number: a decimal with a point, up to 15 digits after its leading zeros | `Score: 85.5` | `85.5` |
| P11 | boolean: `yes`, `true`, `y`, `1`, `no`, `false`, `n`, `0`, letter case ignored | `Blocking: No` | `False` |
| P12 | the whole reply is the value, when the spec has one target | `approve` | `approve` |
| P13 | the label more than once, with the same value alone each time | `Verdict: approve` … `Verdict: approve` | `approve` |

Reported, exit 1, when the check meets it:

| № | What it meets | Example | Result |
|---|---|---|---|
| P14 | two labels of one target with different values | `Verdict: reject` … `Verdict: approve` | `ambiguous` |
| P15 | a label line with more than the value, or a one-sided mark | `Verdict: do not approve`, `Score: 85/100`, `Score: <5` | `ambiguous` |
| P16 | a label with a value beside a label of the same target without one | `Verdict is maybe` … `Verdict: approve` | `ambiguous` |
| P17 | the name followed by `:`, `=` or `is` in a form that is not P1–P5b: other marks between the name and the `:`, `_` glued to the name, or the name inside a longer word | `Score**: 6`, `Score_: 6`, `subscore: 6`, `non-blocking: yes` | `ambiguous`, "looks like a label but is not in a listed form" |
| P18 | a number longer than P9 or P10 | `Score: 0.12345678901234567` | `ambiguous` |
| P19 | no label, and a possible value in the text: an enum value as a whole word, a boolean word, a number inside the target's bounds | `I cannot approve this` | `ambiguous` |
| P20 | labels that hold no allowed value; a labeled number outside its bounds | `Verdict: maybe`, `Score: 150` | `invalid` |
| P21 | no label and no possible value | `Looks fine to me.` | `not_found` |

Not read, and not noticed: the name written without `:`, `=` or `is` right after it (`Score - 6`, `Score → 6`, `Scores: 6`, `Score (final): 6`, a full-width colon). Such a line is not a label. If a label in a listed form is also there, that label is read and the other line is not compared with it; if none is, row P19 or P21 applies. Sentences are not understood: negation, hedging and units are never interpreted, only reported by rows P15 and P19.

Limits: closing full stops that are repeated with blanks between count as one (`red. .` is `red`). A number with a fraction is an ordinary floating-point number, in prose and in JSON, also in what `--value` prints: about 15 to 17 digits are kept, and a very small one becomes 0.

**`output_validate.py` (mostly JSON).**

| № | Form | Example | Result |
|---|---|---|---|
| J1 | the reply is one JSON object, from its first `{` to its last `}`; fence marks inside its strings are text | `{"action": "approve"}` | checked |
| J2 | one fenced block, unmarked or marked `json` in any letter case, that holds the object; prose around it without `{` | ` ```json ` … ` ``` ` | checked |
| J3 | one object in prose, taken from the first `{` to the bracket that closes it; no `{` or `[` before it, no `{` after it | `Here it is: {"action": "approve"} Thanks.` | checked |
| J4 | repair: a comma that follows a value and stands directly before `}` or `]`, outside strings | `{"action": "approve",}` | comma dropped |
| J5 | schema `required`: the top-level field is there | `"required": ["action"]` | checked |
| J6 | schema `type` of a top-level field: `string`, `number`, `integer`, `boolean`, `object`, `array`, `null` | `"type": "integer"` against `5` | checked |
| J7 | schema `enum` of a top-level field, compared as JSON values | `"enum": [1]` against `1.0` | equal; `true` is not `1` |
| J8 | schema `minimum` and `maximum` of a top-level field that is a number | `"maximum": 100` against `150` | reported |
| J9 | `--value`: the checked object as one line of JSON on standard output | | printed on exit 0 only |

Reported, exit 1: two fenced blocks; a fenced block with another mark (` ```python `); a `{` outside the part taken, and a `[` before the object, which is then taken as the start of a list (J10); a top-level list (J11); JSON that never closes; a key given twice, `NaN`, infinity, a number too long to read; anything a strict JSON parser refuses after the one repair. Refused, exit 2: a schema with a keyword other than the five above (`title`, `description` and a top-level `"type": "object"` may stand beside them), so no schema is half-applied (J12).

Not checked, and the success line says so: fields the schema does not name, and everything nested inside a field. `integer` is stricter than JSON Schema: `5.0` is not an integer here. A bound is applied to numbers only: give `type` as well if a text must not pass.

## Half 1 — recovering a signal from prose

A value is taken in two places only (rows P1–P13; the name may stand inside `**` or `__`, row P5b):

- on a **labeled line**: `name: value`, `name = value` or `name is value`, with nothing after the value on that line ("Verdict: approve", "Score: 85.5", "blocking is yes");
- as the **whole reply**, when the spec has a single target (the model answered just `approve`).

A matched pair around the value (quotes, `**bold**`, backticks, square or round brackets) and one final full stop are ignored. Nothing one-sided is removed: `<5`, `~85`, `approve;` and `approve!` are not values. Each target gets one of four outcomes:

- **ok** — one value, standing alone; the labels of this target agree. Still the model's claim: verify it where a wrong value is costly.
- **not_found** — no label, and no possible value in the text (P21). The caller re-asks or applies a *documented* default — a knowing choice, not a silent zero.
- **ambiguous** — a possible value is there but cannot be read safely (P14–P19). **The caller must not guess.** Re-ask, or escalate to a human. Examples:
  - two labels of one target that disagree (`Initial verdict: reject` … `Final verdict: approve`; `my first verdict is reject, but…` in the reasoning);
  - a label with a value beside a label of the same target without one (`The verdict is below.` or `Verdict is maybe`, then `Verdict: approve`): the second is not taken over the first;
  - a label line that holds more than the value: `Verdict: do not approve`, `probably approve`, `<5`, `85 points`, `85/100`, `85%`, `1,000`;
  - a place that looks like a label and is not in a listed form (`Score**: 6`, `Score_: 6`, `subscore: 6`);
  - a value that appears only in unlabeled text (`I cannot approve this`, `there are 3 open bugs`). For a number, only figures inside the target's bounds count, so a `2026` does not disturb a 0–100 score.
- **invalid** — the labels of the target hold no allowed value (`Verdict: maybe`), or a labeled number is outside its bounds (`Score: 150`). An out-of-range number without a label is not seen as a score at all.

Limits to know: the words *before* a label are not read (`Final verdict:` and `Initial verdict:` are both just `verdict`), and a line like `Verdict: approve, score: 9` is ambiguous because the value does not stand alone. So **prompt the producer to end with one line per signal and nothing else on it**:

```
Verdict: <approve|reject|revise>
Score: <0-100>
Blocking: <yes|no>
```

Tell the producer to write the bare word or number there, without the angle brackets. The reasoning above those lines may say anything, as long as it does not itself write `verdict:`, `verdict =` or `verdict is`: each such place counts as a label and must hold the same value, alone.

**Changed in 1.1.0, on purpose.** Replies that version 1.0 read are now reported instead: a value found only in unlabeled text (`I would approve this`); a label line with anything after the value (`approve, score 9`, `approve;`, `approve (sure)`, `85%`); a label repeated with another or no value; a reply that also holds the name glued into another label (`subscore: 6`, `risk_score: 6`, `Score_: 6`); a whole number of more than 30 digits or a decimal of more than 15, which 1.0 rounded. A labeled decimal is now read whole (`85.5`, not `85`; `0.85`, not `0`), and `85.0` is reported as `85.0`. A whole number of 17 to 30 digits is read exactly, where 1.0 rounded it. `**Verdict**: approve`, `__Verdict__: approve` and `__Verdict is__ approve` are now labels like `Verdict: approve`. Version 1.0 did not see them as labels and scanned the whole reply instead, so it refused such a reply when the reasoning named another value (`I first wanted to reject` … `**Verdict**: approve`); it now passes, exactly as the same reply with the plain label always did. So two kinds of reply that 1.0 refused only because it misread them now pass: a decimal whose whole part alone was out of bounds, and an enum value that holds `.`, `,` or `;` or contains another value of the enum.

## Half 2 — validating "mostly JSON"

When you *did* get JSON, the boundary is a four-stage pipeline, and its safety rule is the same: locating and de-fencing JSON is deterministic and lossless; *filling in a missing field or fixing a wrong one is authorship* — the model's job, via a bounded retry, not something a parser papers over.

1. **Extract** (J1–J3). Take the JSON from the fenced block if there is exactly one (unmarked, or marked `json`); otherwise take the part from the first `{` to the bracket that closes it and ignore the prose around it (brackets inside strings do not count). There must be one place the answer can be: two fenced blocks, or a second `{` outside the part taken, may be a draft and a final answer, and the script cannot tell which — that is a re-ask, not a first-match pick. The result must be an object; a top-level list is refused, and so is a reply with a `[` in the prose before the object (`[1] Final answer: {...}`), because the part taken then starts at that `[`.
2. **Repair — safely only** (J4). One repair: a comma that follows a value and stands directly before `}` or `]` is dropped. Text inside strings is never touched. Anything that could change a value (quoting a bareword, inventing a close brace) is off-limits — a silently-wrong object is worse than a clean failure.
3. **Parse.** Strictly: a key given twice, `NaN`, infinity or a number too long to read is not usable JSON. If it still won't parse after the safe repair, that's a re-ask, not a heroics problem.
4. **Validate** (J5–J8). Required fields present, types correct, enums and numeric bounds respected — where a structurally-valid but semantically-wrong output (an out-of-range score, an invented enum value) is caught before it reaches a consumer. Only `required`, `type`, `enum`, `minimum` and `maximum` are applied, on the top-level fields the schema names; a schema with another keyword is refused (exit 2) instead of half-checked. Fields the schema does not name, and everything nested inside a field, pass unchecked, and the success line says so. As in JSON Schema, `true` is not `1` in an enum and `1` equals `1.0`, and a bound applies only to a number: give `type` as well if a text must not pass. Unlike JSON Schema, `integer` refuses `5.0`.

**Changed in 1.1.0, on purpose.** Replies that version 1.0 accepted are now a re-ask: two fenced blocks (1.0 took the first); a `{` outside the part taken; `true` or `false` where the enum lists `1` or `0`; a comma with no value before it (`{,}`, `[1,,]`), which 1.0 removed. A comma inside a string is no longer touched by the repair. One kind of reply that 1.0 refused only because it misread it now passes: a valid object with `{`, `}`, `[`, `]`, `,}` or fence marks inside a string.

The three JSON outcomes map to the three exit codes: **valid (0)** hand downstream — run with `--value` and the checked object is printed as one line of JSON on standard output, so you use exactly the object that was read instead of parsing the raw text again (all of it, including fields the schema does not name); **invalid (1)** the caller re-asks with the specific error as feedback ("field `confidence` must be 0–100; you returned 150") up to a bounded number of retries; **input error (2)** a file is missing or the schema cannot be applied — a wiring problem, not a model one.

## Which half, and when

If you control the producer, use the provider's schema-constrained output where it exists; failing that, **ask for JSON and use Half 2**. Half 1 is the fallback for when you can't change the producer (a component you don't own, an inherently narrative answer, a judge that reasons out loud). Prose extraction is second choice, not the default.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/parse_output.py` | **RUN** | Half 1: read enum / number / boolean targets that stand alone on a labeled line (or are the whole reply), rows P1–P13; reports ok / not_found / ambiguous / invalid per target. |
| `scripts/output_validate.py` | **RUN** | Half 2: extract → safe-repair → parse → validate one raw output against a schema subset (required, type, enum, min/max), rows J1–J9; `--value` prints the checked object. |
| `references/parsing-design.md` | **READ** | Why ambiguity beats first-match, prompting for labels, handling each outcome. |
| `references/validation-design.md` | **READ** | The safe-vs-unsafe repair line, the bounded retry loop, and where this sits vs schema contracts. |
| `examples/selftest.sh` | **RUN** | Runs both scripts on the cases in `examples/cases.json`: one per row of the table above, and more on disagreeing labels, negation, units, stray words; two JSON blocks, commas inside strings, invalid and cut-off JSON. |

```bash
python3 .../parse_output.py    --spec spec.json           --output raw.txt   # prose
python3 .../output_validate.py --schema json-validation/out.schema.json --output raw.txt --value   # mostly-JSON; prints the object
```

## Common pitfalls

- **First-match extraction (prose).** Grabbing the first enum word ignores that the model may argue the other side first — the silent-wrong-answer bug this is built to prevent.
- **`json.loads(raw)` with no extraction (JSON).** Crashes on the fence, the preamble, the coda — i.e. on most real outputs. Extract first.
- **"Repairing" by guessing.** Adding a missing field or coercing a wrong enum hides a real model error and ships a plausible-looking lie. Repair only what can't change meaning; escalate the rest to a re-ask.
- **Guessing on ambiguity.** If the prose says both, the honest answer is "ask again", never a coin flip dressed as certainty.
- **Reading exit 0 as "correct".** It means the reply stated the value plainly and it fits the declared type, set or bounds. A model can state a wrong verdict plainly.
- **Retrying without the error.** "Try again" gets the same output; "field X must be an integer, you sent a string" gets a fix. Feed the specific failure back.
- **Unbounded retries.** A model that can't produce valid output in 2–3 tries won't on the 10th; cap it and surface the failure.
- **Treating not_found as a default value.** "No verdict found" is not "reject"; surface it and let the caller decide.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes (prose clean → 0, ambiguous/missing/out-of-range → 1, missing spec → 2; JSON clean/fenced/prose/trailing-comma → 0, bad enum-or-bounds, two blocks and non-JSON → 1, missing schema → 2; output the parser gives up on — overlong number, too-deep nesting, not UTF-8 → 1, the same damage in the schema → 2).
- [ ] Schema-constrained output from the provider is used wherever it is available; this skill covers only what is left.
- [ ] The producer is prompted to put each signal alone on its own labeled line.
- [ ] The producer's label lines are in a form of the table (P1–P7); the caller re-asks on `ambiguous` rather than guessing.
- [ ] The only JSON repair is the trailing comma outside strings; nothing is invented, and the consumer uses the object printed by `--value`.
- [ ] The caller's loop turns exit 1 into a bounded re-ask carrying the specific error, not a crash or a coercion.
- [ ] JSON (Half 2) is used instead of prose extraction wherever the producer can be changed.

## Related skills in this bundle

- `prompt-contracts` — validates the output *schema* statically (enums narrow the registry); this validates a runtime *instance* against that schema.
- `event-envelope` — the envelope carries an opaque `payload`; this is how a consumer safely turns that payload text into a checked object.
- `cross-model-verification` / `two-layer-critic` — a verifier's or judge's verdict often arrives as prose; this is how you read it where it is stated plainly, and learn when it is not, before acting.
- `eval-harness` — both refuse to manufacture certainty a source doesn't support; here it's the extracted value, there (its grounding check) it's the factual claim.
