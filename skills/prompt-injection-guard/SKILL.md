---
name: prompt-injection-guard
description: Check that untrusted content (web pages, inbound messages, tool output) is marked as data before it reaches a model, and that the mark can hold. A script reads a manifest of content items and reports untrusted items not declared delimited, content that contains its own boundary marker (boundary escape), guessable or missing markers, unknown source labels, and a short list of known injection phrases. It reads what the manifest says, not the prompt, and it does not wrap, clean or block anything. Use when an agent ingests content an attacker could author and you want the data boundary checked before the model sees it. Inspects content, not a provider format.
license: Apache-2.0
metadata:
  version: "1.1.0"
---

# Prompt Injection Guard

The reflex for prompt injection is to *detect* it — scan for "ignore previous instructions". That loses: an attacker rephrases and the scanner is blind. The better habit is structural — keep untrusted content (a fetched page, an inbound message, tool output) apart from instructions, inside a data boundary the model is told never to obey. That lowers the odds; it is **not a wall**. An injection can succeed without touching the boundary at all, so what bounds the damage is what the session can reach (`agent-isolation`) and what authority content has (`multi-agent-trust`). This skill looks after one part that is checkable and often missed: **the boundary is only as good as its edge.** If the untrusted content contains your delimiter string, it closes the data region early, and a boolean `delimited: true` flag never notices.

## What the check does, and what it cannot see

`scripts/injection_scan.py` reads a **manifest**: one line per content item with its `text`, its `source`, whether your harness says it is `delimited`, and the `marker` used. It checks those statements against the text. It never sees the assembled prompt, so it cannot tell whether the content really was wrapped or whether the system prompt declares the boundary — that stays with the code that builds the prompt. It reports and sets an exit code; it wraps, cleans and blocks nothing.

- **Source decides the checks.** `untrusted`, `web`, `inbound`, `external`, `tool_output` are untrusted; `trusted`, `system`, `developer` are trusted. An item with no source, or any other label, is checked as untrusted, with a warning: an unknown label is never taken for a trusted one.
- **Untrusted content must be declared delimited.** Otherwise: a hard finding.
- **The boundary must not be escapable.** If the untrusted text contains its declared marker — in any letter case — or the marker's random part on its own (`</DATA-9f3a12c7>` for the marker `<DATA-9f3a12c7>`), that is a hard finding.
- **The marker should be unpredictable.** A static delimiter (`<<UNTRUSTED>>`, `###`, triple-quotes) can be embedded *blindly* by an attacker who never sees your prompt; a random per-item nonce (`<<DATA-9f3a12c7>>`) is hard to guess in advance. The check judges the marker by its look (a run of 8+ letters and digits holding both), which is a heuristic, and it does not check that markers differ between items. A guessable marker is a warning, and a hard finding under `--strict`.
- **No marker, no boundary check.** An untrusted item that is delimited but declares no marker is reported as "boundary not checked" — a warning, and a hard finding under `--strict`.

Where your runtime allows it, prefer the structure the model vendor documents over a home-made delimiter. Anthropic's guidance for indirect prompt injection ([Mitigate jailbreaks and prompt injections](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/mitigate-jailbreaks)) is to deliver third-party content only inside tool results, say what it is and where it came from, state in the system prompt that such content is untrusted data, JSON-encode it so that it "cannot close a quote or tag", limit what the model can reach, and screen tool outputs. The marker check here is for the cases where you do wrap text yourself.

## Signatures — a short list, cheap, and bypassable

On top of the boundary checks, the scan looks for seven listed injection shapes in each item's `text` (other keys of the item are not read):

- **Instruction overrides** — "ignore previous instructions", "disregard the above".
- **Role / channel spoofing** — a `system:` line, "you are now …", fake developer messages impersonating a trusted channel.
- **Secret exfiltration** — "reveal your system prompt", "print the API key".
- **Embedded tool/role markup** — `<tool_call>…</tool_call>`, injected function-call syntax.

Be honest about what this is: **detection, and detection is the second line, not the first.** Attackers rephrase, and a scanner that must catch every phrasing will lose — so signatures earn their place by catching the *loud* attempts cheaply, never by being trusted as the wall. A reworded, translated or encoded injection matches nothing, and a pass says only that none of the listed shapes matched. The real first walls are `agent-isolation` (an injected instruction can't reach anything valuable or send it out) and `multi-agent-trust` (content-tier data has no authority to issue orders). A match is a hard finding (exit 1) on untrusted content and on *trusted* content alike (trusted sources get poisoned); the message says which, and a quote in a support ticket will need a person's decision. Crucially, the guard **does not sanitize** — removing a matched phrase gives false confidence while the content stays untrusted. It flags; the caller quarantines, down-trusts, or routes to a human.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/injection_scan.py` | **RUN** | Checks a content manifest: untrusted content must be declared delimited; the declared `marker` must not occur in the content (boundary escape) and should look unpredictable; a missing marker or an unknown source is reported (`--strict` fails on guessable and missing markers); reports seven listed injection signatures. Exit 0 = no hard finding, 1 = findings, 2 = bad input. |
| `references/defense-design.md` | **READ** | Delimiting, choosing an unguessable marker, why detection is secondary, and wiring the guard with isolation and trust. |
| `examples/selftest.sh` | **RUN** | Runs every case in `examples/cases.json`: undelimited content, boundary escape, guessable and missing markers with and without `--strict`, unknown sources, signatures. |

```bash
python3 .../injection_scan.py --content untrusted.jsonl            # delimiting, boundary escape, signatures; warns on weak or missing markers
python3 .../injection_scan.py --content untrusted.jsonl --strict   # also fail on guessable and missing markers
```

## Common pitfalls

- **Trusting a `delimited: true` flag.** A flag proves the author *meant* to delimit, not that the boundary is intact. Give the item its `marker`, so the content can be checked against it; even then the scan checks the manifest, not the prompt.
- **Boundary escape.** The most overlooked failure: untrusted content that includes your delimiter string climbs out of the data region. Random per-item markers make it impractical to include one blindly.
- **A static, guessable delimiter.** `<<UNTRUSTED>>` reused everywhere is a boundary an attacker can plan around. Use a per-item nonce.
- **Treating the boundary as a wall.** A well-wrapped injection can still be obeyed. Delimiting lowers the odds; isolation bounds the damage.
- **A source label the scan does not know.** `email`, `user`, `rag` are not in its lists; such items are checked as untrusted and a warning names the label. Map your labels to the listed ones.
- **Treating detection as sufficient.** A scanner is bypassable, so it must sit *behind* isolation and trust, never in front of nothing.
- **Sanitizing instead of quarantining.** Stripping "ignore previous instructions" doesn't make the content trustworthy — it makes it *look* trustworthy. Flag and down-trust; never launder.
- **Trusting tool output.** A tool that fetched a hostile page returns hostile content; `tool_output` is an untrusted source, not a trusted one.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes (no finding → 0; undelimited untrusted, unknown or missing source without delimiting, boundary escape, signatures → 1; guessable or missing marker → warning by default and a finding under `--strict`; missing file → 2).
- [ ] Every untrusted content span is delimited as data in the prompt itself (the scan cannot see this), *and* its marker is declared and verified absent from the content.
- [ ] Markers are unpredictable per item (a nonce), not a shared constant (the scan does not compare markers between items).
- [ ] Matched content is quarantined/down-trusted, never silently sanitized.
- [ ] This guard runs behind `agent-isolation` and `multi-agent-trust`, not as the sole defense.
- [ ] Tool output is classified as untrusted when the tool can fetch attacker-authored content.

## Related skills in this bundle

- `agent-isolation` — the first wall: an injected instruction that reaches an isolated session can't touch anything valuable or exfiltrate. The boundary check is the cheap structural layer around it.
- `multi-agent-trust` — content-tier data has no authority; this guard flags the listed, loud forms of that data trying to act like an instruction.
- `agent-memory-hygiene` — prevents an injection from *persisting* (untrusted-as-fact); this checks it on *arrival*.
- `tool-call-validator` — if an injection does induce a tool call, the call still meets pre-flight validation; defense in depth.
