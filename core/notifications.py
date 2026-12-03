"""Failure-only notification dispatcher (disabled by default)."""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any, Dict, List, Optional

_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off", ""}


def parse_bool_env(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    norm = raw.strip().lower()
    if norm in _TRUTHY:
        return True
    if norm in _FALSY:
        return False
    return default


def resolve_notifications_enabled(
    config_data: Optional[Dict[str, Any]] = None,
    override: Optional[bool] = None,
) -> bool:
    """Resolve whether notifications are enabled. Defaults strictly to False."""
    if override is not None:
        return bool(override)

    env_val = os.environ.get("TA_NOTIFY_ENABLED")
    if env_val is not None:
        return parse_bool_env("TA_NOTIFY_ENABLED", default=False)

    if isinstance(config_data, dict):
        notif_cfg = config_data.get("notifications")
        if isinstance(notif_cfg, dict) and isinstance(notif_cfg.get("enabled"), bool):
            return notif_cfg["enabled"]

    return False


def build_termux_notification_cmd(
    report: Dict[str, Any],
    notif_cfg: Optional[Dict[str, Any]] = None,
    binary: str = "termux-notification",
) -> List[str]:
    cfg = notif_cfg if isinstance(notif_cfg, dict) else {}
    title = str(cfg.get("title") or "termux-automation failure")
    notif_id = str(cfg.get("id") or "termux-automation-failure")

    failed_names = [
        str(item.get("name", "unknown"))
        for item in report.get("checks", [])
        if isinstance(item, dict) and not item.get("passed", False) and not item.get("skipped", False)
    ]
    failed_count = int(report.get("failed_count", len(failed_names)))
    ts = str(report.get("timestamp", ""))

    if failed_names:
        summary = f"Failed ({failed_count}): {', '.join(failed_names)}"
    else:
        summary = f"Run failed (exit_code={report.get('exit_code', 1)}, failed_count={failed_count})"

    content = f"{summary} @ {ts}".strip()
    return [binary, "--id", notif_id, "--title", title, "--content", content]


def dispatch_failure_notification(
    report: Dict[str, Any],
    config_data: Optional[Dict[str, Any]] = None,
    enabled_override: Optional[bool] = None,
    timeout_sec: float = 5.0,
) -> Dict[str, Any]:
    """Send a notification only when enabled and the run recorded failures."""
    cfg = config_data if isinstance(config_data, dict) else {}
    notif_cfg = cfg.get("notifications") if isinstance(cfg.get("notifications"), dict) else {}
    enabled = resolve_notifications_enabled(cfg, override=enabled_override)

    if not enabled:
        return {"sent": False, "enabled": False, "reason": "disabled", "provider": "termux-notification"}

    if bool(report.get("dry_run", False)):
        return {"sent": False, "enabled": True, "reason": "dry_run", "provider": "termux-notification"}

    if bool(report.get("locked_skip", False)) or int(report.get("exit_code", 0)) == 3:
        return {"sent": False, "enabled": True, "reason": "locked_skip", "provider": "termux-notification"}

    failed_count = int(report.get("failed_count", 0))
    exit_code = int(report.get("exit_code", 0))
    if failed_count <= 0 and exit_code == 0:
        return {"sent": False, "enabled": True, "reason": "no_failures", "provider": "termux-notification"}

    cmd_name = str(notif_cfg.get("command") or "termux-notification")
    resolved_bin = shutil.which(cmd_name)
    if not resolved_bin:
        return {
            "sent": False,
            "enabled": True,
            "reason": "unavailable",
            "provider": cmd_name,
            "error": f"{cmd_name} not found in PATH",
        }

    cmd = build_termux_notification_cmd(report, notif_cfg=notif_cfg, binary=resolved_bin)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {
            "sent": False,
            "enabled": True,
            "reason": "error",
            "provider": cmd_name,
            "error": str(exc),
        }

    if proc.returncode != 0:
        err_text = (proc.stderr or proc.stdout or f"exit status {proc.returncode}").strip()
        return {
            "sent": False,
            "enabled": True,
            "reason": "failed",
            "provider": cmd_name,
            "exit_code": proc.returncode,
            "error": err_text,
        }

    return {
        "sent": True,
        "enabled": True,
        "reason": "sent",
        "provider": cmd_name,
        "exit_code": 0,
    }
