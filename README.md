# honest-autoresearch

[![tests](https://github.com/coalfire-create/honest-autoresearch/actions/workflows/test.yml/badge.svg)](https://github.com/coalfire-create/honest-autoresearch/actions/workflows/test.yml) ![python](https://img.shields.io/badge/python-3.11%2B-blue) ![deps](https://img.shields.io/badge/dependencies-0-brightgreen) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

**Your research agent ran 100 experiments overnight and reports a 1% gain. How much of it is real?**

AI agents now run experiment loops on their own ([karpathy/autoresearch](https://github.com/karpathy/autoresearch)
and its many descendants). The standard loop is: change the code, train once, keep the change if the
number beat the best number so far. With ordinary seed noise, that loop keeps changes that do nothing and
reports their noise as progress.

`honest-autoresearch` is a small tool and agent skill that makes an agent's claims checkable:

- **Seal the plan before any result exists.** Question, prediction, metric, smallest effect worth acting on,
  and the code files are hashed into an append-only, hash-chained ledger. Change the code afterwards and
  runs are refused.
- **Judge on fresh seeds only.** Dev seeds are for tinkering. Confirm seeds are run once and judged once;
  re-runs are recorded and ignored, so "try again until it works" stops working.
- **Gate loop decisions on several paired seeds,** and count how many gates you ran, so the report says how
  many "wins" chance alone would give.
- **Keep every failure.** `hr report` lists SUPPORTED, NOT_SUPPORTED and INCONCLUSIVE plans together, marks
  amendments (and POST-HOC ones), and `hr verify` detects edited logs or ledger entries.

No dependencies. Python 3.11+. Works with any command that prints a number.

![honest-autoresearch demo](docs/demo.gif)

## The problem in one table

`python examples/noise_demo.py` simulates 200 overnight sessions of 100 proposed changes each
(seed noise SD 0.4% of the loss):

| world | loop | reported gain | true gain | changes kept | kept but useless | training runs |
|---|---|---|---|---|---|---|
| no change helps | naive (1 run, keep if better) | **0.98%** | 0.00% | 4.2 | 4.2 | 101 |
| no change helps | honest (`hr gate` + fresh confirm) | -0.01% | 0.00% | 1.0 | 1.0 | 424 |
| 5 of 100 help | naive | **1.93%** | 1.04% | 7.7 | 5.9 | 101 |
| 5 of 100 help | honest | 1.15% | 1.13% | 2.8 | 0.9 | 431 |

![reported vs true gains](docs/demo.png)

The naive loop reports about 1% of progress that does not exist, and roughly doubles real progress.
The honest loop's report matches the truth, at about 4x the compute (and it misses some real but small
changes; more seeds would find them). In the no-effect world, its final confirmation still declares a
gain in 6% of sessions, which is the 5% error rate it was set to.

## Quick start

```bash
pip install git+https://github.com/coalfire-create/honest-autoresearch
cd your-project
hr init                                  # writes plan.toml - edit it
hr register plan.toml                    # seal it
hr run plan.toml --phase dev             # iterate freely
hr run plan.toml --phase confirm         # once
hr judge plan.toml                       # verdict
hr report && hr verify
```

A plan:

```toml
id = "warmup-2x"
question = "Does doubling the LR warmup lower validation loss?"
prediction = "A small gain; zero would not surprise me."
metric = "val_loss"
direction = "lower"
min_effect = 0.002                         # smallest improvement you would act on
alpha = 0.05
paired = true                              # same seed in both arms, compared seed by seed
dev_seeds = [0, 1]
confirm_seeds = [100, 101, 102, 103, 104, 105]
baseline_cmd = "python train.py --seed {seed}"
candidate_cmd = "python train.py --seed {seed} --warmup 2"
metric_regex = 'val_loss:\s*([-0-9.eE]+)'  # last match in the output is the metric
files = ["train.py"]                       # frozen at registration
```

What the toy example in `examples/toy_project` prints:

```
warmup-2x: NOT_SUPPORTED
  val_loss baseline 1.0031 ± 0.0033   candidate 1.0021 ± 0.0033   (n=6/6 confirm seeds)
  improvement +0.001  95% CI [+0.001, +0.001]  p=0.0156  (CI upper bound 0.001 < min_effect 0.002)
```

The effect is real (p = 0.016) and too small to matter by the bar set in advance, so it is not a win.

### In an agent loop

```bash
hr gate --name "exp-17 wider mlp" \
  --baseline  "git show HEAD~1:train.py > prev_train.py && SEED={seed} uv run prev_train.py" \
  --candidate "SEED={seed} uv run train.py" \
  --seeds 0,1,2,3,4 --regex 'val_bpb:\s+([0-9.]+)' --direction lower --min-effect 0.002
# exit 0 = ACCEPT (keep), exit 1 = REJECT (revert)
```

For karpathy/autoresearch, [`integrations/autoresearch/program_honest.md`](integrations/autoresearch/program_honest.md)
replaces the experiment-loop section of `program.md`: a cheap one-run screen, a 5-seed gate, and one sealed
confirmation of the final code against the start on seeds no gate used.

### As a Claude Code plugin or skill

```
/plugin install honest-autoresearch --marketplace coalfire-create/honest-autoresearch
```

This adds the skill and a `/honest-report` command. For Codex or other agents, copy
`skills/honest-autoresearch/` into the agent's skills folder. The skill tells
the agent to seal before looking, never keep a change on one run, and report every verdict including
failures.

## How judging works

- **Paired** (default, same seeds in both arms): exact one-sided sign-flip test on per-seed differences,
  bootstrap CI of the mean difference. Needs at least 5 seeds to be able to reach p < 0.05 at all.
- **Unpaired:** exact one-sided permutation test on the two groups, bootstrap CI. Needs at least 4 per arm.
- **Verdict:** SUPPORTED if p < alpha and the mean improvement >= `min_effect`; INCONCLUSIVE if not, but the
  CI still includes `min_effect` (add seeds); NOT_SUPPORTED if the CI rules `min_effect` out.
- The metric is re-parsed from the saved raw log at judging time, and the log's hash must match the one
  recorded at run time.

## What it does not do

- The ledger is tamper-evident, not tamper-proof. Anyone who controls the machine can rewrite history
  from scratch. Push `.honest/` to a public remote (or anchor it with OpenTimestamps) if you need a
  timestamp other people can trust.
- It cannot stop an agent from measuring the wrong thing, leaking test data into training, or choosing a
  convenient metric. It only stops it from choosing after seeing the results.
- Seeds are not the only source of variance (data order, hardware non-determinism). The tests treat runs
  as exchangeable; if they are not, use more seeds.

## Where this comes from

I used this protocol (hashed plans before each run, a run queue that refused edited scripts, dev/confirm
seed splits, independent re-analysis, and reporting every failed hypothesis) for my preprint
[Merge to Read, Route to Speak](https://doi.org/10.5281/zenodo.24654686). Of its pre-registered hypotheses,
several failed and are reported as failures, and one result I first read as significant was p = 0.063 after
the registered multiple-comparison correction. This repository packages that discipline so an agent
follows it by default.

## Related

[didit](https://github.com/coalfire-create/didit): the same question for coding agents. Your agent says
"Fixed!"; how often was it? Audits your local Claude Code and Codex transcripts.

[isitnoise](https://github.com/coalfire-create/isitnoise): the same question for model launches. Is that benchmark lead real, or one question of luck?

## 한국어 요약

AI 에이전트가 밤새 실험을 100번 돌리고 "1% 개선"이라고 보고하면, 그중 상당수는 시드 운이에요.
이 도구는 실험 전에 계획을 해시로 봉인하고, 처음 보는 시드로만 판정하고, 여러 시드로 비교한 뒤
실패까지 전부 기록해요. 시뮬레이션에서 기존 방식은 효과가 0인데도 0.98% 개선을 보고했고,
이 도구는 −0.01%로 정확히 보고했어요.

## License

MIT. Author: Jeonghan Lee ([ORCID 0009-0002-3455-4776](https://orcid.org/0009-0002-3455-4776)).
