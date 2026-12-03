"""Check suite runner with advisory locking, dry-run support, and atomic state."""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.atomic import atomic_write_json
from core.locking import LockAcquisitionError, acquire_file_lock
from core.notifications import dispatch_failure_notification
from core.reporting import append_failure_history, build_run_report


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_checks_config(config_path: Path) -> Dict[str, Any]:
    if not config_path.is_file():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    raw = config_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
        raise ValueError("Invalid checks config: expected top-level object with 'checks' list")
    return data


def _expand_command(cmd_list: List[str]) -> List[str]:
    return [os.path.expandvars(os.path.expanduser(arg)) for arg in cmd_list]


def run_single_check(check_cfg: Dict[str, Any], dry_run: bool = False) -> Dict[str, Any]:
    name = str(check_cfg.get("name", "unnamed_check"))
    raw_cmd = check_cfg.get("command")
    if not isinstance(raw_cmd, list) or not raw_cmd or not all(isinstance(x, str) for x in raw_cmd):
        raise ValueError(f"Check '{name}' must define a non-empty list of string arguments")

    command = _expand_command(raw_cmd)
    timeout_sec = float(check_cfg.get("timeout_sec", 30))
    cwd_raw = check_cfg.get("cwd")
    cwd = os.path.expandvars(os.path.expanduser(cwd_raw)) if isinstance(cwd_raw, str) and cwd_raw else None

    if dry_run:
        return {
            "name": name,
            "passed": True,
            "exit_code": 0,
            "timed_out": False,
            "skipped": True,
            "duration_sec": 0.0,
            "command": command,
            "cwd": cwd,
        }

    started = time.monotonic()
    timed_out = False
    error_msg: Optional[str] = None
    try:
        proc = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        exit_code = int(proc.returncode)
        passed = exit_code == 0
        if not passed:
            raw_out = proc.stderr if isinstance(proc.stderr, str) else (
                proc.stdout if isinstance(proc.stdout, str) else ""
            )
            stderr_tail = raw_out.strip()
            error_msg = stderr_tail[-500:] if stderr_tail else f"Command exited with code {exit_code}"
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = 124
        passed = False
        error_msg = f"Timed out after {timeout_sec}s: {exc}"
    except OSError as exc:
        exit_code = 127
        passed = False
        error_msg = str(exc)

    duration_sec = round(time.monotonic() - started, 4)
    result: Dict[str, Any] = {
        "name": name,
        "passed": passed,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "skipped": False,
        "duration_sec": duration_sec,
    }
    if error_msg:
        result["error"] = str(error_msg)
    return result


def execute_suite(
    config_path: Path,
    state_dir: Path,
    lock_path: Path,
    dry_run: bool = False,
    wait_timeout: float = 0.0,
    notify_enabled: Optional[bool] = None,
) -> Dict[str, Any]:
    timestamp = _utc_now_iso()
    config_data: Optional[Dict[str, Any]] = None
    try:
        config_data = load_checks_config(config_path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        report = build_run_report(
            timestamp=timestamp,
            dry_run=dry_run,
            exit_code=2,
            locked_skip=False,
            checks=[],
            error=str(exc),
        )
        if not dry_run:
            state_dir.mkdir(parents=True, exist_ok=True)
            os.chmod(state_dir, 0o700)
            atomic_write_json(state_dir / "last_run.json", report, mode=0o600)
            append_failure_history(state_dir / "failure_history.json", report, mode=0o600)
            report["notification"] = dispatch_failure_notification(
                report, config_data=config_data, enabled_override=notify_enabled
            )
        return report

    try:
        with acquire_file_lock(lock_path, blocking=True, timeout=wait_timeout):
            check_results: List[Dict[str, Any]] = []
            suite_exit_code = 0
            for check_cfg in config_data["checks"]:
                try:
                    res = run_single_check(check_cfg, dry_run=dry_run)
                except ValueError as exc:
                    res = {
                        "name": str(check_cfg.get("name", "unnamed_check")) if isinstance(check_cfg, dict) else "unnamed_check",
                        "passed": False,
                        "exit_code": 2,
                        "timed_out": False,
                        "skipped": False,
                        "duration_sec": 0.0,
                        "error": str(exc),
                    }
                check_results.append(res)
                if not res["passed"]:
                    suite_exit_code = 1

            report = build_run_report(
                timestamp=timestamp,
                dry_run=dry_run,
                exit_code=suite_exit_code,
                locked_skip=False,
                checks=check_results,
            )
            if not dry_run:
                state_dir.mkdir(parents=True, exist_ok=True)
                os.chmod(state_dir, 0o700)
                atomic_write_json(state_dir / "last_run.json", report, mode=0o600)
                if suite_exit_code != 0:
                    append_failure_history(state_dir / "failure_history.json", report, mode=0o600)
                    report["notification"] = dispatch_failure_notification(
                        report, config_data=config_data, enabled_override=notify_enabled
                    )
            return report
    except LockAcquisitionError:
        report = build_run_report(
            timestamp=timestamp,
            dry_run=dry_run,
            exit_code=3,
            locked_skip=True,
            checks=[],
            error="Lock held by another process",
        )
        return report
