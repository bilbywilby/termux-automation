"""Configurable disk capacity evaluator for Termux / BusyBox / POSIX df -P."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from typing import List, Optional, Tuple


def parse_df_p_used_pct(df_output: str, target_path: str) -> Tuple[int, str]:
    """Return (used_pct, mount_point) from `df -P <target>` output."""
    lines = [line.strip() for line in df_output.splitlines() if line.strip()]
    if len(lines) < 2:
        raise ValueError("Missing data row in df -P output")

    data_line = lines[-1]
    parts = data_line.split()
    if len(parts) < 6:
        raise ValueError(f"Unexpected df -P column count in line: {data_line!r}")

    capacity_token = parts[4].strip()
    mount_point = parts[5].strip()
    if not capacity_token.endswith("%"):
        raise ValueError(f"Missing '%' suffix on capacity field: {capacity_token!r}")

    raw_num = capacity_token[:-1]
    if not raw_num.isdigit():
        raise ValueError(f"Non-integer capacity percentage for {target_path}: {capacity_token!r}")

    used_pct = int(raw_num)
    if used_pct < 0 or used_pct > 100:
        raise ValueError(f"Out-of-range capacity percentage {used_pct} for {target_path}")

    return used_pct, mount_point


def evaluate_disk_usage(
    target_path: str,
    warn_pct: int = 85,
    crit_pct: int = 95,
    df_output: Optional[str] = None,
) -> Tuple[str, int, int, str, str]:
    """Evaluate disk usage against warn_pct and crit_pct.

    Returns: (status, exit_code, used_pct, mount_point, message)
    status is one of: 'OK', 'WARN', 'CRIT'.
    """
    resolved_target = os.path.expandvars(os.path.expanduser(target_path))
    if warn_pct < 0 or crit_pct < 0 or warn_pct > crit_pct or crit_pct > 100:
        raise ValueError(f"Invalid thresholds: warn_pct={warn_pct}, crit_pct={crit_pct}")

    if df_output is None:
        df_bin = shutil.which("df") or "df"
        proc = subprocess.run(
            [df_bin, "-P", resolved_target],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"df -P failed ({proc.returncode}) for {resolved_target}: {err}")
        df_output = proc.stdout

    used_pct, mount_point = parse_df_p_used_pct(df_output, resolved_target)
    if used_pct >= crit_pct:
        msg = f"DISK CRIT: {resolved_target} ({mount_point}) at {used_pct}% (>= crit {crit_pct}%)"
        return "CRIT", 1, used_pct, mount_point, msg
    if used_pct >= warn_pct:
        msg = f"DISK WARN: {resolved_target} ({mount_point}) at {used_pct}% (>= warn {warn_pct}%)"
        return "WARN", 0, used_pct, mount_point, msg

    msg = f"DISK OK: {resolved_target} ({mount_point}) at {used_pct}% (warn {warn_pct}%, crit {crit_pct}%)"
    return "OK", 0, used_pct, mount_point, msg


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate disk usage against warning and critical thresholds")
    parser.add_argument("--target", default=os.environ.get("TA_DISK_TARGET", os.environ.get("HOME", ".")))
    parser.add_argument("--warn-pct", type=int, default=int(os.environ.get("TA_DISK_WARN_PCT", "85")))
    parser.add_argument("--crit-pct", type=int, default=int(os.environ.get("TA_DISK_CRIT_PCT", "95")))
    args = parser.parse_args(argv)

    try:
        status, exit_code, _, _, message = evaluate_disk_usage(
            target_path=args.target,
            warn_pct=args.warn_pct,
            crit_pct=args.crit_pct,
        )
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"DISK ERROR: {exc}", file=sys.stderr)
        return 1

    if status == "CRIT":
        print(message, file=sys.stderr)
    else:
        print(message)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
