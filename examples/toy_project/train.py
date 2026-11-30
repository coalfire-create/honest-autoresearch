"""A stand-in for a training script: prints a noisy validation loss. Replace with your own."""
import argparse
import random

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--warmup", type=float, default=1.0)
a = ap.parse_args()
rng = random.Random(a.seed)
true_loss = 1.000 - (0.0 if a.warmup == 1.0 else 0.001)   # the "improvement" is tiny compared with seed noise
print(f"step 1000 | val_loss: {true_loss + rng.gauss(0, 0.004):.5f}")
