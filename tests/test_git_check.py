import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from core.runner import execute_suite, run_single_check


class TestReadOnlyGitCheck(unittest.TestCase):
    def setUp(self) -> None:
        base_tmp = os.environ.get("PREFIX")
        parent = str(Path(base_tmp) / "tmp") if base_tmp else None
        if parent:
            Path(parent).mkdir(parents=True, exist_ok=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="ta_git_", dir=parent))
        self.repo_root = Path(os.environ.get("TERMUX_AUTOMATION_DIR", Path(__file__).resolve().parent.parent))
        self.checks_cfg_path = self.repo_root / "config" / "checks.json"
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

    def _init_local_remote_and_clone(self) -> tuple[Path, Path]:
        remote_dir = self.scratch / "remote.git"
        work_dir = self.scratch / "work"
        clone_dir = self.scratch / "clone"

        subprocess.run(["git", "init", "--bare", str(remote_dir)], check=True, capture_output=True, text=True)
        subprocess.run(["git", "init", str(work_dir)], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(work_dir), "config", "user.email", "test@example.invalid"], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(work_dir), "config", "user.name", "Test Runner"], check=True, capture_output=True, text=True)
        (work_dir / "README.md").write_text("initial\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(work_dir), "add", "README.md"], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(work_dir), "commit", "-m", "init"], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(work_dir), "branch", "-M", "main"], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(work_dir), "remote", "add", "origin", str(remote_dir)], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(work_dir), "push", "-u", "origin", "main"], check=True, capture_output=True, text=True)

        subprocess.run(["git", "clone", str(remote_dir), str(clone_dir)], check=True, capture_output=True, text=True)
        return work_dir, clone_dir

    def _install_healthy_df_stub(self) -> Path:
        stub_bin = self.scratch / "stub_bin"
        stub_bin.mkdir(mode=0o700, parents=True, exist_ok=True)
        df_stub = stub_bin / "df"
        df_stub.write_text(
            "#!/usr/bin/env bash\n"
            "printf 'Filesystem 512-blocks Used Available Capacity Mounted on\\n'\n"
            "printf '/dev/block/dm-66 200000000 140000000 60000000 70%% /data/user/0\\n'\n",
            encoding="utf-8",
        )
        os.chmod(df_stub, 0o700)
        return stub_bin

    def test_git_check_in_config_passes_on_clean_clone(self) -> None:
        if shutil.which("git") is None:
            self.skipTest("git binary not available")

        cfg = json.loads(self.checks_cfg_path.read_text(encoding="utf-8"))
        git_checks = [c for c in cfg.get("checks", []) if c.get("name") == "git_readonly_status_fetch_check"]
        self.assertEqual(len(git_checks), 1)

        _, clone_dir = self._init_local_remote_and_clone()
        before_head = subprocess.run(
            ["git", "-C", str(clone_dir), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        before_status = subprocess.run(
            ["git", "-C", str(clone_dir), "status", "--porcelain"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

        prev_repo = os.environ.get("TA_GIT_REPO")
        os.environ["TA_GIT_REPO"] = str(clone_dir)
        try:
            res = run_single_check(git_checks[0], dry_run=False)
        finally:
            if prev_repo is None:
                os.environ.pop("TA_GIT_REPO", None)
            else:
                os.environ["TA_GIT_REPO"] = prev_repo

        self.assertTrue(res["passed"], msg=res.get("error", ""))
        self.assertEqual(res["exit_code"], 0)

        after_head = subprocess.run(
            ["git", "-C", str(clone_dir), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        after_status = subprocess.run(
            ["git", "-C", str(clone_dir), "status", "--porcelain"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        self.assertEqual(before_head, after_head)
        self.assertEqual(before_status, after_status)

    def test_live_execute_suite_passes_on_clean_clone_with_ta_git_repo(self) -> None:
        if shutil.which("git") is None:
            self.skipTest("git binary not available")

        _, clone_dir = self._init_local_remote_and_clone()
        before_head = subprocess.run(
            ["git", "-C", str(clone_dir), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        before_status = subprocess.run(
            ["git", "-C", str(clone_dir), "status", "--porcelain"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

        stub_bin = self._install_healthy_df_stub()
        temp_cfg = self.scratch / "checks_healthy_disk.json"
        temp_cfg.write_text(
            json.dumps(
                {
                    "version": 1,
                    "checks": [
                        {
                            "name": "home_space_check",
                            "command": [
                                "python3",
                                "-m",
                                "core.disk_check",
                                "--target",
                                "$HOME",
                                "--warn-pct",
                                "85",
                                "--crit-pct",
                                "95",
                            ],
                            "timeout_sec": 10,
                        },
                        {
                            "name": "git_readonly_status_fetch_check",
                            "command": [
                                "bash",
                                "-c",
                                "set -euo pipefail; repo=\"${TA_GIT_REPO:-$HOME/ez_saas}\"; test -d \"$repo/.git\"; git -C \"$repo\" status --porcelain >/dev/null; git -C \"$repo\" fetch --dry-run --quiet",
                            ],
                            "timeout_sec": 20,
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )

        prev_repo = os.environ.get("TA_GIT_REPO")
        prev_path = os.environ.get("PATH")
        os.environ["TA_GIT_REPO"] = str(clone_dir)
        os.environ["PATH"] = f"{stub_bin}:{prev_path or ''}"
        try:
            report = execute_suite(
                config_path=temp_cfg,
                state_dir=self.state_dir,
                lock_path=self.lock_file,
                dry_run=False,
            )
        finally:
            if prev_repo is None:
                os.environ.pop("TA_GIT_REPO", None)
            else:
                os.environ["TA_GIT_REPO"] = prev_repo
            if prev_path is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = prev_path

        self.assertFalse(report["dry_run"])
        self.assertEqual(report["exit_code"], 0, msg=json.dumps(report, indent=2))
        self.assertEqual(report["failed_count"], 0)
        self.assertEqual([c["name"] for c in report["checks"]], ["home_space_check", "git_readonly_status_fetch_check"])
        self.assertTrue(all(c["passed"] and not c["skipped"] for c in report["checks"]))

        last_run = self.state_dir / "last_run.json"
        self.assertTrue(last_run.is_file())
        self.assertEqual(stat.S_IMODE(os.stat(last_run).st_mode), 0o600)
        persisted = json.loads(last_run.read_text(encoding="utf-8"))
        self.assertEqual(persisted["exit_code"], 0)
        self.assertFalse(persisted["dry_run"])

        after_head = subprocess.run(
            ["git", "-C", str(clone_dir), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        after_status = subprocess.run(
            ["git", "-C", str(clone_dir), "status", "--porcelain"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        self.assertEqual(before_head, after_head)
        self.assertEqual(before_status, after_status)

    def test_git_check_fails_when_repo_missing(self) -> None:
        if shutil.which("git") is None:
            self.skipTest("git binary not available")

        cfg = json.loads(self.checks_cfg_path.read_text(encoding="utf-8"))
        git_checks = [c for c in cfg.get("checks", []) if c.get("name") == "git_readonly_status_fetch_check"]
        self.assertEqual(len(git_checks), 1)

        missing_repo = self.scratch / "does_not_exist_repo"
        temp_cfg = self.scratch / "single_git_check.json"
        temp_cfg.write_text(json.dumps({"version": 1, "checks": git_checks}), encoding="utf-8")

        prev_repo = os.environ.get("TA_GIT_REPO")
        os.environ["TA_GIT_REPO"] = str(missing_repo)
        try:
            report = execute_suite(temp_cfg, self.state_dir, self.lock_file)
        finally:
            if prev_repo is None:
                os.environ.pop("TA_GIT_REPO", None)
            else:
                os.environ["TA_GIT_REPO"] = prev_repo

        self.assertEqual(report["exit_code"], 1)
        self.assertEqual(report["failed_count"], 1)
        self.assertEqual(report["checks"][0]["name"], "git_readonly_status_fetch_check")


if __name__ == "__main__":
    unittest.main()
