"""Small, dependency-free statistics for seed-level comparisons.

Everything works on per-seed metric values (one number per run). Improvement is always
expressed so that positive = candidate is better, whatever the metric's direction.
"""
from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass, asdict


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def sd(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def improvement(baseline: list[float], candidate: list[float], direction: str) -> float:
    """Mean improvement of candidate over baseline; positive means better."""
    if direction not in ("lower", "higher"):
        raise ValueError("direction must be 'lower' or 'higher'")
    d = mean(candidate) - mean(baseline)
    return -d if direction == "lower" else d


def permutation_p(baseline: list[float], candidate: list[float], direction: str,
                  max_exact: int = 20000, n_iter: int = 20000, seed: int = 0) -> float:
    """One-sided p-value for 'candidate is better than baseline' under exchangeability.

    Exact enumeration of all relabelings when there are at most `max_exact` of them,
    otherwise a Monte Carlo estimate with the observed labeling counted (never returns 0).
    """
    obs = improvement(baseline, candidate, direction)
    pooled = list(baseline) + list(candidate)
    n, k = len(pooled), len(candidate)
    total = math.comb(n, k)
    hits = 0
    if total <= max_exact:
        for idx in itertools.combinations(range(n), k):
            s = set(idx)
            c = [pooled[i] for i in idx]
            b = [pooled[i] for i in range(n) if i not in s]
            if improvement(b, c, direction) >= obs - 1e-12:
                hits += 1
        return hits / total
    rng = random.Random(seed)
    for _ in range(n_iter):
        rng.shuffle(pooled)
        if improvement(pooled[k:], pooled[:k], direction) >= obs - 1e-12:
            hits += 1
    return (hits + 1) / (n_iter + 1)


def bootstrap_ci(baseline: list[float], candidate: list[float], direction: str,
                 iters: int = 10000, seed: int = 0, level: float = 0.95) -> tuple[float, float]:
    """Percentile bootstrap interval of the improvement (resampling seeds within each arm)."""
    rng = random.Random(seed)
    vals = []
    for _ in range(iters):
        b = [rng.choice(baseline) for _ in baseline]
        c = [rng.choice(candidate) for _ in candidate]
        vals.append(improvement(b, c, direction))
    vals.sort()
    lo = vals[int((1 - level) / 2 * iters)]
    hi = vals[min(iters - 1, int((1 + level) / 2 * iters))]
    return lo, hi


def paired_diffs(baseline: list[float], candidate: list[float], direction: str) -> list[float]:
    if len(baseline) != len(candidate):
        raise ValueError("paired comparison needs one baseline and one candidate run per seed")
    sign = -1.0 if direction == "lower" else 1.0
    return [sign * (c - b) for b, c in zip(baseline, candidate)]


def signflip_p(diffs: list[float], max_exact: int = 2 ** 16, n_iter: int = 20000, seed: int = 0) -> float:
    """One-sided p for 'mean paired improvement > 0' (exact sign-flip test when feasible)."""
    obs = mean(diffs)
    n = len(diffs)
    hits = 0
    if 2 ** n <= max_exact:
        for mask in range(2 ** n):
            m = sum(d if not (mask >> i) & 1 else -d for i, d in enumerate(diffs)) / n
            if m >= obs - 1e-12:
                hits += 1
        return hits / 2 ** n
    rng = random.Random(seed)
    for _ in range(n_iter):
        if sum(d if rng.random() < 0.5 else -d for d in diffs) / n >= obs - 1e-12:
            hits += 1
    return (hits + 1) / (n_iter + 1)


def bootstrap_ci_paired(diffs: list[float], iters: int = 10000, seed: int = 0, level: float = 0.95) -> tuple[float, float]:
    rng = random.Random(seed)
    vals = sorted(mean([rng.choice(diffs) for _ in diffs]) for _ in range(iters))
    return vals[int((1 - level) / 2 * iters)], vals[min(iters - 1, int((1 + level) / 2 * iters))]


@dataclass
class Verdict:
    verdict: str            # SUPPORTED | NOT_SUPPORTED | INCONCLUSIVE
    improvement: float
    ci_low: float
    ci_high: float
    p_value: float
    n_baseline: int
    n_candidate: int
    min_effect: float
    alpha: float
    reason: str
    paired: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


def judge(baseline: list[float], candidate: list[float], direction: str,
          min_effect: float, alpha: float = 0.05, paired: bool = False) -> Verdict:
    """Decision rule fixed in advance:

    SUPPORTED      p < alpha AND mean improvement >= min_effect
    INCONCLUSIVE   not supported, but the CI still contains improvements >= min_effect
                   (too few seeds to rule the effect out)
    NOT_SUPPORTED  otherwise (the data rule out an improvement of min_effect)
    """
    if len(baseline) < 2 or len(candidate) < 2:
        raise ValueError("need at least 2 seeds per arm; one run cannot separate an effect from noise")
    imp = improvement(baseline, candidate, direction)
    if paired:   # same seed in both arms: compare seed by seed (removes seed-to-seed noise)
        d = paired_diffs(baseline, candidate, direction)
        p = signflip_p(d)
        lo, hi = bootstrap_ci_paired(d)
    else:
        p = permutation_p(baseline, candidate, direction)
        lo, hi = bootstrap_ci(baseline, candidate, direction)
    if p < alpha and imp >= min_effect:
        v, why = "SUPPORTED", f"p={p:.3g} < {alpha} and improvement {imp:.4g} >= min_effect {min_effect:.4g}"
    elif hi >= min_effect:
        v, why = "INCONCLUSIVE", f"not significant/large enough, but CI upper bound {hi:.4g} >= min_effect; add seeds"
    else:
        v, why = "NOT_SUPPORTED", f"CI upper bound {hi:.4g} < min_effect {min_effect:.4g}"
    return Verdict(v, imp, lo, hi, p, len(baseline), len(candidate), min_effect, alpha, why, paired)
