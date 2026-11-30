"""How much does a keep-if-better agent loop overstate its gains? A 30-second simulation, no GPU.

An autoresearch-style loop proposes 100 code changes. Each change is evaluated by one training
run and kept if the measured loss beats the best loss seen so far. Run-to-run noise (seed
variance) is the only thing that differs between runs of the same code.

Two worlds:
  null world   none of the 100 changes does anything
  mixed world  5 of the 100 changes truly lower the loss by 0.006 each (1.5 noise SDs)

Two loops:
  naive        1 run per change, keep if it beats the best single run so far (the common recipe)
  honest       `hr gate`: 4 seeds for the change vs 4 for the current code, keep only if a permutation
               test gives p < 0.05 and the mean gain >= min_effect; then the final model is compared
               with the starting model on 8 FRESH seeds that no decision ever looked at

What each loop reports vs what is true is printed as a table.
Usage: python examples/noise_demo.py [--trials 200] [--plot docs/demo.png]
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from honest_research.stats import improvement, judge, mean, permutation_p  # noqa: E402

L0, SIGMA, N_EDITS, REAL_EFFECT, MIN_EFFECT = 1.000, 0.004, 100, 0.006, 0.002


def world(kind: str, rng: random.Random) -> list[float]:
    effects = [0.0] * N_EDITS
    if kind == "mixed":
        for i in rng.sample(range(N_EDITS), 5):
            effects[i] = REAL_EFFECT
    return effects


def naive(effects, rng):
    true = L0
    best = true + rng.gauss(0, SIGMA)
    start_measured = best
    kept = []
    for i, e in enumerate(effects):
        m = (true - e) + rng.gauss(0, SIGMA)
        if m < best:
            best, true = m, true - e
            kept.append(i)
    return {"reported": start_measured - best, "true": L0 - true, "kept": len(kept),
            "false_keeps": sum(effects[i] == 0 for i in kept), "runs": 1 + len(effects)}


def honest(effects, rng, seeds=4, confirm=8):
    true = L0
    base = [true + rng.gauss(0, SIGMA) for _ in range(seeds)]
    runs, kept = seeds, []
    for i, e in enumerate(effects):
        cand = [(true - e) + rng.gauss(0, SIGMA) for _ in range(seeds)]
        runs += seeds
        if permutation_p(base, cand, "lower") < 0.05 and improvement(base, cand, "lower") >= MIN_EFFECT:
            true -= e
            kept.append(i)
            base = [true + rng.gauss(0, SIGMA) for _ in range(seeds)]   # re-measure the new current code
            runs += seeds
    start = [L0 + rng.gauss(0, SIGMA) for _ in range(confirm)]
    final = [true + rng.gauss(0, SIGMA) for _ in range(confirm)]
    runs += 2 * confirm
    v = judge(start, final, "lower", MIN_EFFECT)
    return {"reported": v.improvement, "true": L0 - true, "kept": len(kept), "runs": runs,
            "false_keeps": sum(effects[i] == 0 for i in kept), "verdict": v.verdict,
            "ci": (v.ci_low, v.ci_high)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--plot", default=None)
    args = ap.parse_args()
    rows, per = [], {}
    for kind in ("null", "mixed"):
        rng = random.Random(7)
        N, H = [], []
        for _ in range(args.trials):
            eff = world(kind, rng)
            N.append(naive(eff, rng))
            H.append(honest(eff, rng))
        per[kind] = (N, H)
        for name, R in (("naive (1 run, keep if better)", N), ("honest (hr gate + fresh confirm)", H)):
            pct = lambda x: f"{100 * x / L0:.2f}%"  # noqa: E731
            extra = ""
            if name.startswith("honest"):
                sup = sum(r["verdict"] == "SUPPORTED" for r in R) / len(R)
                extra = f"{100 * sup:.0f}% of trials"
            rows.append((kind, name, pct(mean([r["reported"] for r in R])), pct(mean([r["true"] for r in R])),
                         f"{mean([r['kept'] for r in R]):.1f}", f"{mean([r['false_keeps'] for r in R]):.1f}",
                         f"{mean([r['runs'] for r in R]):.0f}", extra))
    print(f"\n{args.trials} simulated agent sessions per world; 100 proposed changes each; seed noise SD = {SIGMA}\n")
    print("| world | loop | reported gain | true gain | changes kept | kept but useless | training runs | final gain confirmed (SUPPORTED) |")
    print("|---|---|---|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(r) + " |")
    if args.plot:
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
        except ImportError:
            print("matplotlib not installed; skipping plot")
            return
        fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), sharey=True)
        for ax, kind in zip(axes, ("null", "mixed")):
            N, H = per[kind]
            data = [[100 * r["reported"] for r in N], [100 * r["true"] for r in N],
                    [100 * r["reported"] for r in H], [100 * r["true"] for r in H]]
            ax.boxplot(data, showfliers=False)
            ax.set_xticks([1, 2, 3, 4], ["naive\nreported", "naive\ntrue", "honest\nreported", "honest\ntrue"])
            ax.axhline(0, color="#999", lw=1)
            ax.set_title("no change helps" if kind == "null" else "5 of 100 changes help")
        axes[0].set_ylabel("loss reduction (%)")
        fig.suptitle("What a keep-if-better agent loop reports vs what is true")
        fig.tight_layout()
        Path(args.plot).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.plot, dpi=150)
        print(f"saved {args.plot}")


if __name__ == "__main__":
    main()
