import json
import multiprocessing
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from core.locking import AdvisoryLock


def _cli_lock_holder(lock_path_str: str, ready_file_str: str, hold_sec: float) -> None:
    lock = AdvisoryLock(Path(lock_path_str), wait_timeout=2.0)
    lock.acquire()
    Path(ready_file_str).write_text("locked", encoding="utf-8")
    try:
        time.sleep(hold_sec)
    finally:
        lock.release()


class TestAutomationCli(unittest.TestCase):
    def setUp(self) -> None:
        base_tmp = os.environ.get("PREFIX")
        parent = str(Path(base_tmp) / "tmp") if base_tmp else None
        if parent:
            Path(parent).mkdir(parents=True, exist_ok=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="ta_cli_", dir=parent))
        self.repo_root = Path(os.environ.get("TERMUX_AUTOMATION_DIR", Path(__file__).resolve().parent.parent))
        self.cli_script = self.repo_root / "bin" / "automation"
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

    def _run_cli(self, *args: str, cwd: Path | None = None, extra_env: dict | None = None) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [str(self.cli_script), *args],
            cwd=str(cwd or self.scratch),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_cli_lock_contention_exit_3_and_preserves_last_run(self) -> None:
        cfg_file = self.scratch / "checks.json"
        cfg_payload = {
            "version": 1,
            "checks": [
                {
                    "name": "fast_ok",
                    "command": [sys.executable, "-c", "print('ok')"],
                    "timeout_sec": 5,
                }
            ],
        }
        cfg_file.write_text(json.dumps(cfg_payload), encoding="utf-8")

        initial_proc = self._run_cli(
            "--config",
            str(cfg_file),
            "--state-dir",
            str(self.state_dir),
            "--lock-file",
            str(self.lock_file),
        )
        self.assertEqual(initial_proc.returncode, 0, msg=initial_proc.stderr)
        last_run_path = self.state_dir / "last_run.json"
        self.assertTrue(last_run_path.exists())
        initial_report = json.loads(last_run_path.read_text(encoding="utf-8"))

        ready_file = self.scratch / "ready.flag"
        ctx = multiprocessing.get_context("spawn")
        holder = ctx.Process(
            target=_cli_lock_holder,
            args=(str(self.lock_file), str(ready_file), 0.5),
        )
        holder.start()
        try:
            deadline = time.monotonic() + 3.0
            while not ready_file.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(ready_file.exists())

            contended_proc = self._run_cli(
                "--config",
                str(cfg_file),
                "--state-dir",
                str(self.state_dir),
                "--lock-file",
                str(self.lock_file),
                "--wait-timeout",
                "0.05",
            )
            self.assertEqual(contended_proc.returncode, 3)
            contended_json = json.loads(contended_proc.stdout)
            self.assertTrue(contended_json.get("locked_skip"))
            self.assertEqual(contended_json.get("exit_code"), 3)
        finally:
            holder.join(timeout=5.0)
            if holder.is_alive():
                holder.terminate()
                holder.join(timeout=2.0)

        after_report = json.loads(last_run_path.read_text(encoding="utf-8"))
        self.assertEqual(after_report, initial_report)

    def test_cli_atomic_last_run_updates_and_mode_0600(self) -> None:
        cfg1 = self.scratch / "checks_pass.json"
        cfg1.write_text(
            json.dumps(
                {
                    "version": 1,
                    "checks": [
                        {
                            "name": "pass_check",
                            "command": [sys.executable, "-c", "print('passed')"],
                            "timeout_sec": 5,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        proc1 = self._run_cli(
            "--config",
            str(cfg1),
            "--state-dir",
            str(self.state_dir),
            "--lock-file",
            str(self.lock_file),
        )
        self.assertEqual(proc1.returncode, 0, msg=proc1.stderr)
        last_run_path = self.state_dir / "last_run.json"
        self.assertTrue(last_run_path.exists())
        self.assertEqual(stat.S_IMODE(os.stat(last_run_path).st_mode), 0o600)
        report1 = json.loads(last_run_path.read_text(encoding="utf-8"))
        self.assertEqual(report1["exit_code"], 0)
        self.assertEqual(report1["failed_count"], 0)

        cfg2 = self.scratch / "checks_fail.json"
        cfg2.write_text(
            json.dumps(
                {
                    "version": 1,
                    "checks": [
                        {
                            "name": "fail_check",
                            "command": [sys.executable, "-c", "import sys; sys.stderr.write('boom\\n'); sys.exit(2)"],
                            "timeout_sec": 5,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        proc2 = self._run_cli(
            "--config",
            str(cfg2),
            "--state-dir",
            str(self.state_dir),
            "--lock-file",
            str(self.lock_file),
        )
        self.assertEqual(proc2.returncode, 1, msg=proc2.stderr)
        self.assertEqual(stat.S_IMODE(os.stat(last_run_path).st_mode), 0o600)
        report2 = json.loads(last_run_path.read_text(encoding="utf-8"))
        self.assertEqual(report2["exit_code"], 1)
        self.assertEqual(report2["failed_count"], 1)
        self.assertEqual(report2["checks"][0]["name"], "fail_check")
        self.assertNotEqual(report1["timestamp"], report2["timestamp"])

        leftovers = [p.name for p in self.state_dir.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
