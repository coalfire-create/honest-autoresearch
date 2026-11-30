import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from honest_research import cli  # noqa: E402
from honest_research.ledger import Ledger  # noqa: E402
from honest_research.stats import judge, permutation_p, signflip_p  # noqa: E402


def hr(root: Path, *args: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(["-C", str(root), *args])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue() + err.getvalue()


class Stats(unittest.TestCase):
    def test_permutation_exact_minimum(self):
        # 4 vs 4, perfectly separated: p = 1/70
        self.assertAlmostEqual(permutation_p([1, 1.1, 1.2, 1.3], [0, 0.1, 0.2, 0.3], "lower"), 1 / 70)

    def test_signflip_exact_minimum(self):
        self.assertAlmostEqual(signflip_p([1, 1, 1, 1, 1]), 1 / 32)

    def test_direction(self):
        v = judge([1.0, 1.1, 1.2, 1.3], [0.0, 0.1, 0.2, 0.3], "lower", min_effect=0.5)
        self.assertEqual(v.verdict, "SUPPORTED")
        v = judge([1.0, 1.1, 1.2, 1.3], [0.0, 0.1, 0.2, 0.3], "higher", min_effect=0.5)
        self.assertEqual(v.verdict, "NOT_SUPPORTED")

    def test_real_but_too_small(self):
        v = judge([1.0] * 6, [0.999] * 6, "lower", min_effect=0.01, paired=True)
        self.assertEqual(v.verdict, "NOT_SUPPORTED")

    def test_one_run_refused(self):
        with self.assertRaises(ValueError):
            judge([1.0], [0.9], "lower", 0.01)


class Workflow(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        shutil.copy(ROOT / "examples" / "toy_project" / "train.py", self.root / "train.py")
        exe = sys.executable.replace("\\", "\\\\")   # TOML basic strings need escaped backslashes (Windows paths)
        plan = (ROOT / "examples" / "toy_project" / "plan.toml").read_text().replace("python3", exe)
        (self.root / "plan.toml").write_text(plan)
        self.plan = str(self.root / "plan.toml")

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_run_before_register_refused(self):
        code, out = hr(self.root, "run", self.plan)
        self.assertEqual(code, 2)
        self.assertIn("register the plan first", out)

    def test_full_cycle_and_tamper(self):
        self.assertEqual(hr(self.root, "register", self.plan)[0], 0)
        self.assertEqual(hr(self.root, "register", self.plan)[0], 2)          # same id twice
        self.assertEqual(hr(self.root, "run", self.plan, "--phase", "confirm")[0], 0)
        code, out = hr(self.root, "judge", self.plan)
        self.assertEqual(code, 0)
        self.assertIn("NOT_SUPPORTED", out)                                   # toy effect is below min_effect
        # editing registered code is refused
        (self.root / "train.py").write_text((self.root / "train.py").read_text() + "\n# tweak\n")
        code, out = hr(self.root, "run", self.plan, "--phase", "confirm")
        self.assertEqual(code, 2)
        self.assertIn("changed since registration", out)

    def test_rerun_does_not_change_verdict_and_edited_log_refused(self):
        hr(self.root, "register", self.plan)
        hr(self.root, "run", self.plan, "--phase", "confirm")
        hr(self.root, "run", self.plan, "--phase", "confirm", "--arm", "candidate")   # fishing re-run
        code, out = hr(self.root, "judge", self.plan)
        self.assertIn("re-runs detected and ignored: 6", out)
        led = Ledger(self.root)
        first = [e for e in led.entries() if e["type"] == "run" and e["phase"] == "confirm"][0]
        (self.root / first["log"]).write_text("val_loss: 0.5\n")
        code, out = hr(self.root, "judge", self.plan)
        self.assertEqual(code, 2)
        self.assertIn("edited after the run", out)

    def test_ledger_tamper_detected(self):
        hr(self.root, "register", self.plan)
        hr(self.root, "run", self.plan, "--phase", "dev")
        led = Ledger(self.root)
        lines = led.path.read_text().splitlines()
        e = json.loads(lines[1])
        e["metric"] = 0.1
        lines[1] = json.dumps(e, sort_keys=True)
        led.path.write_text("\n".join(lines) + "\n")
        code, out = hr(self.root, "verify")
        self.assertEqual(code, 3)
        self.assertIn("BROKEN", out)

    def test_overlapping_seeds_refused(self):
        p = Path(self.plan)
        p.write_text(p.read_text().replace("confirm_seeds = [100,", "confirm_seeds = [0,"))
        code, out = hr(self.root, "register", self.plan)
        self.assertEqual(code, 2)
        self.assertIn("overlap", out)

    def test_amend_is_reported(self):
        hr(self.root, "register", self.plan)
        hr(self.root, "run", self.plan, "--phase", "confirm")
        hr(self.root, "judge", self.plan)
        p = Path(self.plan)
        p.write_text(p.read_text().replace("min_effect = 0.002", "min_effect = 0.0005"))
        self.assertEqual(hr(self.root, "run", self.plan, "--phase", "confirm")[0], 2)
        self.assertEqual(hr(self.root, "register", self.plan, "--amend")[0], 2)   # reason required
        self.assertEqual(hr(self.root, "register", self.plan, "--amend", "--reason", "lowered bar after seeing result")[0], 0)
        code, out = hr(self.root, "report")
        self.assertIn("POST-HOC", out)


if __name__ == "__main__":
    unittest.main()
