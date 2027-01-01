# Examples — status-gates

Run the self-test (no network, stdlib only):

```bash
sh selftest.sh
```

| Case | Input | Expected |
|---|---|---|
| Published status is allowed | `business_analyst` + `BA_COMPLETE` | exit 0 |
| Invented status | `business_analyst` + `SUCCESS` | exit 2, message lists the allowed names and suffixes |
| Skip form | `cto` + `CTO_SKIPPED` | exit 0 |
| Shared failure terminal | `cto` + `PIPELINE_FAILED` | exit 0 |
| Named observer | `event_bus` + `DELIVERED` | exit 0 (exempt) |
| Unknown agent | `stranger` + anything | exit 0 (fail-open — registration is another check's job) |
| No status emitted | `business_analyst`, no `--status` | exit 0 |

Exit 2 also means bad input (missing or malformed file); then the message starts
with `ERROR:`.

`gate-config.json` uses three keys that mean the same in the `prompt-contracts`
config. The two files are not interchangeable; keep the three values equal by hand.
