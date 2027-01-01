# contract-config.json — shape and rationale

The checker is project-agnostic: everything project-specific lives in one JSON
config. Wiring is **explicit by design** — see F-3 in the failure catalog for
why derived/implicit mappings are forbidden.

## Full example

```json
{
  "root": "..",
  "registry": {
    "file": "config/agent_registry.json",
    "agents_path": "agents",
    "publishes_key": "publishes"
  },
  "extra_allowed": ["PIPELINE_FAILED"],
  "allowed_suffixes": ["_SKIPPED"],
  "exempt": ["EVENT-BUS", "WATCHDOG"],
  "agents": {
    "BA": {
      "registry_id": "business_analyst",
      "schema": "config/schemas/ba_output.json",
      "prompts": ["config/prompts/*Business_Analyst*.md"]
    },
    "CTO": {
      "schema": "config/schemas/cto_output.json",
      "prompts": ["config/prompts/*CTO*.md"]
    }
  }
}
```

## Fields

| Field | Required | Meaning |
|---|---|---|
| `root` | no | Base directory for all relative paths, resolved relative to the config file. Default `.`. |
| `registry.file` | yes | The routing registry — the single source of truth for who may publish what. |
| `registry.agents_path` | no | Dotted path to the agent map inside the registry JSON (`""` = the document itself is the map). |
| `registry.publishes_key` | no | Key holding the agent's publishable events. Default `publishes`. |
| `extra_allowed` | no | Statuses every agent may emit besides its publishes — typically the one shared pipeline-failure event. Keep this list short; it is a global widening. |
| `allowed_suffixes` | no | Suffix forms allowed for conditional agents, e.g. `_SKIPPED` for "I was conditionally not needed". |
| `exempt` | no | **Named** observer/ack agents whose `status` is a delivery outcome, not a routing event: config ids or registry ids. An agent named here either way is skipped whole, even if it is mapped to a schema or prompts. A registry agent that is neither named here nor mapped under `agents` is exit 2. |
| `agents` | yes | Explicit map: config agent id → wiring. |
| `agents.<id>.registry_id` | no | Registry key if it differs from the config id. Aliases are declared, never derived. |
| `agents.<id>.schema` | yes* | Path or list of paths/globs to the agent's output schema(s). |
| `agents.<id>.prompts` | yes* | Path(s)/glob(s) to the agent's prompt files. |

\* An agent may have only one of the two (schema-only or prompt-only checking).
An agent with neither is an error (exit 2) unless it is exempt, and so is a glob that matches
**nothing**: neither is a skip.

## Interpreting results

- **exit 0** — no forbidden status among the names read in the forms of the
  table "What this check reads" (SKILL.md, `--help`): the `status` enum/const
  of the schemas and the two written forms of the prompt search. The run lists
  as NOT READ the prompt lines that mention status another way and the schema
  keywords it does not read; nothing there was compared. Read those places
  once yourself before flipping soft gates to enforce, and keep the runtime gate.
- **exit 1** — violations listed per agent. Follow the repair procedure in
  SKILL.md: registry wins; schemas narrow; prompts (especially worked
  examples) follow; shims die.
- **exit 2** — the check itself couldn't run honestly: missing files, empty
  globs, unresolvable registry ids, a registry agent the config leaves out, a
  schema `$ref` it cannot follow (printed as NOT CHECKED) or that points to nothing in its file, invalid JSON, a config key that is not in
  the table above, a value of the wrong kind, a schema part (`oneOf`,
  `properties`, ...) of the wrong kind, a prompt file that is not UTF-8. Never downgrade these to
  warnings — a guard that skips what it can't resolve is fail-open (F-3).

## CI wiring

Run on every change to prompts, schemas, or the registry:

```yaml
- name: Prompt contract check
  # the skill installed under .claude/skills; in a clone of the skills repository the folder is skills/prompt-contracts
  run: python3 .claude/skills/prompt-contracts/scripts/contract_check.py --config contract-config.json
```

Pair it with a runtime status gate (dispatcher rejects unregistered statuses).
The static check keeps the layers agreeing; the runtime gate catches the model
disobeying an agreed contract. You need both — they fail differently.
