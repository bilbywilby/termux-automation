"""Run report builder and bounded failure history persistence."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.atomic import atomic_write_json


def build_run_report(
    timestamp: str,
    dry_run: bool,
    exit_code: int,
    locked_skip: bool,
    checks: List[Dict[str, Any]],
    error: Optional[str] = None,
    max_history: int = 100,
) -> Dict[str, Any]:
    total_count = len(checks)
    passed_count = sum(
        1 for c in checks if isinstance(c, dict) and bool(c.get("passed", False)) and not bool(c.get("skipped", False))
    )
    skipped_count = sum(1 for c in checks if isinstance(c, dict) and bool(c.get("skipped", False)))
    failed_checks = [
        str(c.get("name", "unnamed_check"))
        for c in checks
        if isinstance(c, dict) and not bool(c.get("passed", False)) and not bool(c.get("skipped", False))
    ]
    failed_count = len(failed_checks)
    report: Dict[str, Any] = {
        "timestamp": timestamp,
        "dry_run": bool(dry_run),
        "exit_code": int(exit_code),
        "locked_skip": bool(locked_skip),
        "total_count": total_count,
        "passed_count": passed_count,
        "skipped_count": skipped_count,
        "failed_count": failed_count,
        "failed_checks": failed_checks,
        "checks": checks,
    }
    if error:
        report["error"] = str(error)
    return report


def append_failure_history(
    history_path: Path,
    report: Dict[str, Any],
    mode: int = 0o600,
    max_entries: int = 100,
) -> None:
    history_path = Path(history_path)
    history_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(history_path.parent, 0o700)
    except OSError:
        pass

    entries: List[Dict[str, Any]] = []
    if history_path.is_file():
        try:
            loaded = json.loads(history_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                entries = [x for x in loaded if isinstance(x, dict)]
        except (OSError, json.JSONDecodeError):
            entries = []

    entries.append(report)
    if max_entries > 0 and len(entries) > max_entries:
        entries = entries[-max_entries:]

    atomic_write_json(history_path, entries, mode=mode)
