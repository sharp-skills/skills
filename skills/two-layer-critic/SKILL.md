---
name: two-layer-critic
description: Structure adversarial review in a multi-agent pipeline as two tiers — a cheap model reviewing broadly on routine runs, a premium model reserved for high-stakes runs — with findings capped and structured so review output stays actionable instead of becoming noise. Use this when review costs rival production costs, when the strongest model reviews trivia while its quota starves real gates, when review output is a wall of prose nobody acts on, or when the reviewer's findings never feed back into agent improvement.
license: Apache-2.0
metadata:
  version: "1.0.1"
---

# Two-Layer Adversarial Critic

Review is the easiest place to overspend and the easiest place to under-deliver — often simultaneously. The failure pattern: the strongest available model reviews everything (burning its quota on routine runs), produces ten-paragraph essays per artifact (which downstream agents skim and ignore), and its insights evaporate at session end. The fix is economic and structural at once: **two tiers by stakes, findings capped and structured, and a feedback loop into agent experience.**

In the source system the critic reviews design-stage outputs with a cheap-tier model on routine runs; the premium tier engages only when the run is declared high-stakes. Findings are capped at three, each structured; the verdict is pass/fail. Review cost stopped competing with production cost, and — the surprising part — capped review got *more* actionable, not less.

## Use this when

- Review spend rivals or exceeds production spend (see `cost-budgeting`'s tier table).
- The premium model's quota disappears into routine reviews while genuinely high-stakes runs queue.
- Review output is prose walls; authors respond to none of it and resent all of it.
- The same finding recurs across reviews because nothing retains it.

Do not confuse this with cross-model verification (`cross-model-verification`): the critic is *adversarial judgment within the family* ("attack this design"); cross-model is *independent mechanical verification* ("is this complete?"). A mature pipeline runs both — they look for different failures.

## The four rules

1. **Tier by declared stakes, not by artifact.** The run's mode (FAST / STANDARD / DEEP in the shipped policy; DEEP is high-stakes) is set once, upstream, by the orchestrating authority — and the critic's tier follows it. Deciding tier per-artifact re-litigates the question every time and always drifts expensive. On explicitly fast-tracked runs the critic doesn't run at all: a fast track with mandatory review is not a fast track.
2. **Cap findings — three is the number.** An adversarial reviewer told "find everything" pads with trivia to look thorough. Told "you get three findings", it spends them on what matters. The cap converts review from coverage theater into forced prioritization. (In the source system authors acted on three.)
3. **Findings are structured or they didn't happen.** Each finding: severity, location, claim, and what-would-fix-it. The verdict: pass or fail, nothing in between. Structured findings can be counted, routed, and retired; prose can only be read once.
4. **Findings feed the loop.** Review findings are the highest-grade learning input the system produces — a domain expert already prioritized them. Recurring finding categories per agent flow into that agent's experience record (see `experience-loop`) and eventually graduate into prompt/contract fixes. A critic without this loop re-discovers the same defect monthly, at premium rates.

## Run vs read

| Resource | Action | Why |
|---|---|---|
| `scripts/critic_policy.py` | **RUN** | Prints the tier for a run mode (or `skip`), and checks a review file against the policy (cap, required fields present, severity, verdict). It calls no model and stops none: your pipeline must act on the answer. Needs Python 3.9+. |
| `references/policy-design.md` | **READ** | Why caps work, tier-routing rationale, the review→learning pipeline, escalation between layers. |
| `examples/selftest.sh` | **RUN** | Proves routing and output validation on shipped fixtures. |

```bash
# from your project's root; with another agent, put its skills folder in place of .claude/skills
# which tier reviews this run?
python3 .claude/skills/two-layer-critic/scripts/critic_policy.py route --mode STANDARD --policy critic-policy.json

# does this review have the policy's form? (checks presence, not quality)
python3 .claude/skills/two-layer-critic/scripts/critic_policy.py validate review-output.json --policy critic-policy.json
```

`critic-policy.json` is your own copy of `examples/critic-policy.json`; without `--policy` the same values apply. Any non-empty value counts as a filled field, blanks included, and a PASS that lists a HIGH finding is accepted.

## Common pitfalls

- **Premium as the review default.** The premium tier is a budget line, not a quality baseline; rule 1 exists because "just this once" compounds into the default.
- **Uncapped findings.** Ten findings = zero priorities. The cap is the feature.
- **Score creep.** A critic that emits 0–100 scores invites negotiation; pass/fail with three named reasons invites fixes.
- **Reviewing on the fast track.** If the org declared the run urgent, mandatory review contradicts the declaration — remove the review or the declaration.
- **Findings that die in the review.** Rule 4; without the loop you are renting the same insight repeatedly.
- **Letting the critic edit.** Same boundary as verification: the critic names defects; the author fixes them. A critic that rewrites is a second author with veto power.

## Verification checklist

- [ ] `sh examples/selftest.sh` passes (routing per mode, cap enforced, structure enforced, verdict enforced).
- [ ] Premium-tier reviews appear only on runs declared high-stakes (log the mode and tier in the trace's `meta`; `observability-tracing` has no field of its own for them).
- [ ] Review outputs in production validate against the policy (wire `validate` into the pipeline).
- [ ] At least one prompt/contract change traces back to a recurring finding category.
- [ ] The fast track demonstrably skips the critic.

## Related skills in this bundle

- `cross-model-verification` — the independent-verification sibling; run both, they look for different failures.
- `experience-loop` — where findings go to compound; the critic is its richest feeder.
- `cost-budgeting` — the tier table this policy implements for the review column.
- `eval-harness` — structural scoring downstream of review; a failed review should correlate with eval flags, and disagreement between them is a calibration finding.
