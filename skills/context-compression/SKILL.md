---
name: context-compression
description: >-
  Configure the context compaction your agent runtime already provides instead of coding your own, and check five settings (on/off, summary model, trigger, size after, protected turns) with a small linter that reads its own JSON format. Use this when long or multi-agent runs overflow the model's context window, when you're choosing which model should summarize old turns, or when compaction is "on" but the agent keeps losing track of things. The safe rule: give the summarizer a context window at least as large as the main model's; where that is not met, history can be lost.
license: Apache-2.0
metadata:
  version: "1.0.1"
---

# Context Compression

Long agent runs — and multi-agent runs especially — outgrow the model's context window. The instinct is to build a `compress(history) -> shorter_history` component and make it swappable. Look first at what your runtime ships: Claude Code, Hermes, OpenClaw and CrewAI compact by themselves, and LangChain has a ready middleware. They do **not** expose the same knobs: Hermes and LangChain let you choose the summary model, the others document no such setting. The table with each runtime's settings and sources is in `references/compaction-config.md`. Plain LangGraph is the exception: there you add the summarizing step to your graph.

What is left is getting a few settings right. The appealing "use a tiny cheap local model to summarize" is the choice to be most careful with.

## Don't build it — configure it

Where compaction is native, the artifact you own is not a compressor but a few settings. `compression_lint.py` checks them, **in this skill's own JSON format only**: it does not read a Hermes, Claude Code or any other runtime's config. You copy the values into `compaction.json` by hand (and keep the copy in step), so its verdict is about that file, not about the running system.

## The safe rule: summarizer window ≥ main model window

To summarize the history, the **summary model has to read it**. If its context window is smaller than the main model's, the history may not fit. What happens then depends on the runtime:

- **Hermes** requires it: the summary model "must have a context window at least as large as the main agent model's"; otherwise the call fails and the middle turns are dropped without a summary ([docs](https://hermes-agent.nousresearch.com/docs/developer-guide/context-compression-and-caching)).
- **Claude Code** will not fall back to a model with a smaller window for compaction, "since summarizing there would cut off part of the conversation first" ([docs](https://code.claude.com/docs/en/model-config)).
- **LangChain's** middleware trims what the summarizer reads to `trim_tokens_to_summarize`, 4,000 tokens by default, so a small window does not fail, but the summary covers only what was left ([docs](https://docs.langchain.com/oss/python/langchain/middleware/built-in)).
- **OpenClaw** compacts with the session's own model ([docs](https://docs.openclaw.ai/concepts/compaction)), and the **CrewAI** page on agents names no summary-model setting ([docs](https://docs.crewai.com/en/concepts/agents)): normally nothing to choose.

This is why an 8K-window model is a poor summarizer for a 400K-window main model. A window **at least as large** as the main model's is never the limit; the linter insists on it, also where less would do (a run that compacts at half of 400K sends at most about 200K). In practice that means the summarizer is another large-window model (a fast, cheap large-context model), or the main model summarizing itself.

Where the runtime lets you choose, a **fast, inexpensive** large-window model can do the summary while the expensive model does the thinking: cost drops and the window rule still holds. Compare its summaries with the main model's before you rely on them. (Cost tiering across models is `cost-budgeting`'s subject; this skill only insists the summarizer clear the window bar.)

## The other three settings

- **`protect_last_n`** — how many of the newest messages are kept as they are. The agent is still working with them. The linter wants a positive integer; 1 passes too.
- **`threshold`** — the fraction of the window that triggers compaction. Fire *before* full (e.g. 0.5), not at the brink, so there's headroom to write the summary.
- **`target_ratio`** — size after compaction, as a share of the window. It must be meaningfully **below** the threshold (e.g. 0.2 vs 0.5). If target ≥ threshold, you compact and are immediately back over the trigger. **Hermes has a key of the same name with another meaning:** the kept tail as a share of the threshold, and with the default `tail_mode: lean` it does not size the tail at all. Do not copy that number here.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/compression_lint.py` | **RUN** | Checks a file in this skill's format: compaction enabled, summarizer window ≥ main (from a catalog you write), at least one message protected, 0 < target < threshold < 1. Needs Python 3.9+. |
| `references/compaction-config.md` | **READ** | What each runtime lets you set, with sources; choosing the summarizer; memory-flush vs compaction; what *not* to compress. |
| `examples/selftest.sh` | **RUN** | Runs the linter on a config that follows the rules and on one that picks a too-small summarizer. |

```bash
# from your project's root; with another agent, put its skills folder in place of .claude/skills
python3 .claude/skills/context-compression/scripts/compression_lint.py --config compaction.json --models models.json
```

## Common pitfalls

- **Building a custom compressor.** If the runtime has one, yours is a maintenance burden. Configure first; code only what is missing.
- **A small-window summarizer.** It may not be able to read the history, and turns are dropped or trimmed instead of summarized.
- **Assuming a model's window instead of looking it up.** The linter takes both windows from `models.json`, which you write: copy them from the provider's page. A model that is not in it is a violation, not a pass.
- **`protect_last_n: 0`.** Compacts the turns the agent is mid-thought on.
- **`target_ratio ≥ threshold`.** Compact, immediately over the threshold, compact again.
- **Compaction disabled on a long-running pipeline.** The run then overflows the window. What you get depends on the runtime: CrewAI, for one, stops with `SystemExit` ([docs](https://docs.crewai.com/en/concepts/agents)). Enable compaction, or run that task on a model whose window fits the whole job.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes (rules followed → 0; too-small summarizer, bad ratios, protect_last_n 0, disabled, unknown model → 1; missing file → 2).
- [ ] The summarizer's context window is ≥ the main model's, with both windows copied from the providers' pages.
- [ ] `protect_last_n` is set and positive.
- [ ] `target_ratio < threshold`, both in (0,1).
- [ ] The values in `compaction.json` match what the runtime is really set to (the linter cannot see that).
- [ ] Compaction is enabled on any run that can exceed the window, and you know which model writes the summary.

## Related skills in this bundle

- `cost-budgeting` — sending summary work to a cheap large-window model is a cost decision; budgets there, the window rule here.
- `event-envelope` — the wire shape of events, which stay out of the history that compaction rewrites.
- `observability-tracing` — log each compaction as an event, and the timeline shows whether one happened before the agent "forgot" something.
- `experience-loop` — distilled learnings are a form of hand-authored compression that survives across runs, complementary to per-run compaction.
