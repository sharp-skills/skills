---
name: agent-isolation
description: Limit what a prompt-injected or mistaken agent can reach by splitting sessions, so that none holds sensitive access, untrusted input, and an outbound channel at the same time (the lethal trifecta). Ships a checker for a session manifest you write; it flags risky declarations and does not restrict a running agent. Use this when an agent logs into real accounts, drives a browser, or reads inbound messages/web pages an attacker can author; when deciding which capabilities may share a session; or when giving an agent bounded autonomy over money, publishing, or communication. A sandbox or VM protects your host and network — it does not protect the accounts you log in inside it.
license: Apache-2.0
metadata:
  version: "1.1.0"
---

# Agent Isolation

The reflex is to think a VM or sandbox makes an agent safe. It makes your **host and network** safe. It does nothing for the accounts you log in *inside* it — the agent drives those sessions as you, by design, because acting as you is the whole point. So the real question isn't "is the agent contained?" but "if this agent is prompt-injected or simply wrong, what can it reach?" This skill is the discipline that keeps the answer small.

It comes from designing how to log real accounts into an autonomous browser agent safely. The core move is not a clever sandbox setting — it's refusing to let any one session hold all three capabilities an attack needs.

## The lethal trifecta

The framing and the name are **Simon Willison's** — see his writing on the lethal
trifecta and on prompt injection generally. What this skill adds is not the idea
but its enforcement: turning a rule people agree with into a check that reads a
hand-written session manifest and can fail the build.

Stealing data through a prompt injection needs three things **in the same session at once**:

1. **Sensitive access** — a logged-in account or credential with real value.
2. **Untrusted input** — the agent ingests content an attacker can author: a web page, an inbound DM, an inbound email. This is where the malicious instruction arrives.
3. **Exfiltration** — a way to send data out or act outward: send mail/DM, HTTP POST, publish. A logged-in browser is one too: it submits forms and opens any address.

Hold all three and a hidden instruction in a fetched web page can read the logged-in account and mail its contents out — the agent did it "as you." **Remove any one leg and that theft is blocked — but not every kind of damage.** A session that reads untrusted content but holds no account and cannot send has nothing to steal and no way to send it. A session with an account that can *write* (a cloud admin login, a write token, a bank) can still be made to change or destroy things, with no outbound tool at all; that is what the approval rule below is for. A session logged into a sensitive account that never touches untrusted input has nothing to be injected *with*.

So the primary rule is **split sessions**: never co-locate the three legs. The checker's headline job is to flag manifests in which one session declares all three.

## Defense in echelons (one wall fails, the next holds)

Isolation is the load-bearing wall, but not the only one. In priority order:

- **Separate identity (most important, zero tech).** The agent uses its *own* scoped identity — a dedicated email, app-passwords, minimal-scope tokens, a low-limit virtual card. Your bank, primary email, password manager, and work SSO never go in the box. The checker compares each session's identity with your `forbidden_identities` list, so a listed name is caught. Letter case and blanks at either end do not matter (`Owner-Bank` is `owner-bank`); any other difference in spelling does. Without the list nothing is compared, and the output says so.
- **Break the trifecta (isolation).** As above — split sessions so no one of them holds all three legs.
- **Sandbox untrusted work.** Give the session that reads inbound/untrusted content the least power: no logged-in browser, no send. Real runtimes give you the lever — a browser agent like Claude-in-Chrome or OpenClaw's browser, sandbox modes in the orchestration SDKs, per-tool permissions. (Some sandbox modes may offer no browser; check what yours does. Either way, logged-in browsing belongs only in a trusted, self-initiated session, never an inbound-driven one.)
- **Human-in-the-loop on irreversible actions.** Sends, payments, deletions, publishing, and security/2FA changes require manual approval. The checker wants `approval_required: true` in any session that declares one of seven listed actions (`send_email`, `send_dm`, `http_post`, `publish`, `payment`, `delete_data`, `security_change`) or one of four accounts that can act by themselves (`logged_in_browser`, `bank_account`, `cloud_admin`, `api_token_write`): holding such an account is being able to pay, delete or change. It reads the flag; whether a human is really asked is not tested.
- **Audit & reversibility.** Everything the agent holds should be revocable in minutes (scoped tokens, virtual cards, throwaway accounts), and every action should land in the trace (`observability-tracing`).

## What the checker does not see

It reads what you wrote in the manifest, not a running session, and it stops nothing at run time.

- A tool the manifest leaves out is invisible. A capability name it does not know is a violation, in any spelling but the listed one.
- A key it does not know is bad input (exit 2): `tools` written for `capabilities` is refused, not read as "no capabilities". Keys that begin with `_` are notes for people. A session with no `capabilities` list is a violation; write `[]` for none.
- An account that can write plus untrusted input, with approval declared, passes (except `logged_in_browser`, which is a way out as well and so completes the trifecta): the approval flag is all that stands between an injection and that account.
- An account that only reads (`email_account`, `password_manager`) plus untrusted input, with no outbound tool listed, passes.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/trifecta_check.py` | **RUN** | Reads the manifest and fails on: a session declaring all three legs, a listed action or write-capable account without `approval_required: true`, a missing or listed-forbidden identity, a missing `capabilities` list, or a capability name it does not know. An unknown key is bad input. |
| `references/isolation-design.md` | **READ** | The threat model in full, the main-vs-sandboxed session split, the 80/20 to start today, and how to classify a new capability. |
| `examples/selftest.sh` | **RUN** | Shows the checker on a safe split-session layout and an unsafe one. |

```bash
python3 .../trifecta_check.py --manifest sessions.json
```

## Common pitfalls

- **"It's in a VM, so it's safe."** The VM guards the host and network, not the accounts inside. Injection acts within those sessions regardless of the VM.
- **One convenient do-everything session.** The single most common cause of the trifecta: a helpful assistant that reads your inbox, is logged into your accounts, and can reply. That's all three legs.
- **Logging in as yourself.** Master accounts handed to an agent turn every agent mistake into a personal one. Scoped agent identity only; `forbidden_identities` catches the names you list.
- **Trusting inbound as if you wrote it.** Inbound DMs, emails, and fetched pages are untrusted input — the injection vector. Keep them out of any session that also has sensitive access or a send channel.
- **Irreversible actions with no human gate.** Autonomy over money/publishing/deletion without approval means a single bad step is unrecoverable.
- **An unclassified capability.** A tool nobody labeled might grant any leg; the checker fails on a capability name it doesn't know.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes (split sessions → 0; trifecta, ungated irreversible action or write-capable account, forbidden identity, unclassified or missing capabilities → 1; missing file or unknown key → 2).
- [ ] The manifest matches what each session really has; every session lists its `capabilities`.
- [ ] No session declares sensitive + untrusted + exfil together (checked in CI, not by eye).
- [ ] No session that reads untrusted content holds an account that can write.
- [ ] Every capability in every session maps to a known leg; nothing unclassified.
- [ ] Sessions with irreversible actions really stop for human approval, not only on paper.
- [ ] No session runs as a forbidden (master/primary) identity; agent identities are scoped and revocable.

## Related skills in this bundle

- `governance-hooks` — the harness-level guard (no-touch zones, secrets, drift); isolation is the account-level guard. Both assume the agent can misbehave and contain the blast radius.
- `observability-tracing` — the audit leg: every action an isolated session takes lands in the trace, so an incident is reconstructable and reversible.
- `event-envelope` — the `runtime` tag lets policy differ by runtime (e.g. a browser runtime treated as untrusted), which is where isolation decisions attach.
- `mechanize-agents` — a deterministic `code` handler with a validated payload is a way to remove a leg: mechanical, no account, no free-form send.
