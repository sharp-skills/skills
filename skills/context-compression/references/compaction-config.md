# Compaction config notes

Loaded on demand. What each runtime lets you set, how to choose the summary
model where you can, and what to keep out of the compressor entirely.

## Native, not hand-rolled

Many agent runtimes summarize older turns when the context fills up, and carry on.
What you can set differs a lot. Official documentation, read 2027-01-01:

| Runtime | On by default | Trigger | Summary model | Kept recent part |
|---|---|---|---|---|
| [Claude Code](https://code.claude.com/docs/en/settings-reference) | yes (`autoCompactEnabled`) | `autoCompactWindow`, in tokens | no such setting listed | no such setting listed; `/compact <focus>` guides the summary |
| [Hermes](https://hermes-agent.nousresearch.com/docs/developer-guide/context-compression-and-caching) | yes (`compression.enabled`) | `threshold`, default 0.50 of the window, raised to at least 0.75 for windows below 512K | `auxiliary.compression.model` | `protect_last_n`, default 20, and a tail sized by `tail_mode` |
| [OpenClaw](https://docs.openclaw.ai/concepts/compaction) | yes (`compaction.enabled`) | 85% of the window, or the window minus the reply reserve if smaller | the session's own model; fallback models if it fails, a utility model in one idle case | `keepRecentTokens`, default 20000 |
| [CrewAI](https://docs.crewai.com/en/concepts/agents) | yes (`respect_context_window`) | a request larger than 85% of the model's listed window | no such setting on that page | no such setting on that page |
| [LangChain `SummarizationMiddleware`](https://docs.langchain.com/oss/python/langchain/middleware/built-in) | no: you add it, and without `trigger` it does not run by itself | `trigger`: fraction, tokens or messages | `model`, required | `keep`, default 20 messages |
| [LangGraph](https://docs.langchain.com/oss/python/langgraph/add-memory) | no: you add a summarizing node, your own or LangMem's `SummarizationNode` | yours | yours | yours |

These products change quickly: open the linked page before you rely on a row.

So first look at what your runtime offers, and set that. The linter in this skill
reads none of these formats. It checks a small JSON file of its own, into which you
copy or work out the values: useful as a reminder of the rules, not as proof of how
the runtime is configured.

## Choosing the summary model

Only where the runtime lets you choose (Hermes, LangChain, LangGraph above).

- **Window ≥ main model.** The safe rule. Hermes states it as a requirement: with
  a smaller window the call can fail and the middle turns are dropped without a
  summary. Its page also says that a smaller summary model can lower the trigger,
  so compaction then starts earlier. LangChain's middleware does not fail, because
  it trims the input to `trim_tokens_to_summarize` (default 4,000 tokens): raise
  that, or the summary covers only a small part.
- **Named.** Name the summary model explicitly, so you know what it costs and how
  large its window is. In Hermes, unset means auto-detect.
- **Cheap can be fine.** A fast, inexpensive *large-window* model clears the
  window bar at a lower price. A summary can still lose details: compare a few with
  the main model's own before you settle. Two common shapes: (a) a fast large-context
  hosted model as the summarizer, main model does the reasoning; (b) the main
  model summarizes itself — always window-safe, simplest, but you pay main-model
  rates for the rewrite.

A small local model for a large-window main model fails the window rule.

## The three numeric settings (as this skill's linter means them)

- **`threshold`** (fraction of window that triggers compaction): fire with
  headroom, not at the brink. Defaults differ: 0.5 in Hermes (0.75 for windows
  below 512K), 85% in OpenClaw.
- **`target_ratio`** (size after compaction, as a share of the window): must sit well below the
  threshold. If you trigger at 0.5 and only compress to 0.5, the next turn is
  over threshold again — you compact every turn (thrash), burning summary calls.
  The linter checks only that it is below the threshold: 0.98 against 0.99 passes.
  Hermes uses the same name for something else (the kept tail as a share of the
  threshold, `tail_mode: legacy` only), so its value does not belong here.
- **`protect_last_n`** (recent turns never compacted): the agent is actively
  reasoning over the tail of the conversation. Compact those and you remove its
  working memory mid-task. Keep a generous number of recent turns verbatim; the linter
  accepts any positive number.

## Compaction vs memory-flush vs distilled learnings

Three different time horizons, don't conflate them:

- **Compaction** — within one run, shrink old turns to fit the window. Lossy,
  automatic, ephemeral.
- **Memory-flush** — persist selected facts to durable memory so they survive
  the run. OpenClaw does this before compaction, with its own settings
  (`memoryFlush`); use it, or write such notes yourself, for things that must
  outlive compaction.
- **Distilled learnings** — hand-curated lessons folded back into prompts and
  templates across runs. That's `experience-loop`, not compaction: it's how a
  system "compresses" experience permanently, where per-run compaction only
  buys window space for the current run.

## What not to let compaction touch

- **The task/goal statement and active contract** — keep these where your
  runtime reloads them (in Claude Code the project-root CLAUDE.md comes back after
  compaction); a summarizer that paraphrases the spec changes the job.
- **Structured state the pipeline routes on** — statuses and envelopes live on
  the bus and in traces, not in the chat history the summarizer rewrites; keep
  them out of the compressible transcript so a summary can't mangle a routing
  decision.
- **The freshest turns** — `protect_last_n` exists exactly for this.

The rule of thumb: compaction is allowed to blur *narrative history*, never
*load-bearing state*.
