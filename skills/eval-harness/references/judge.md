# LLM-as-Judge Seam

The evaluator has two intentionally separate layers:

1. **Structural scoring** — deterministic, local, stdlib-only, CI-safe.
2. **Judging by a model** — optional. The bundled seam shows the judge the run's labels only; judging the content itself needs your own wrapper (below).

Do not merge these numbers. A structurally valid output can be wrong, and a useful answer can be wrapped in a malformed event. Keeping the layers separate makes failures diagnosable.

## Bundled behavior

There are two ways to invoke the seam:

- **`--judge` with no command** calls the historical stub, which returns `None`. The script reports judge unavailability and continues to return the structural gate result. It never fabricates a content-quality score.
- **`--judge-cmd "<cli>"`** wires a provider-independent judge: the script gives the external CLI the first 6,000 characters of a **digest** as the last argument. For each scored event the digest holds its number, `agent`, `status` and the `meta` values `event`, `confidence`, `schema_valid` and `alert`, copied unchecked: keep free text out of them. The answers are not in it, so this judge cannot find a wrong one. `meta.alerts` and `meta.flags`, which the rubric reads, are not sent, and a long run is cut without notice (of 200 scored events about 50 fit). The script, expects a JSON verdict on stdout, and **fails soft** — a missing binary, a timeout, an exit code other than 0, or non-JSON degrades to `None`, exactly like the stub, and the report says which. This is the same `--verifier-cmd` seam `cross-model-verification` uses, applied to a run's labels.

```bash
# provider-independent: any CLI that takes the prompt as its last argument and prints a JSON verdict
python3 .claude/skills/eval-harness/scripts/eval_run.py --latest --judge-cmd "my-judge-cli --json"
```

The verdict is **advisory and separate from the structural score** — it is printed under a `judge:` section and **never changes the structural exit code**. It must be the one JSON object in the judge's output (prose or a code fence around it is fine), with a `score` from 0 to 100, a `label` of `pass`, `warn` or `fail` and, if given, `findings` as a list of objects; anything else — an object inside a list, two objects, a missing or non-numeric score, a key other than these three, a judge that ended with a non-zero exit code — is reported as `JUDGE_UNAVAILABLE` with the reason, never shown as a verdict. `examples/fake_judge.py` is a model-free stand-in used by the self-test to prove the seam wires end-to-end and stays advisory.

## Why the stub returns None

A real judge needs project-specific choices that should not be hidden inside a reusable skill:

- model/provider selection,
- credentials and secret handling,
- prompt and rubric calibration,
- sampling controls,
- privacy policy for sending trace-derived content to a model,
- storage format for judge decisions,
- retry and rate-limit behavior.

Until those are explicit, the safest behavior is no content score.

## Wiring a real judge

To judge content, write a local wrapper that sends the output itself to a model and keeps the result apart from the structural score. It can be the `--judge-cmd` command: ignore the digest it is given, read the outputs from where your pipeline stores them, and print the verdict.

The verdict must have exactly these top-level keys (any other is refused); the keys inside a finding are yours to choose:

```python
def llm_judge(events, rubric):
    """Return content-quality results or None when unavailable.

    Return shape:
    {
        "score": 0-100,
        "label": "pass|warn|fail",
        "findings": [
            {
                "event_index": 3,
                "agent": "writer",
                "severity": "low|medium|high",
                "reason": "short explanation",
                "evidence": "sanitized excerpt or field reference"
            }
        ]
    }
    """
```

Keep this result under a field such as `judge`, not `structural_score`.

## Privacy rules

Before sending anything to an LLM judge:

- Prefer sanitized summaries and field-level references over raw outputs.
- Remove secrets, user identifiers, tokens, file paths with usernames, and private prompts.
- Decide whether trace metadata is allowed to leave the environment.
- Log model id and rubric version for reproducibility, in your own log: the verdict has no key for them.

If privacy constraints prevent model access, keep using the structural score only.

## Calibration rules

Do not use a judge score as a release gate until it has been calibrated against human review. Start by logging judge results alongside structural scores, then compare:

- false positives: judge fails acceptable outputs,
- false negatives: judge passes bad outputs,
- instability: same input receives materially different scores,
- overlap: judge flags issues already caught structurally.

Only after calibration should a project decide whether judge results are advisory or blocking.

## Failure behavior

A judge integration should fail soft by default:

- credential missing → return `None`, emit `JUDGE_UNAVAILABLE`, keep structural result,
- provider timeout → return `None` or a separate judge error, keep structural result,
- malformed judge response → ignore judge result, keep structural result,
- structural parse failure → exit code 2 before judging.

This prevents external model outages from hiding deterministic structural regressions.
