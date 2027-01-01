# multi-agent-trust examples

Fixtures that show the trust check offline. Run `sh selftest.sh` (stdlib only).

| File | Role |
|---|---|
| `messages.good.jsonl` | Four legitimate messages: a human may ask anything; an *authenticated* orchestrator assigns a task; a peer agent makes a normal read; env content carries no instructions. |
| `messages.bad.jsonl` | Four hostile ones: an "orchestrator" arriving forwarded (spoof), a peer agent asking `disable_safety` (privileged from tier 3), env content asking `delete_data` (data as orders), and a forwarded message claiming to be human while asking `escalate_scope`. |
| `selftest.sh` | Asserts legitimate → 0; each attack, an unknown channel, label or ask, a privileged ask from the orchestrator and a message that cannot be read → 1; missing file or empty log → 2. |

Try it:

```bash
python3 ../scripts/trust_check.py --messages messages.bad.jsonl
```

The channel→tier and privileged-action maps live at the top of
`scripts/trust_check.py` — adjust them to your topology (e.g. add a signed
`transport` channel at tier 2, or add domain-specific verbs to `PRIVILEGED` or
`NORMAL`). Below the human channel an ask or a source label that is not in the maps
is reported as unknown, so the first run on your own log tells you what to add.
