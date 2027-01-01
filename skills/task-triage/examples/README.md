# Examples — task-triage

Run the self-test (no network, stdlib only):

```bash
sh selftest.sh
```

| Case | Goal | Expected |
|---|---|---|
| Short route | "write a blog post…" | template `content`, 3 agents, a terminal event reachable; `not_decided` names the closer's other event |
| Force rule | "add a billing endpoint with stripe" | `legal` in `forced` regardless of template |
| Safe default | unrecognized goal | template `full`, whole crew, a `note` |
| Whole words | "postgres api endpoint" | template `feature` (`post` is not a word here) |
| Several templates | "write a blog post about the new api" | template `full`, a `note` naming `content` and `feature` |
| Agent that cannot start | a registry where `legal` hears only the planner, on the content route | exit 2: `legal` can never start |
| Bilingual guard | «оплата картой и персональные данные» | `legal` forced from Russian vocabulary |
| Anti-stall | `triage-config.stall.json` (content route without its closer) | exit 2: no terminal reachable |
| Fail-soft | `--llm-cmd /nonexistent-classifier` | exit 0, `source: rules` |
| Fail-soft, malformed answer | `fake_classifier_malformed.py` (`extra_groups` is a number) | exit 0, `source: rules`, a `note` with the reason |
| Force rule on a short route | "Write a blog post about payments" | content route, `legal` in `forced` |

Every call of the self-test is listed in `cases.json`, with the files it reads and the result expected.

`registry.json` uses the same shape as the `registry-ssot` examples — one
registry format across the bundle.
