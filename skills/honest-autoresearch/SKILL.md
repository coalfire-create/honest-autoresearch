---
name: honest-autoresearch
description: Use whenever you run experiments, benchmarks, ablations or an autoresearch-style keep-if-better loop and will report that something "improved". Seals the plan before any result exists, judges only on fresh confirm seeds, gates loop decisions on multiple seeds, keeps every failure in a hash-chained ledger. Triggers - "run experiments", "autoresearch", "did this improve", "ablation", "benchmark this change", "is this better", "A/B test the model".
---

# Honest autoresearch

You are about to produce a claim of the form "change X improves metric Y". Agents that run
many experiments and keep whatever scored best on one run report gains that are mostly seed
noise (see `examples/noise_demo.py`: with 100 useless changes a keep-if-better loop reports a
~1% gain that does not exist). This skill makes that impossible to do by accident.

The tool is the `hr` CLI (`pip install honest-autoresearch`, or `python -m honest_research`
from this repository). It has no dependencies.

## Rules (non-negotiable)

1. **Seal before you look.** Write `plan.toml` (`hr init` gives a template) with the question,
   your prediction, the metric, its direction, the smallest improvement worth acting on
   (`min_effect`), dev seeds and confirm seeds, and the files that must not change. Run
   `hr register plan.toml` BEFORE any confirm run. Results produced before registration do not count.
2. **Confirm seeds are for judging only.** Develop, debug and tune on `dev_seeds`. Run
   `hr run plan.toml --phase confirm` once, then `hr judge plan.toml`. Never use a confirm
   result to choose anything, and never re-run confirm seeds hoping for a better number
   (re-runs are recorded and ignored; the first run counts).
3. **One run is not evidence.** Never keep or report a change on a single run. In a loop, use
   `hr gate` (>= 5 paired seeds by default). A gate ACCEPT is a lead, not a result: after a
   session of gates, register a plan that compares the final code with the starting code on
   fresh confirm seeds, and report only that verdict.
4. **Report the verdict as written.** SUPPORTED, NOT_SUPPORTED and INCONCLUSIVE are all
   results. Quote the improvement with its 95% CI and p, the number of confirm seeds, and the
   number of gates you ran. Do not round INCONCLUSIVE up to "promising".
5. **Deviations are amendments, not edits.** If the plan must change, run
   `hr register plan.toml --amend --reason "..."`. The report marks amendments, and marks them
   POST-HOC if they came after a verdict. Never edit `.honest/ledger.jsonl` or the run logs;
   `hr verify` detects it.
6. **Finish with `hr report`** and include its table (failures included) in your summary to
   the user. Run `hr verify` first; if the chain is broken, say so.

## Workflow

```bash
hr init                                   # writes plan.toml; edit it
hr register plan.toml                     # freezes plan + listed files
hr run plan.toml --phase dev              # iterate freely here
hr run plan.toml --phase confirm          # once
hr judge plan.toml                        # verdict from confirm seeds, re-parsed from raw logs
hr report && hr verify
```

Inside a keep-if-better loop (e.g. karpathy/autoresearch):

```bash
hr gate --name "exp-17 wider mlp" \
  --baseline  "git show HEAD~1:train.py > prev_train.py && SEED={seed} uv run prev_train.py" \
  --candidate "SEED={seed} uv run train.py" \
  --seeds 0,1,2,3,4 --regex 'val_bpb:\s+([0-9.]+)' --direction lower --min-effect 0.002
# exit code 0 = ACCEPT (keep the commit), 1 = REJECT (git reset)
```

Cost: a gate is ~10 training runs instead of 1. To save compute, screen with one run first and
gate only candidates whose single run beats the baseline; never keep a change on the screen alone.

## What to tell the user

- the verdict per plan, with improvement, 95% CI, p and seeds
- how many gates ran and how many were accepted, and how many accepts chance alone would give
- every NOT_SUPPORTED and INCONCLUSIVE plan, not only the wins
- any amendment, re-run or broken chain the report shows
