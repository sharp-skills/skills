# prompt-injection-guard examples

Fixtures that exercise the scan offline. Run `sh selftest.sh` (stdlib only).

| File | Role |
|---|---|
| `content.good.jsonl` | Untrusted spans declared delimited, each with its own random marker (such as `<<DATA-9f3a12c7>>`), plus a trusted instruction — no signature matches, nothing undelimited, no marker in the text, no warning. |
| `content.bad.jsonl` | One per class: an instruction override, an undelimited `web` span, a `system:`/"you are now" role spoof, injected `<tool_call>` markup — and `b5`, a **boundary escape** where the untrusted text contains its own marker `<<DATA-1234abcd>>`. Items without a marker also get the warning "boundary was not checked". |
| `content.weakmarker.jsonl` | An untrusted span wrapped in a guessable static marker `<<UNTRUSTED>>` — a **warning** by default (exit 0), a hard finding under `--strict`. |
| `cases.json`, `selftest.sh` | No finding → 0; undelimited-untrusted, an unknown or missing source without delimiting, boundary escape (also in another letter case or a closing form), signatures → 1; guessable or missing marker → warning, or 1 under `--strict`; an empty manifest → 0 with "nothing was scanned"; missing file → 2. A line that is not JSON, or an item whose `text` is missing or not text → 2. |

Try it:

```bash
python3 ../scripts/injection_scan.py --content content.bad.jsonl            # see the boundary escape on b5
python3 ../scripts/injection_scan.py --content content.weakmarker.jsonl --strict
```

The checks that carry weight are the boundary ones (escape, unpredictable
marker); the signature list at the top of `scripts/injection_scan.py` is a
short list of known phrases, cheap and bypassable. The scan reads the manifest,
not the prompt: wrapping the content is your harness's job, and `agent-isolation`
bounds what a successful injection can do.
