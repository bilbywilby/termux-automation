import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.atomic import atomic_write_json, atomic_write_text


class TestAtomicWrites(unittest.TestCase):
    def setUp(self) -> None:
        base_tmp = os.environ.get("PREFIX")
        parent = str(Path(base_tmp) / "tmp") if base_tmp else None
        if parent:
            Path(parent).mkdir(parents=True, exist_ok=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="ta_atomic_", dir=parent))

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

    def test_atomic_write_json_and_mode_0600(self) -> None:
        target = self.scratch / "state" / "report.json"
        atomic_write_json(target, {"ok": True, "count": 2}, mode=0o600)
        self.assertTrue(target.exists())
        mode = stat.S_IMODE(os.stat(target).st_mode)
        self.assertEqual(mode, 0o600)
        loaded = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(loaded, {"ok": True, "count": 2})

    def test_atomic_write_cleanup_on_replace_failure(self) -> None:
        target = self.scratch / "initial.txt"
        atomic_write_text(target, "original", mode=0o600)
        with mock.patch("core.atomic.os.replace", side_effect=OSError("simulated failure")):
            with self.assertRaises(OSError):
                atomic_write_text(target, "replacement", mode=0o600)
        self.assertEqual(target.read_text(encoding="utf-8"), "original")
        leftovers = [p for p in self.scratch.iterdir() if p.name != "initial.txt"]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
