# Honest loop for karpathy/autoresearch

Drop-in replacement for the "experiment loop" section of `program.md` in
[karpathy/autoresearch](https://github.com/karpathy/autoresearch). Everything else in
`program.md` (setup, what you may edit, output format) stays as it is.

Why: the original loop keeps a commit when one 5-minute run beats the best run so far. With
seed noise, that keeps changes that do nothing and reports their noise as progress. The open
issue "program.md should require repeated runs per config — baseline luck bias inflates
reported gains" describes the same problem.

## One-time setup (do this before the baseline run)

1. `pip install honest-autoresearch` (or `uv pip install`), no other dependencies.
2. Make the seed configurable in `train.py`: replace `torch.manual_seed(42)` and
   `torch.cuda.manual_seed(42)` with
   ```python
   SEED = int(os.environ.get("SEED", 42))
   torch.manual_seed(SEED)
   torch.cuda.manual_seed(SEED)
   ```
   Commit this as the baseline, and add `prev_train.py` and `start_train.py` to `.gitignore`
   (the gate writes the previous version there so both versions run from the repo directory).
3. Tag the starting point: `git tag honest-start`.

## The experiment loop

LOOP:

1. Edit `train.py` with an idea and `git commit`.
2. Screen (cheap): `SEED=0 uv run train.py > run.log 2>&1` and read `val_bpb`. If it is not
   better than the baseline's seed-0 value, `git reset --hard HEAD~1` and continue. A screen
   pass is NOT a keep.
3. Gate (5 paired seeds):
   ```bash
   hr gate --name "<short description>" \
     --baseline  "git show HEAD~1:train.py > prev_train.py && SEED={seed} uv run prev_train.py" \
     --candidate "SEED={seed} uv run train.py" \
     --seeds 0,1,2,3,4 --regex 'val_bpb:\s+([0-9.]+)' --direction lower --min-effect 0.002
   ```
   Exit code 0 (ACCEPT): keep the commit. Exit code 1 (REJECT): `git reset --hard HEAD~1`.
4. Log the gate result in `results.tsv` with status `keep` or `discard` and the gate's
   improvement and p in the description.

## Before reporting any gain (when the human comes back)

Gate accepts are leads: after many gates some pass by chance (`hr report` prints how many).
Register one confirmatory plan comparing `honest-start` with the final commit on seeds no gate
used, run it once, and report that verdict:

```toml
id = "session-<tag>-final"
question = "Is the final train.py better than the starting one on fresh seeds?"
prediction = "<what the gates suggest>"
metric = "val_bpb"
direction = "lower"
min_effect = 0.002
dev_seeds = []
confirm_seeds = [1000, 1001, 1002, 1003, 1004, 1005]
baseline_cmd = "git show honest-start:train.py > start_train.py && SEED={seed} uv run start_train.py"
candidate_cmd = "SEED={seed} uv run train.py"
metric_regex = 'val_bpb:\s+([0-9.]+)'
files = ["train.py", "prepare.py"]
```

```bash
hr register final.toml && hr run final.toml --phase confirm && hr judge final.toml
hr report --out HONEST_REPORT.md && hr verify
```

Report the verdict from `HONEST_REPORT.md`, including INCONCLUSIVE or NOT_SUPPORTED.
