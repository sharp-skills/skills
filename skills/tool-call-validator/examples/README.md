# tool-call-validator examples

Fixtures that prove the pre-flight check offline. Run `sh selftest.sh` (stdlib only).

| File | Role |
|---|---|
| `tools.json` | The allowed tools: `bash` (with a list of destructive patterns: `rm` as a command, `drop table`, `truncate`, `mkfs`, `> /dev/sd`), `write_file` (always destructive), `read_file`, `http_get`. |
| `calls.good.jsonl` | Five calls with no violation, in order — a read, a build, an *approved* `rm -rf dist`, an approved write, a health check. No repeats. |
| `calls.bad.jsonl` | One fault per line: placeholder `<path-to-config>`, unapproved `rm -rf node_modules`, the same `rm -rf` repeated (redundant), a `write_file` missing `content`, and a hallucinated `delete_database` tool. |
| `cases.json`, `selftest.sh` | Every call the self-test makes, with its files and expected result: no violation → 0; each row of the table "What this check reads" in `SKILL.md` → 1 (also `rm -fr`, `rm -r -f`, a command given in parts or nested); the forms named there as not read → 0; `npm`, `firmware`, `docker run --rm` → 0; a missing or misspelt schema, a call line that is not JSON or has `args`/`approved` of the wrong kind → 2. |

Try it:

```bash
python3 ../scripts/tool_call_check.py --schema tools.json --calls calls.bad.jsonl
```

Add your own tools and destructive verbs to `tools.json`. The patterns are tried
on each text in a call's arguments, so a `bash` call needs approval once its
`command` runs `rm`. They catch the forms listed and nothing else: for a tool
where one miss is costly, set `"destructive": true` instead, or sandbox it.
