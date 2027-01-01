# Isolation design notes

Loaded on demand. The full threat model, the session-role split, how to
classify a new capability, and the smallest safe starting point.

## The threat model in one paragraph

An autonomous agent is useful because it acts with your authority. That same
authority is the risk: if the agent is prompt-injected (a malicious instruction
hidden in a web page, an email, a DM) or simply reasons wrongly, it acts with
your authority in whatever it can reach. Sandboxes and VMs bound the *machine*
(host filesystem, network) — they do not bound the *accounts* logged in inside
them, because the agent is supposed to use those. So containment has to happen
at the level of "what can any one session touch," not just "is it in a box."

## Why the trifecta framing works

Most injection defenses try to detect the bad instruction. That's a losing
game — untrusted content is unbounded and attackers adapt. The trifecta framing
gives up on detection and removes *capability* instead: an injection can only
steal data if the session it lands in can both reach something valuable and send
something out. Take away either, and that theft is blocked.

Theft is not the only damage. An account that can write lets an injection change,
delete or spend without sending anything out. So keep write-capable accounts away
from untrusted input even where no outbound tool is present. The checker does not
flag that pair; it wants `approval_required: true` for such an account.

The three legs, precisely:

- **Sensitive** — a *logged-in* account or a credential with real value.
  Read-only access to public data is not sensitive; a session logged into your
  store admin is.
- **Untrusted** — content whose author you don't control reaches the model's
  context: fetched web pages, inbound messages/email, RSS, tool results that
  echo third-party text. This is the injection channel.
- **Exfil / outward action** — the session can emit: send mail/DM, POST to an
  arbitrary URL, publish, or otherwise move data outside the boundary. A browser
  can do this too: it submits forms and opens any address. The checker counts
  `logged_in_browser` as sensitive and exfil, so with any untrusted input it is
  the trifecta.

## Session roles: trusted vs sandboxed

Resolve the tension between "logged-in browsing" and "reading untrusted input"
by giving them different sessions:

- **Trusted session** (`main`-like): full tools, logged-in browser, may hold a
  sensitive account. Used **only for your own self-initiated tasks** — never
  driven by inbound/untrusted content. Because nothing untrusted steers it, the
  injection leg is absent even though sensitive + exfil are present.
- **Sandboxed session** (`non-main`-like): handles **all** inbound/untrusted
  work — reading web pages, triaging DMs. Stripped of power: no logged-in
  browser, no send, cron/gateway/extra nodes disabled. Because it holds neither
  sensitive access nor an exfil channel, injection has nothing to grab or send.

Some sandbox modes may offer no browser at all; check what yours does. That would
not be an obstacle — it's the correct shape. Logged-in browsing lives in the trusted, self-initiated session;
untrusted reading lives in the powerless sandboxed one. If you ever feel forced
to give the sandboxed session a logged-in browser "for convenience," you are
about to rebuild the trifecta.

## Echelon 1 is human, not technical

The highest-leverage control needs no code: **the agent never logs in as you.**
It gets a dedicated identity — its own email, app-passwords or minimal-scope API
tokens instead of master passwords, read-only where possible, and a low-limit
virtual card (never a real bank card) for anything involving money. Your
primary email, bank, password manager, government, and work accounts simply
never enter the agent's box. List their names in `forbidden_identities` and the
checker fails a session that runs as one of them. It ignores letter case and
nothing else: another spelling, or a name you did not list, passes.

## Human-in-the-loop on the irreversible

Some actions can't be undone: sending a message, moving money, deleting data,
publishing, changing a password/2FA/security setting. These require an explicit
human approval before execution, regardless of how confident the agent is.
Bounded autonomy means the agent can do a great deal on its own *up to* the
irreversible step, then stops for a human. The checker fails a session that
declares one of seven listed actions (`IRREVERSIBLE` in the script) or one of four
accounts that can act by themselves (`WRITE_ACCOUNTS`) without
`approval_required: true`. That is a flag in a file: test the real approval step
yourself.

## Classifying a new capability

When you add a tool, decide its leg before you wire it in:

- Does it expose a logged-in account or a credential with value? → **sensitive**.
  If the account can also pay, delete or change things, add it to `WRITE_ACCOUNTS`
  so it needs approval.
- Can attacker-authored content reach the model through it? → **untrusted**.
- Can it send data out? → **exfil** (and probably **irreversible**, so it needs
  approval too).
- Can it pay, delete or change a security setting? → **irreversible**. In the
  checker these three grant no leg, only the need for approval.
- None of the above (pure local compute, sandboxed code, scratch space) → no
  leg.

Use a capability name the checker doesn't know and it fails the manifest; a
misspelt key is refused as bad input. A tool that you leave out of the manifest it
cannot see.

## The 80/20 to start today (no config framework needed)

Echelons 1 and 2 alone remove most of the risk: give the agent its own
identity, keep bank/primary/master accounts out entirely, use a low-limit
virtual card, and **never mix "reading untrusted content" with "a logged-in
sensitive account" in one session.** Everything else — sandbox modes, approval
gates, allowlists, audit — hardens from there.
