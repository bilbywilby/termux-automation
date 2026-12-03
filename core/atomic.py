"""Atomic file writes using same-directory temporary files and os.replace."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def atomic_write_bytes(target_path: Path, data: bytes, mode: int = 0o600) -> Path:
    """Write bytes atomically via a temp file in target_path.parent + os.replace."""
    target = Path(target_path).expanduser()
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    os.chmod(parent, 0o700)

    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        view = memoryview(data)
        total_written = 0
        while total_written < len(data):
            written = os.write(fd, view[total_written:])
            if written <= 0:
                raise OSError("Short write while writing atomic file")
            total_written += written
        os.fsync(fd)
        os.close(fd)
        fd = -1
        os.replace(str(tmp_path), str(target))
        return target
    except BaseException:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def atomic_write_text(target_path: Path, text: str, mode: int = 0o600) -> Path:
    """Write UTF-8 text atomically in the target directory."""
    return atomic_write_bytes(target_path, text.encode("utf-8"), mode=mode)


def atomic_write_json(target_path: Path, payload: Any, mode: int = 0o600) -> Path:
    """Serialize JSON atomically in the target directory."""
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    return atomic_write_text(target_path, rendered, mode=mode)
