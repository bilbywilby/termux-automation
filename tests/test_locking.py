import json
import multiprocessing
import os
import tempfile
import time
import unittest
from pathlib import Path

from core.locking import AdvisoryLock, LockAcquisitionError


def _hold_lock_worker(lock_path_str: str, ready_file_str: str, hold_sec: float) -> None:
    lock = AdvisoryLock(Path(lock_path_str), wait_timeout=2.0)
    lock.acquire()
    Path(ready_file_str).write_text("locked", encoding="utf-8")
    try:
        time.sleep(hold_sec)
    finally:
        lock.release()


class TestAdvisoryLocking(unittest.TestCase):
    def setUp(self) -> None:
        base_tmp = os.environ.get("PREFIX")
        parent = str(Path(base_tmp) / "tmp") if base_tmp else None
        if parent:
            Path(parent).mkdir(parents=True, exist_ok=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="ta_lock_", dir=parent))

    def tearDown(self) -> None:
        for p in self.scratch.iterdir():
            try:
                p.unlink()
            except OSError:
                pass
        try:
            self.scratch.rmdir()
        except OSError:
            pass

    def test_lock_contention_and_automatic_release(self) -> None:
        lock_file = self.scratch / "test.lock"
        ready_file = self.scratch / "ready.flag"
        ctx = multiprocessing.get_context("spawn")
        proc = ctx.Process(
            target=_hold_lock_worker,
            args=(str(lock_file), str(ready_file), 0.4),
        )
        proc.start()
        try:
            deadline = time.monotonic() + 3.0
            while not ready_file.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(ready_file.exists())

            contended = AdvisoryLock(lock_file, wait_timeout=0.05, poll_interval=0.01)
            with self.assertRaises(LockAcquisitionError):
                contended.acquire()

            meta = json.loads(lock_file.read_text(encoding="utf-8"))
            self.assertEqual(meta.get("pid"), proc.pid)
        finally:
            proc.join(timeout=5.0)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=2.0)

        reacquired = AdvisoryLock(lock_file, wait_timeout=0.5, poll_interval=0.02)
        with reacquired:
            self.assertTrue(lock_file.exists())


if __name__ == "__main__":
    unittest.main()
