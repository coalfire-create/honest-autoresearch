"""hr: seal the plan, run it, judge it on seeds you never looked at, and keep every failure.

Commands
  hr init                 write an example plan.toml
  hr register PLAN        freeze the plan and the files it lists (hash-chained ledger entry)
  hr run PLAN             run baseline/candidate for the dev or confirm seeds; refuses if anything changed
  hr judge PLAN           verdict from the confirm seeds only, re-parsed from the raw logs
  hr gate ...             quick ACCEPT/REJECT for agent loops (multi-seed, counts how many gates you ran)
  hr report               markdown table of every registered plan, failures included
  hr verify               check the ledger chain and whether registered files changed
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from . import __version__
from .ledger import Ledger, sha256_bytes, sha256_file
from .stats import judge as judge_stats, mean, sd

REQUIRED = ("id", "question", "metric", "direction", "min_effect", "confirm_seeds",
            "baseline_cmd", "candidate_cmd", "metric_regex")
# Smallest seed counts that can reach p < 0.05 at all, one-sided:
# unpaired permutation test: 4 per arm (min p = 1/70); paired sign-flip test: 5 seeds (min p = 1/32).
MIN_SEEDS = {False: 4, True: 5}

EXAMPLE_PLAN = """\
# Everything below is frozen by `hr register`. Change it afterwards and `hr run` refuses.
id = "warmup-2x"
question = "Does doubling the LR warmup lower validation loss?"
prediction = "Small gain, maybe 0.3%; I would not be surprised by zero."
metric = "val_loss"
direction = "lower"            # lower | higher
min_effect = 0.005             # smallest improvement you would act on, in metric units
alpha = 0.05
paired = true                  # same seed in both arms -> compare seed by seed (default)
dev_seeds = [0, 1]             # free to look at while developing
confirm_seeds = [100, 101, 102, 103, 104]   # judged once, never used to choose anything
baseline_cmd = "python train.py --seed {seed}"
candidate_cmd = "python train.py --seed {seed} --warmup 2"
metric_regex = 'val_loss[:=]\\s*([-0-9.eE]+)'   # last match in stdout is the metric
files = ["train.py"]           # code that must not change after registration
"""


class Refused(SystemExit):
    pass


def refuse(msg: str) -> None:
    print(f"REFUSED: {msg}", file=sys.stderr)
    raise Refused(2)


def load_plan(path: Path, allow_underpowered: bool = False) -> dict:
    raw = path.read_bytes()
    plan = tomllib.loads(raw.decode())
    missing = [k for k in REQUIRED if k not in plan]
    if missing:
        refuse(f"plan is missing {missing}")
    if plan["direction"] not in ("lower", "higher"):
        refuse("direction must be 'lower' or 'higher'")
    plan.setdefault("alpha", 0.05)
    plan.setdefault("dev_seeds", [])
    plan.setdefault("files", [])
    plan.setdefault("prediction", "")
    plan.setdefault("paired", True)
    overlap = set(plan["dev_seeds"]) & set(plan["confirm_seeds"])
    if overlap:
        refuse(f"dev and confirm seeds overlap: {sorted(overlap)}. Confirm seeds must be fresh.")
    need = MIN_SEEDS[bool(plan["paired"])]
    if len(plan["confirm_seeds"]) < need and not allow_underpowered:
        refuse(f"{len(plan['confirm_seeds'])} confirm seeds cannot reach p < 0.05 with the one-sided "
               f"{'sign-flip' if plan['paired'] else 'permutation'} test; use >= {need} "
               "(or --allow-underpowered to register it anyway as INCONCLUSIVE-by-design)")
    plan["_sha"] = sha256_bytes(raw)
    return plan


def file_hashes(root: Path, files: list[str]) -> dict[str, str]:
    out = {}
    for f in files:
        p = root / f
        if not p.exists():
            refuse(f"listed file {f} does not exist")
        out[f] = sha256_file(p)
    return out


def registration(led: Ledger, plan_id: str) -> dict | None:
    regs = [e for e in led.entries() if e["type"] in ("register", "amend") and e["plan_id"] == plan_id]
    return regs[-1] if regs else None


def check_frozen(root: Path, plan: dict, reg: dict) -> None:
    if plan["_sha"] != reg["plan_sha"]:
        refuse(f"plan file changed since registration (seq {reg['seq']}). Use `hr register --amend --reason ...` "
               "to record a deviation openly.")
    now = file_hashes(root, list(reg["files"]))
    changed = [f for f, h in now.items() if h != reg["files"][f]]
    if changed:
        refuse(f"registered files changed since registration: {changed}. Revert them or amend the registration.")


def extract_metric(text: str, regex: str) -> float | None:
    hits = re.findall(regex, text)
    if not hits:
        return None
    last = hits[-1]
    return float(last[0] if isinstance(last, tuple) else last)


def run_cmd(root: Path, cmd: str, timeout: float | None) -> tuple[int, str]:
    p = subprocess.run(cmd, shell=True, cwd=root, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + ("\n[stderr]\n" + p.stderr if p.stderr else "")


# ----------------------------------------------------------------------------- commands

def cmd_init(args, root: Path, led: Ledger) -> int:
    target = root / "plan.toml"
    if target.exists():
        refuse("plan.toml already exists")
    target.write_text(EXAMPLE_PLAN)
    print(f"wrote {target}. Edit it, then: hr register plan.toml")
    return 0


def cmd_register(args, root: Path, led: Ledger) -> int:
    plan = load_plan(Path(args.plan), args.allow_underpowered)
    prior = registration(led, plan["id"])
    if prior and not args.amend:
        refuse(f"plan id '{plan['id']}' is already registered (seq {prior['seq']}). "
               "Pick a new id, or use --amend --reason '...' to record a deviation.")
    if args.amend and not prior:
        refuse("nothing to amend: this id was never registered")
    if args.amend and not args.reason:
        refuse("--amend needs --reason; deviations are reported, not hidden")
    entry = led.append({
        "type": "amend" if args.amend else "register",
        "plan_id": plan["id"], "plan_sha": plan["_sha"],
        "files": file_hashes(root, plan["files"]),
        "plan": {k: v for k, v in plan.items() if not k.startswith("_")},
        "amends": prior["seq"] if args.amend else None, "reason": args.reason,
        "judged_before_amend": bool(prior and led.find(type="judge", plan_id=plan["id"], reg_seq=prior["seq"])),
    })
    print(f"{'AMENDED' if args.amend else 'REGISTERED'} {plan['id']}  seq={entry['seq']}  "
          f"plan={plan['_sha'][:12]}  entry={entry['entry_hash'][:12]}")
    if args.amend and entry["judged_before_amend"]:
        print("NOTE: this plan was already judged; the report will show the amendment as post-hoc.")
    return 0


def cmd_run(args, root: Path, led: Ledger) -> int:
    plan = load_plan(Path(args.plan), allow_underpowered=True)
    reg = registration(led, plan["id"])
    if not reg:
        refuse("register the plan first (hr register PLAN). Results before registration do not count.")
    check_frozen(root, plan, reg)
    seeds = plan["confirm_seeds"] if args.phase == "confirm" else plan["dev_seeds"]
    if not seeds:
        refuse(f"no {args.phase} seeds in the plan")
    if args.phase == "confirm" and led.find(type="judge", plan_id=plan["id"], reg_seq=reg["seq"]):
        print("WARNING: this plan was already judged; new confirm runs are recorded but the first verdict stands.")
    arms = ["baseline", "candidate"] if args.arm == "both" else [args.arm]
    for arm in arms:
        template = plan[f"{arm}_cmd"]
        for s in seeds:
            prior = led.find(type="run", plan_id=plan["id"], reg_seq=reg["seq"], phase=args.phase, arm=arm, seed=s)
            attempt = len(prior) + 1
            rc, out = run_cmd(root, template.format(seed=s), args.timeout)
            logp = led.dir / "runs" / plan["id"] / f"reg{reg['seq']}" / args.phase / arm / f"seed{s}-try{attempt}.log"
            logp.parent.mkdir(parents=True, exist_ok=True)
            logp.write_text(out)
            m = extract_metric(out, plan["metric_regex"])
            led.append({"type": "run", "plan_id": plan["id"], "reg_seq": reg["seq"], "phase": args.phase, "arm": arm,
                        "seed": s, "attempt": attempt, "returncode": rc, "metric": m,
                        "log": str(logp.relative_to(root)), "log_sha": sha256_file(logp)})
            flag = "" if attempt == 1 else f"  (re-run #{attempt}: recorded; judge uses the FIRST run)"
            print(f"{args.phase:<7} {arm:<9} seed={s:<6} {plan['metric']}={m}  rc={rc}{flag}")
    return 0


def first_runs(led: Ledger, root: Path, plan: dict, reg: dict, arm: str) -> tuple[list[float], list[dict]]:
    vals, notes = [], []
    for s in plan["confirm_seeds"]:
        runs = led.find(type="run", plan_id=plan["id"], reg_seq=reg["seq"], phase="confirm", arm=arm, seed=s)
        if not runs:
            refuse(f"missing confirm run: arm={arm} seed={s}. Run `hr run {plan['id']} --phase confirm` first.")
        r = runs[0]
        logp = root / r["log"]
        if not logp.exists() or sha256_file(logp) != r["log_sha"]:
            refuse(f"log for {arm} seed {s} is missing or was edited after the run ({r['log']})")
        m = extract_metric(logp.read_text(), plan["metric_regex"])   # independent re-parse of the raw log
        if m is None or r["returncode"] != 0:
            refuse(f"{arm} seed {s} has no metric or failed (rc={r['returncode']}); failed runs are not dropped "
                   "silently. Fix the cause and amend the registration.")
        if r["metric"] is not None and abs(m - r["metric"]) > 1e-12:
            refuse(f"re-parsed metric {m} != recorded {r['metric']} for {arm} seed {s}")
        if len(runs) > 1:
            notes.append({"arm": arm, "seed": s, "reruns": len(runs) - 1, "later_values": [x["metric"] for x in runs[1:]]})
        vals.append(m)
    return vals, notes


def cmd_judge(args, root: Path, led: Ledger) -> int:
    plan = load_plan(Path(args.plan), allow_underpowered=True)
    reg = registration(led, plan["id"])
    if not reg:
        refuse("plan was never registered")
    check_frozen(root, plan, reg)
    base, n1 = first_runs(led, root, plan, reg, "baseline")
    cand, n2 = first_runs(led, root, plan, reg, "candidate")
    v = judge_stats(base, cand, plan["direction"], plan["min_effect"], plan["alpha"], paired=bool(plan["paired"]))
    earlier = led.find(type="judge", plan_id=plan["id"], reg_seq=reg["seq"])
    e = led.append({"type": "judge", "plan_id": plan["id"], "reg_seq": reg["seq"], **v.as_dict(),
                    "baseline": base, "candidate": cand, "reruns": n1 + n2, "rejudge": bool(earlier)})
    print(f"{plan['id']}: {v.verdict}")
    print(f"  {plan['metric']} baseline {mean(base):.5g} ± {sd(base):.2g}   candidate {mean(cand):.5g} ± {sd(cand):.2g}"
          f"   (n={len(base)}/{len(cand)} confirm seeds)")
    print(f"  improvement {v.improvement:+.4g}  95% CI [{v.ci_low:+.4g}, {v.ci_high:+.4g}]  p={v.p_value:.3g}  ({v.reason})")
    if n1 + n2:
        total = sum(n["reruns"] for n in n1 + n2)
        print(f"  re-runs detected and ignored: {total} (first run of each seed is the one that counts)")
    if earlier:
        print(f"  NOTE: already judged at seq {earlier[0]['seq']} ({earlier[0]['verdict']}); the report keeps that first verdict.")
    print(f"  ledger seq={e['seq']} entry={e['entry_hash'][:12]}")
    return 0


def cmd_gate(args, root: Path, led: Ledger) -> int:
    seeds = [int(s) for s in args.seeds.split(",")]
    paired = not args.unpaired
    if len(seeds) < MIN_SEEDS[paired]:
        refuse(f"a {'paired' if paired else 'unpaired'} gate needs >= {MIN_SEEDS[paired]} seeds; "
               "with fewer, no comparison can reach p < 0.05")
    vals = {}
    for arm, tmpl in (("baseline", args.baseline), ("candidate", args.candidate)):
        vals[arm] = []
        for s in seeds:
            rc, out = run_cmd(root, tmpl.format(seed=s), args.timeout)
            m = extract_metric(out, args.regex)
            if rc != 0 or m is None:
                refuse(f"{arm} seed {s} failed (rc={rc}) or printed no metric")
            vals[arm].append(m)
    v = judge_stats(vals["baseline"], vals["candidate"], args.direction, args.min_effect, args.alpha, paired=paired)
    accept = v.verdict == "SUPPORTED"
    prior = led.find(type="gate")
    e = led.append({"type": "gate", "name": args.name, "accept": accept, **v.as_dict(),
                    "baseline": vals["baseline"], "candidate": vals["candidate"], "seeds": seeds})
    n, k = len(prior) + 1, sum(g["accept"] for g in prior) + accept
    print(f"{'ACCEPT' if accept else 'REJECT'} {args.name}: improvement {v.improvement:+.4g} "
          f"CI [{v.ci_low:+.4g}, {v.ci_high:+.4g}] p={v.p_value:.3g}")
    print(f"  gates so far: {n}, accepted {k}. If no change helped at all, ~{n * args.alpha:.1f} would pass by chance. "
          "Confirm accepted changes on fresh seeds with a registered plan before reporting a gain.")
    _ = e
    return 0 if accept else 1


def cmd_report(args, root: Path, led: Ledger) -> int:
    ok, msg = led.verify_chain()
    regs = [e for e in led.entries() if e["type"] in ("register", "amend")]
    lines = ["# Experiment ledger", "", f"Integrity: {'OK' if ok else 'BROKEN'} ({msg})", "",
             "| plan | question | prediction | verdict | improvement [95% CI] | p | seeds | notes |",
             "|---|---|---|---|---|---|---|---|"]
    counts: dict[str, int] = {}
    for r in regs:
        js = led.find(type="judge", plan_id=r["plan_id"], reg_seq=r["seq"])
        p = r["plan"]
        notes = []
        if r["type"] == "amend":
            notes.append(f"amendment of seq {r['amends']}: {r['reason']}" + (" (POST-HOC: after a verdict)" if r["judged_before_amend"] else ""))
        if js:
            j = js[0]
            if j["reruns"]:
                notes.append(f"{sum(x['reruns'] for x in j['reruns'])} re-run(s) ignored")
            if len(js) > 1:
                notes.append(f"judged {len(js)}x, first verdict kept")
            verdict, imp = j["verdict"], f"{j['improvement']:+.4g} [{j['ci_low']:+.4g}, {j['ci_high']:+.4g}]"
            pv, ns = f"{j['p_value']:.3g}", f"{j['n_baseline']}/{j['n_candidate']}"
        else:
            verdict, imp, pv, ns = "NOT YET JUDGED", "", "", ""
        counts[verdict] = counts.get(verdict, 0) + 1
        cell = lambda s: str(s).replace("|", "\\|").replace("\n", " ")  # noqa: E731
        lines.append(f"| {cell(r['plan_id'])} | {cell(p['question'])} | {cell(p.get('prediction', ''))} | **{verdict}** | "
                     f"{imp} | {pv} | {ns} | {cell('; '.join(notes))} |")
    gates = led.find(type="gate")
    lines += ["", "Verdicts: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none")]
    if gates:
        acc = sum(g["accept"] for g in gates)
        alpha = gates[0].get("alpha", 0.05)
        lines += [f"Quick gates: {len(gates)} run, {acc} accepted; about {len(gates) * alpha:.1f} accepts expected by chance "
                  "if nothing worked. Gate accepts are leads, not results."]
    text = "\n".join(lines) + "\n"
    if args.out:
        Path(args.out).write_text(text)
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0 if ok else 3


def cmd_verify(args, root: Path, led: Ledger) -> int:
    ok, msg = led.verify_chain()
    print(f"chain: {'OK' if ok else 'BROKEN'} - {msg}")
    for r in [e for e in led.entries() if e["type"] in ("register", "amend")]:
        changed = []
        for f, h in r["files"].items():
            p = root / f
            if not p.exists() or sha256_file(p) != h:
                changed.append(f)
        state = "unchanged" if not changed else f"CHANGED since registration: {changed}"
        print(f"  {r['plan_id']} (seq {r['seq']}): registered files {state}")
    return 0 if ok else 3


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):   # Windows consoles default to a legacy code page
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="hr", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"honest-autoresearch {__version__}")
    ap.add_argument("-C", "--root", default=".", help="project root (default: current directory)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    p = sub.add_parser("register")
    p.add_argument("plan")
    p.add_argument("--amend", action="store_true")
    p.add_argument("--reason", default="")
    p.add_argument("--allow-underpowered", action="store_true")
    p = sub.add_parser("run")
    p.add_argument("plan")
    p.add_argument("--phase", choices=["dev", "confirm"], default="dev")
    p.add_argument("--arm", choices=["baseline", "candidate", "both"], default="both")
    p.add_argument("--timeout", type=float, default=None)
    p = sub.add_parser("judge")
    p.add_argument("plan")
    p = sub.add_parser("gate")
    p.add_argument("--name", required=True)
    p.add_argument("--baseline", required=True, help="command template with {seed}")
    p.add_argument("--candidate", required=True, help="command template with {seed}")
    p.add_argument("--seeds", default="0,1,2,3,4")
    p.add_argument("--unpaired", action="store_true", help="seeds are not shared between arms")
    p.add_argument("--regex", required=True, help="regex whose last match (group 1) is the metric")
    p.add_argument("--direction", choices=["lower", "higher"], required=True)
    p.add_argument("--min-effect", type=float, required=True)
    p.add_argument("--alpha", type=float, default=0.05)
    p.add_argument("--timeout", type=float, default=None)
    p = sub.add_parser("report")
    p.add_argument("--out")
    sub.add_parser("verify")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    led = Ledger(root)
    return {"init": cmd_init, "register": cmd_register, "run": cmd_run, "judge": cmd_judge, "gate": cmd_gate,
            "report": cmd_report, "verify": cmd_verify}[args.cmd](args, root, led)


if __name__ == "__main__":
    sys.exit(main())
