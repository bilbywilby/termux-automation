import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core.runner import execute_suite


class TestRunnerEngine(unittest.TestCase):
    def setUp(self) -> None:
        base_tmp = os.environ.get("PREFIX")
        parent = str(Path(base_tmp) / "tmp") if base_tmp else None
        if parent:
            Path(parent).mkdir(parents=True, exist_ok=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="ta_runner_", dir=parent))
        self.state_dir = self.scratch / "state"
        self.lock_file = self.scratch / "run.lock"

    def tearDown(self) -> None:
        for root, dirs, files in os.walk(self.scratch, topdown=False):
            for name in files:
                try:
                    os.unlink(Path(root) / name)
                except OSError:
                    pass
            for name in dirs:
                try:
                    os.rmdir(Path(root) / name)
                except OSError:
                    pass
        try:
            self.scratch.rmdir()
        except OSError:
            pass

    def test_missing_and_invalid_json_config(self) -> None:
        missing_cfg = self.scratch / "missing.json"
        rep_missing = execute_suite(missing_cfg, self.state_dir, self.lock_file)
        self.assertEqual(rep_missing["exit_code"], 2)

        bad_cfg = self.scratch / "bad.json"
        bad_cfg.write_text("{not valid json", encoding="utf-8")
        rep_bad = execute_suite(bad_cfg, self.state_dir, self.lock_file)
        self.assertEqual(rep_bad["exit_code"], 2)

    def test_timeout_and_failure_history(self) -> None:
        cfg_file = self.scratch / "timeout_checks.json"
        cfg_data = {
            "version": 1,
            "checks": [
                {
                    "name": "slow_check",
                    "command": [sys.executable, "-c", "import time; time.sleep(2.0)"],
                    "timeout_sec": 0.15,
                }
            ],
        }
        cfg_file.write_text(json.dumps(cfg_data), encoding="utf-8")
        report = execute_suite(cfg_file, self.state_dir, self.lock_file)
        self.assertEqual(report["exit_code"], 1)
        self.assertTrue(report["checks"][0]["timed_out"])
        self.assertEqual(report["checks"][0]["exit_code"], 124)

        hist = json.loads((self.state_dir / "failure_history.json").read_text(encoding="utf-8"))
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["failed_checks"], ["slow_check"])

    def test_dry_run_isolation(self) -> None:
        cfg_file = self.scratch / "dry_checks.json"
        cfg_data = {
            "version": 1,
            "checks": [
                {
                    "name": "would_fail",
                    "command": [sys.executable, "-c", "import sys; sys.exit(1)"],
                    "timeout_sec": 5,
                }
            ],
        }
        cfg_file.write_text(json.dumps(cfg_data), encoding="utf-8")
        report = execute_suite(cfg_file, self.state_dir, self.lock_file, dry_run=True)
        self.assertEqual(report["exit_code"], 0)
        self.assertTrue(report["checks"][0]["skipped"])


if __name__ == "__main__":
    unittest.main()
