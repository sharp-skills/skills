---
name: agent-memory-hygiene
description: Rules for an agent's persistent memory, and a read-only lint that reports where a store breaks them — entries with no source, entries past an age limit, a short list of known secret formats, and facts that carry no trusted label. What the lint reads is a closed table in the skill; it finds, it does not block a write, and a clean run is not proof the store is clean. Use this when agents write to and read from a long-lived memory store, when old remembered "facts" start misleading current runs, when memory grows without bound, or when you worry a prompt injection could persist into memory. The recall a stale or poisoned memory returns is worse than no memory at all.
license: Apache-2.0
metadata:
  version: "1.1.0"
---

# Agent Memory Hygiene

Persistent memory is what turns a stateless model into an agent that accrues context across runs — and it is exactly as dangerous as it is useful. Every property that makes memory helpful (it's durable, it's recalled automatically, it's trusted as background) is a liability when the memory is wrong: a stale fact is asserted as current, a secret written once is read into every future context, an attacker's "fact" survives long after the malicious page is closed. Unmaintained memory doesn't stay neutral; it rots, and rotten recall is worse than none.

This skill is the hygiene that keeps recall worth trusting. It comes from operating a file-per-fact agent memory: each memory is a small record with provenance and a timestamp, distilled and retired on a discipline rather than hoarded. It has two parts: four rules for what goes into memory, and `memory_lint.py`, which reads a finished store and reports where the rules are broken.

**What the script is.** A read-only lint of one JSON file in its own shape (see the script's head). It changes nothing: it does not block a write, expire, retire or rewrite an entry. The gate that refuses a bad write is yours to build, in your memory writer; the lint's rules are a starting point for it. What it reports is limited to what a pattern and a label can show: the table below is the whole promise.

## What this check reads

Each row has a case of the same number in `examples/cases.json` (`M1 …`), run by the self-test. A form that is not in the table is not read.

| № | What is read | Example | Reported when |
|---|---|---|---|
| M1 | `source`: a text | `"source": "trace-4a1"` | it is missing, empty or blank |
| M2 | the date in `updated`; in `created` when `updated` is missing or empty. A date alone is midnight UTC | `2026-06-01` | see M5–M7 |
| M3 | a date, `T` or one blank, and a time `HH:MM` or `HH:MM:SS`, with an optional fraction of a second (six digits are used); read as UTC | `2026-06-01T12:00:00`, `2026-06-01 12:00` | see M5–M7 |
| M4 | the same with `Z` or an offset `+HH:MM` / `-HH:MM` after the time | `2026-06-01T12:00:00+02:00` | see M5–M7 |
| M5 | a date in another form, or one that does not exist | `01/06/2026`, `20260601`, `2026-06-01T12:00:00+0200`, `2026-02-30` | always: "not in a form this lint reads" |
| M6 | age against `--max-age-days`, as an exact span of time | 36 hours against a limit of 1 day | the entry is older than the limit |
| M7 | a date ahead of now | `2099-12-01` | it is more than one day ahead |
| M8 | `sk-` and 16 or more letters, digits, `-` or `_` | `sk-ant-api03-EXAMPLE-not-a-real-key` | found |
| M9 | GitHub tokens: `ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_` and 20 or more letters or digits; `github_pat_` and 20 or more | `gho_EXAMPLEnotARealToken01` | found |
| M10 | Slack tokens: `xoxb-`, `xoxp-`, `xapp-`, `xwfp-` and 10 or more letters, digits or `-` | `xoxb-EXAMPLE-not-a-real-token` | found |
| M11 | Stripe secret keys: `sk_` or `rk_`, an optional `org_`, `live_` or `test_`, 8 or more letters or digits | `sk_live_…` | found |
| M12 | AWS access key ids: `AKIA` or `ASIA` and 12 or more capitals or digits | `ASIAIOSFODNN7EXAMPLE` | found |
| M13 | a PEM private key header | `-----BEGIN OPENSSH PRIVATE KEY-----` | found |
| M14 | a JSON Web Token: three parts joined by dots, the first two starting `eyJ` | `eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.c2ln` | found |
| M15 | a URL with `user:password@` | `postgres://app:changeme@localhost/main` | found |
| M16 | one of the words `password`, `passwd`, `pwd`, `passphrase`, `secret`, `token`, `api key`, `access key`, `secret key` (also with `_` or `-`), then `:` or `=` and a value | `api_key=abc123` | found |
| M17 | `password is …` (also `passwd`, `pwd`, `passphrase`) where the next word holds a digit or one of `!@#$%^&*` | `the password is changeme1` | found |
| M18 | 32 or more letters, digits, `-` or `_` in a row with a capital, a small letter and a digit among them | `Xy7Xy7Xy7Xy7Xy7Xy7Xy7Xy7Xy7Xy7Xy7Xy7` | found |
| M19 | an e-mail address | `person@example.com` | found |
| M20 | where M8–M19 are searched: each field name and each text or number value of the entry, also in nested objects and lists; a value is read together with the name of its field (`"password": "x"` is `password: x`). A message does not print a find: a field name, id, label or date that is one is shown as `<hidden>` | `"owners": {"person@example.com": true}` | found |
| M21 | `type` and `trust`, letter case ignored, nothing else in the field. Types `note`, `project`, `reference` need no label | `"type": "fact", "trust": "verified"` | another type, or none, without the label `verified` or `trusted` |
| M22 | the `text` of two entries, letter case and runs of blanks aside | `The prod region is us-east-1.` twice | they are the same |
| M23 | the number of entries against `--max-entries` | 4 entries, cap 2 | it is above the cap |

Not read: a secret in a form that is not M8–M19 (so a clean run says "no listed secret form found", never "no secrets"); a secret split over two fields; phone, card and ID numbers; whether a `source` exists or a `trust` label is deserved; near-duplicates. `true`, `false` and `null` hold nothing to search. A field of the wrong JSON type (a number for `text`, an entry that is not an object) is bad input, exit 2.

Limits: the minutes of a time offset are not checked (`+01:60` is read as two hours). Entries with an empty or blank `text` are not compared as duplicates.

## The four properties

1. **Provenance.** Every entry records where it came from — a source or trace id. A fact with no origin can't be trusted, can't be audited, and can't be retired *on cause* when its source is later found wrong. "I remember this" is not enough; "I remember this from run X" is.
2. **Freshness.** Every entry carries a timestamp, and an entry older than one store-wide limit (`--max-age-days`) is flagged, as is a date more than a day in the future (rows M2–M7). Ages are compared as exact spans of time (36 hours is over a 1-day limit); a date without a time zone is read as UTC. A date in a form the table does not list is reported as not read, the same on every Python version. Entries have no expiry of their own. Memory is point-in-time: the moment you assert an old fact as if it were checked today, you mislead. Old isn't automatically wrong — it's *unreviewed*, which is its own risk. The remedy is re-verify or retire, not blind trust.
3. **No secrets.** Memory is read into many contexts with little scoping, so a credential in memory is a credential leaked broadly and repeatedly. Keep the secret in a vault and a *reference* to it in memory ("token in vault at ops/deploy"), never the token itself. The lint searches each field name and each text or number value of an entry (not only `text`; row M20) for a list of known forms (rows M8–M19): documented key prefixes of a few vendors (see `SECRETS` in the script), PEM private keys, JSON Web Tokens, URLs with a password, `password: value`-style pairs, long random-looking strings, and e-mail addresses. A list can find a secret; it can never show there is none, so a clean run says "no listed secret form found", not "secret-free". Other personal data (phone, card, ID numbers) is not searched for. Add your own formats. One side effect: `password: <anything>` is reported even when the value is a reference, so write the reference as a sentence ("the deploy password is kept in the vault at ops/deploy").
4. **No poison.** An entry sourced from untrusted content (a web page, an inbound message) may not be stored as an authoritative fact. This is how a prompt injection becomes *permanent*: the malicious instruction is recorded as truth and recalled forever. Untrusted-sourced entries stay typed as untrusted notes, never promoted to fact without verification (the memory-side of `agent-isolation`'s trifecta thinking). The lint checks the labels, not the truth (row M21): an entry typed `fact`, `rule` or `policy` (or with a missing or unknown type) must carry a `trust` label it knows as trusted (`verified` or `trusted`, in any letter case, with nothing else in the field). A missing or unknown label is reported, also when the source is plainly external, such as a URL. Whether the content really was verified, the lint cannot know: the label is the writer's word.

**Changed in 1.1.0, on purpose.** Stores that version 1.0 passed are now reported: a secret form or e-mail address outside `text` (in `source`, in a field name, in a nested field), and the forms among M8–M18 that 1.0 did not list (it knew `sk-`, `ghp_`, `AKIA`, RSA and EC key headers and `password:`); a fact, rule or policy, or an entry of an unknown or missing type, without a trusted label; an age over the limit by part of a day; a date more than a day ahead; a date in a form outside M2–M4 that a newer Python happened to read (`20260601`, `2026-06-01T12:00:00+0200`, a small `z`, an hour alone); `--now` in such a form is bad input, exit 2.

Plus two store-level guards against **unbounded growth** (rows M22, M23): exact-duplicate text is flagged (dedupe), and a total-size cap forces the distill-and-retire discipline — an ever-growing store drowns the relevant memory in noise and degrades recall.

## Write-time, not just audit-time

The script runs as a lint (over the whole store, in CI or on a schedule). The bigger gain is at **write time**, and that part is not shipped: build a gate into your memory writer that rejects the entry with no source, refuses to persist a known secret form, and types an unlabeled or untrusted fact as a note. Run the lint as well — it catches what slipped in before the gate existed, and ageing, which only shows with time.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/memory_lint.py` | **RUN** | Read-only. Reports what the table above lists: missing sources, old, future or unreadable dates (`--max-age-days`, `--now`), the listed secret formats and e-mail addresses, facts without a trusted label, duplicates, and a store over its size cap (`--max-entries`). |
| `references/hygiene-design.md` | **READ** | The one-fact-per-entry model, distill-vs-hoard, write-time gating, and tuning age/size for your domain. |
| `examples/selftest.sh` | **RUN** | Runs the lint on the cases in `examples/cases.json`: one per row of the table, and stores that must pass. |

```bash
python3 .../memory_lint.py --store memory.json --max-age-days 180
```

## Common pitfalls

- **Storing the secret instead of a reference.** The most damaging and the easiest to do; memory is not a vault.
- **Promoting untrusted content to fact.** The recall looks authoritative later, and nothing in the entry reveals it began as an attacker's web page. Type-tag on write.
- **Hoarding.** "Might be useful someday" fills the store with noise that pushes the useful entry out of recall. Distill the lesson, retire the raw material.
- **Provenance-free writes.** Convenient at write time, impossible to audit at recall time; you can't clean what you can't trace.
- **Treating old as trusted.** Age is not correctness; an unreviewed old fact is a claim about *today* made from *then*. Re-verify or retire.
- **Linting but never gating.** Auditing after the fact finds rot late; the leverage is refusing to write it.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes (nothing found → 0; secret form/no source/stale/future date/unlabeled or untrusted fact/duplicate/over-cap → 1; missing store → 2).
- [ ] Every entry has a source/trace id and a timestamp.
- [ ] Secrets are references to a vault, never literal values.
- [ ] Untrusted-sourced entries are typed as untrusted, never as authoritative facts; every fact, rule or policy carries a trusted label set after a real check.
- [ ] The store has a size cap and a distill/retire routine, and your own write gate applies these rules at write time; the lint is the audit behind it.
- [ ] Nobody reads a clean lint run as "no secrets": it means no *known* form was found.

## Related skills in this bundle

- `experience-loop` — the *productive* side of memory: distilled learnings folded into prompts. This skill keeps the raw store the loop draws on clean; the two share the "distill then retire" discipline.
- `agent-isolation` — untrusted-input handling; poison prevention is the same principle applied to what memory records, so an injection can't persist.
- `observability-tracing` — provenance is a `trace_id`; a memory entry's source points back into the run that created it.
- `event-envelope` — the same "carry the correlation id" habit that makes traces auditable makes memory auditable.
