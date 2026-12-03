import sys
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.notifications import dispatch_failure_notification, resolve_notifications_enabled
from core.runner import execute_suite


class TestFailureOnlyNotifications(unittest.TestCase):
    def setUp(self) -> None:
        base_tmp = os.environ.get("PREFIX")
        parent = str(Path(base_tmp) / "tmp") if base_tmp else None
        if parent:
            Path(parent).mkdir(parents=True, exist_ok=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="ta_notif_", dir=parent))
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

    def test_disabled_by_default_in_config_and_env(self) -> None:
        prev_env = os.environ.pop("TA_NOTIFY_ENABLED", None)
        try:
            self.assertFalse(resolve_notifications_enabled(config_data={}, override=None))
            self.assertFalse(
                resolve_notifications_enabled(config_data={"notifications": {"enabled": False}}, override=None)
            )
        finally:
            if prev_env is not None:
                os.environ["TA_NOTIFY_ENABLED"] = prev_env

    def test_execute_suite_does_not_notify_when_disabled_by_default_on_failure(self) -> None:
        cfg_path = self.scratch / "fail_cfg.json"
        cfg_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "checks": [
                        {
                            "name": "always_fail",
                            "command": [sys.executable, "-c", "import sys; sys.exit(1)"],
                            "timeout_sec": 5,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        prev_env = os.environ.pop("TA_NOTIFY_ENABLED", None)
        try:
            with mock.patch(
                "core.notifications.shutil.which",
                return_value="/data/data/com.termux/files/usr/bin/termux-notification",
            ) as m_which:
                report = execute_suite(cfg_path, self.state_dir, self.lock_file)
        finally:
            if prev_env is not None:
                os.environ["TA_NOTIFY_ENABLED"] = prev_env

        self.assertEqual(report["exit_code"], 1)
        self.assertEqual(report["notification"]["reason"], "disabled")
        self.assertFalse(report["notification"]["sent"])
        m_which.assert_not_called()

    def test_enabled_skips_notification_when_all_checks_pass(self) -> None:
        report = {
            "timestamp": "2026-12-03T13:00:00+00:00",
            "dry_run": False,
            "exit_code": 0,
            "locked_skip": False,
            "failed_count": 0,
            "checks": [{"name": "ok_check", "passed": True, "exit_code": 0, "skipped": False}],
        }
        with mock.patch("core.notifications.shutil.which", return_value="/usr/bin/termux-notification"), \
             mock.patch("core.notifications.subprocess.run") as m_run:
            status = dispatch_failure_notification(report, enabled_override=True)

        self.assertFalse(status["sent"])
        self.assertEqual(status["reason"], "no_failures")
        m_run.assert_not_called()

    def test_enabled_dispatches_on_failure_and_handles_missing_binary_gracefully(self) -> None:
        fail_report = {
            "timestamp": "2026-12-03T13:05:00+00:00",
            "dry_run": False,
            "exit_code": 1,
            "locked_skip": False,
            "failed_count": 1,
            "checks": [{"name": "disk_check", "passed": False, "exit_code": 1, "skipped": False}],
        }

        with mock.patch("core.notifications.shutil.which", return_value=None), \
             mock.patch("core.notifications.subprocess.run") as m_run:
            missing_status = dispatch_failure_notification(fail_report, enabled_override=True)
        self.assertFalse(missing_status["sent"])
        self.assertEqual(missing_status["reason"], "unavailable")
        m_run.assert_not_called()

        completed = subprocess.CompletedProcess(args=["termux-notification"], returncode=0, stdout="", stderr="")
        with mock.patch("core.notifications.shutil.which", return_value="/data/data/com.termux/files/usr/bin/termux-notification"), \
             mock.patch("core.notifications.subprocess.run", return_value=completed) as m_run:
            sent_status = dispatch_failure_notification(fail_report, enabled_override=True)
        self.assertTrue(sent_status["sent"])
        self.assertEqual(sent_status["reason"], "sent")
        self.assertEqual(m_run.call_count, 1)
        sent_cmd = m_run.call_args[0][0]
        self.assertIn("--title", sent_cmd)
        self.assertIn("--content", sent_cmd)
        self.assertTrue(any("disk_check" in arg for arg in sent_cmd))


if __name__ == "__main__":
    unittest.main()
