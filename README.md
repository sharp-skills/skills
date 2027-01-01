<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/logo-dark.svg">
    <img src=".github/assets/logo-light.svg" alt="SharpSkills" width="420">
  </picture>
</h1>

An open-source library of AI agent skills following the [Agent Skills](https://agentskills.io) open standard. Built for Claude Code, OpenAI Codex, Gemini CLI, Cursor, and other AI-powered development tools. The self-tests of the scripts run on every pull request that changes a skill.

## Install a Skill

A skill is a folder: most ship `scripts/`, `references/` and `examples/` next to
`SKILL.md`, and do not work without them. From your project's root, clone the
library once outside the project and copy the skill's whole folder:

```bash
git clone --depth 1 https://github.com/sharp-skills/skills ../sharp-skills
```

### Claude Code

```bash
mkdir -p .claude/skills && cp -R ../sharp-skills/skills/tool-call-validator .claude/skills/
```

### OpenAI Codex

```bash
mkdir -p .agents/skills && cp -R ../sharp-skills/skills/tool-call-validator .agents/skills/
```

### Gemini CLI

```bash
mkdir -p .gemini/skills && cp -R ../sharp-skills/skills/tool-call-validator .gemini/skills/
```

### Cursor

```bash
mkdir -p .cursor/skills && cp -R ../sharp-skills/skills/tool-call-validator .cursor/skills/
```

Replace `tool-call-validator` with the skill name you want to install.

Where a command inside a skill starts with `.claude/skills/<name>/scripts/` or
`.../`, put the path of the scripts folder you copied. The scripts need Python 3.9 or later.

## Collections

Some skills are built as a set and tested together:

| Collection | Skills | What it is |
|---|---|---|
| [multi-agent-engineering](bundles/multi-agent-engineering/README.md) | 25 | Building and operating production multi-agent systems. Every skill ships a runnable script, offline fixtures and a self-test; two offline demos run ten of them in sequence. In a clone of this repository, `sh bundles/multi-agent-engineering/bundle_check.sh` runs all self-tests and both demos. |

## Single skills

| Skill | What it does |
|---|---|
| [trademark-screening](skills/trademark-screening/SKILL.md) | Checks whether a brand name or logo is already in use (web, app stores, company registers, domains, trade mark registers), says what could not be checked, and drafts UK, US, EU and Madrid filing packs. A screening, not legal advice. It opens many pages: in our tests one name check cost about $0.16 on Claude Haiku, $0.80 on Sonnet and $1.35 on Opus. |

Install it the same way:

```bash
git clone --depth 1 https://github.com/sharp-skills/skills ../sharp-skills   # unless you have it already
mkdir -p .claude/skills && cp -R ../sharp-skills/skills/trademark-screening .claude/skills/
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md)

## License

Apache-2.0. See [LICENSE](LICENSE).

