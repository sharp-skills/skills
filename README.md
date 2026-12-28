<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/logo-dark.svg">
    <img src=".github/assets/logo-light.svg" alt="SharpSkills" width="420">
  </picture>
</h1>

An open-source library of AI agent skills following the [Agent Skills](https://agentskills.io) open standard. Built for Claude Code, OpenAI Codex, Gemini CLI, Cursor, and other AI-powered development tools. Automatically tested before publish.

## Install a Skill

### Claude Code

```bash
curl -sL --create-dirs https://raw.githubusercontent.com/sharp-skills/skills/main/skills/tool-call-validator/SKILL.md \
  -o .claude/skills/tool-call-validator/SKILL.md
```

### OpenAI Codex

```bash
curl -sL --create-dirs https://raw.githubusercontent.com/sharp-skills/skills/main/skills/tool-call-validator/SKILL.md \
  -o .agents/skills/tool-call-validator/SKILL.md
```

### Gemini CLI

```bash
curl -sL --create-dirs https://raw.githubusercontent.com/sharp-skills/skills/main/skills/tool-call-validator/SKILL.md \
  -o .gemini/skills/tool-call-validator/SKILL.md
```

### Cursor

```bash
curl -sL --create-dirs https://raw.githubusercontent.com/sharp-skills/skills/main/skills/tool-call-validator/SKILL.md \
  -o .cursor/skills/tool-call-validator/SKILL.md
```

Replace `tool-call-validator` with the skill name you want to install.

Skills that ship with `scripts/`, `references/` or `examples/` (see the lists
below) need the whole folder, not just `SKILL.md` — clone the repo and copy
`skills/<name>/` into your agent's skills directory.

## Collections

Some skills are built as a set and audited together:

| Collection | Skills | What it is |
|---|---|---|
| [multi-agent-engineering](bundles/multi-agent-engineering/README.md) | 25 | Building and operating production multi-agent systems. Every skill ships a runnable checker, offline fixtures and a self-test; two end-to-end demos wire them together. `sh bundles/multi-agent-engineering/bundle_check.sh` audits the whole set. |

## Single skills

| Skill | What it does |
|---|---|
| [trademark-screening](skills/trademark-screening/SKILL.md) | Checks whether a brand name or logo is already in use (web, app stores, company registers, domains, trade mark registers), says what could not be checked, and prepares UK, US, EU and Madrid filing packs. A screening, not legal advice. It opens many pages: in our tests one name check cost about $0.17 on Claude Haiku, $0.79 on Sonnet and $1.39 on Opus. |

It needs the whole folder:

```bash
git clone --depth 1 https://github.com/sharp-skills/skills sharp-skills
mkdir -p .claude/skills && cp -R sharp-skills/skills/trademark-screening .claude/skills/
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md)

## License

Apache-2.0. See [LICENSE](LICENSE).

