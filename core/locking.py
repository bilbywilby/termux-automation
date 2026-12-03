"""Advisory file locking using fcntl.flock with diagnostic PID metadata."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


class LockAcquisitionError(TimeoutError):
    """Raised when an advisory lock cannot be acquired before timeout."""


class AdvisoryLock:
    """Non-blocking / bounded-wait advisory lock backed by fcntl.flock."""

    def __init__(self, lock_path: Path, wait_timeout: float = 0.0, poll_interval: float = 0.05) -> None:
        self.lock_path = Path(lock_path).expanduser()
        self.wait_timeout = max(0.0, float(wait_timeout))
        self.poll_interval = max(0.005, float(poll_interval))
        self._fd: Optional[int] = None

    def acquire(self) -> None:
        if self._fd is not None:
            return
        parent = self.lock_path.parent
        parent.mkdir(parents=True, exist_ok=True)
        os.chmod(parent, 0o700)

        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        os.chmod(str(self.lock_path), 0o600)
        deadline = time.monotonic() + self.wait_timeout

        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fd = fd
                self._write_metadata(fd)
                return
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EACCES):
                    os.close(fd)
                    raise
                if time.monotonic() >= deadline:
                    os.close(fd)
                    raise LockAcquisitionError(f"Lock busy: {self.lock_path}") from exc
                time.sleep(min(self.poll_interval, max(0.0, deadline - time.monotonic())))

    def _write_metadata(self, fd: int) -> None:
        meta = {
            "pid": os.getpid(),
            "acquired_at": datetime.now(timezone.utc).isoformat(),
        }
        raw = (json.dumps(meta, sort_keys=True) + "\n").encode("utf-8")
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, raw)
        os.fsync(fd)

    def release(self) -> None:
        if self._fd is None:
            return
        fd = self._fd
        self._fd = None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def __enter__(self) -> "AdvisoryLock":
        self.acquire()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.release()


from contextlib import contextmanager
import fcntl
import time
from typing import Iterator, Optional

try:
    LockAcquisitionError
except NameError:
    class LockAcquisitionError(RuntimeError):
        """Raised when an advisory file lock cannot be acquired."""


@contextmanager
def acquire_file_lock(
    lock_path: os.PathLike[str] | str,
    blocking: bool = True,
    timeout: Optional[float] = 0.0,
) -> Iterator[None]:
    path = Path(lock_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass

    fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass

    deadline = None if timeout is None else (time.monotonic() + max(0.0, float(timeout)))
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if not blocking:
                    raise LockAcquisitionError(f"Lock busy: {path}") from exc
                if deadline is not None and time.monotonic() >= deadline:
                    raise LockAcquisitionError(f"Timed out waiting for lock: {path}") from exc
                time.sleep(0.02)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
