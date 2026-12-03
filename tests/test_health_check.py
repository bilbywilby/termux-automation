import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path


class TestHealthCheckAndDiskParser(unittest.TestCase):
    def setUp(self) -> None:
        base_tmp = os.environ.get("PREFIX")
        parent = str(Path(base_tmp) / "tmp") if base_tmp else None
        if parent:
            Path(parent).mkdir(parents=True, exist_ok=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="ta_hc_", dir=parent))
        self.repo_root = Path(os.environ.get("TERMUX_AUTOMATION_DIR", Path(__file__).resolve().parent.parent))
        self.common_sh = self.repo_root / "lib" / "common.sh"
        self.health_check_sh = self.repo_root / "bin" / "health-check"
        self.bin_dir = self.scratch / "bin"
        self.bin_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.notif_log = self.scratch / "notifications.log"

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

    def _install_stub(self, name: str, body: str) -> Path:
        stub = self.bin_dir / name
        stub.write_text(body, encoding="utf-8")
        os.chmod(stub, 0o700)
        return stub

    def _stub_df(self, output: str, exit_code: int = 0) -> None:
        escaped = output.replace("'", "'\"'\"'")
        self._install_stub(
            "df",
            "#!/data/data/com.termux/files/usr/bin/bash\n"
            f"printf '%s\\n' '{escaped}'\n"
            f"exit {int(exit_code)}\n",
        )

    def _stub_termux_notification(self) -> None:
        self._install_stub(
            "termux-notification",
            "#!/data/data/com.termux/files/usr/bin/bash\n"
            f"printf '%s\\n' \"$*\" >> \"${{NOTIF_LOG_PATH}}\"\n"
            "exit 0\n",
        )

    def _env_with_stubs(self, extra: dict | None = None) -> dict:
        env = dict(os.environ)
        env["PATH"] = f"{self.bin_dir}:{env.get('PATH', '')}"
        env["NOTIF_LOG_PATH"] = str(self.notif_log)
        if extra:
            env.update(extra)
        return env

    def test_busybox_df_p_parsing_values(self) -> None:
        busybox_sample = (
            "Filesystem           1024-blocks      Used Available Capacity Mounted on\n"
            "/data/data/com.termux/files/home  100000000  73000000  27000000      73% /data/user/0"
        )
        self._stub_df(busybox_sample, exit_code=0)
        cmd = (
            f"set -euo pipefail; "
            f"source '{self.common_sh}'; "
            f"ta_disk_used_pct '/data/data/com.termux/files/home'"
        )
        proc = subprocess.run(
            ["bash", "-c", cmd],
            env=self._env_with_stubs(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stdout.strip(), "73")

    def test_malformed_df_output_returns_nonzero(self) -> None:
        self._stub_df("Filesystem 1024-blocks Used Available Capacity Mounted on\n/dev/vda1 100 50 50 ??% /", 0)
        cmd = (
            f"set -euo pipefail; "
            f"source '{self.common_sh}'; "
            f"ta_disk_used_pct '/'"
        )
        proc = subprocess.run(
            ["bash", "-c", cmd],
            env=self._env_with_stubs(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "0")

    def test_threshold_exit_codes_and_notification_suppression(self) -> None:
        self._stub_termux_notification()

        # 1. Below threshold (80% <= 90%): exit 0, no notification
        self._stub_df(
            "Filesystem 1024-blocks Used Available Capacity Mounted on\n"
            "/dev/block/dm-0 100000 80000 20000 80% /data/user/0",
            0,
        )
        ok_proc = subprocess.run(
            ["bash", str(self.health_check_sh)],
            env=self._env_with_stubs({"TA_DISK_WARN_PCT": "90"}),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ok_proc.returncode, 0, msg=ok_proc.stderr)
        self.assertFalse(self.notif_log.exists())

        # 2. Equal to threshold (90% <= 90%): exit 0, no notification
        self._stub_df(
            "Filesystem 1024-blocks Used Available Capacity Mounted on\n"
            "/dev/block/dm-0 100000 90000 10000 90% /data/user/0",
            0,
        )
        eq_proc = subprocess.run(
            ["bash", str(self.health_check_sh)],
            env=self._env_with_stubs({"TA_DISK_WARN_PCT": "90"}),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(eq_proc.returncode, 0, msg=eq_proc.stderr)
        self.assertFalse(self.notif_log.exists())

        # 3. Above threshold with --dry-run (95% > 90%): exit 1, notification suppressed
        self._stub_df(
            "Filesystem 1024-blocks Used Available Capacity Mounted on\n"
            "/dev/block/dm-0 100000 95000 5000 95% /data/user/0",
            0,
        )
        dry_warn_proc = subprocess.run(
            ["bash", str(self.health_check_sh), "--dry-run"],
            env=self._env_with_stubs({"TA_DISK_WARN_PCT": "90"}),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(dry_warn_proc.returncode, 1)
        self.assertFalse(self.notif_log.exists())

        # 4. Above threshold live (95% > 90%): exit 1, sends notification once
        live_warn_proc = subprocess.run(
            ["bash", str(self.health_check_sh)],
            env=self._env_with_stubs({"TA_DISK_WARN_PCT": "90"}),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(live_warn_proc.returncode, 1)
        self.assertTrue(self.notif_log.exists())
        notif_lines = [line for line in self.notif_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(notif_lines), 1)
        self.assertIn("95%", notif_lines[0])
        self.assertIn("90%", notif_lines[0])


if __name__ == "__main__":
    unittest.main()
