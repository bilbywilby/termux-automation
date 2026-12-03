import unittest

from core.disk_check import evaluate_disk_usage


class TestDiskThresholds(unittest.TestCase):
    def test_ok_below_warn_threshold(self) -> None:
        sample = (
            "Filesystem 512-blocks Used Available Capacity Mounted on\n"
            "/dev/block/dm-66 200000000 140000000 60000000 70% /data/user/0\n"
        )
        status, code, pct, mount, msg = evaluate_disk_usage(
            target_path="/data/user/0",
            warn_pct=85,
            crit_pct=95,
            df_output=sample,
        )
        self.assertEqual(status, "OK")
        self.assertEqual(code, 0)
        self.assertEqual(pct, 70)
        self.assertEqual(mount, "/data/user/0")
        self.assertIn("70%", msg)

    def test_warn_between_warn_and_crit_thresholds(self) -> None:
        sample = (
            "Filesystem 512-blocks Used Available Capacity Mounted on\n"
            "/dev/block/dm-66 200000000 176000000 24000000 88% /data/user/0\n"
        )
        status, code, pct, _, msg = evaluate_disk_usage(
            target_path="/data/user/0",
            warn_pct=85,
            crit_pct=95,
            df_output=sample,
        )
        self.assertEqual(status, "WARN")
        self.assertEqual(code, 0)
        self.assertEqual(pct, 88)
        self.assertIn("DISK WARN", msg)

    def test_crit_at_or_above_crit_threshold(self) -> None:
        sample = (
            "Filesystem 512-blocks Used Available Capacity Mounted on\n"
            "/dev/block/dm-66 229163176 227969104 931928 100% /data/user/0\n"
        )
        status, code, pct, _, msg = evaluate_disk_usage(
            target_path="/data/user/0",
            warn_pct=85,
            crit_pct=95,
            df_output=sample,
        )
        self.assertEqual(status, "CRIT")
        self.assertEqual(code, 1)
        self.assertEqual(pct, 100)
        self.assertIn("DISK CRIT", msg)

    def test_invalid_threshold_ordering_raises(self) -> None:
        sample = (
            "Filesystem 512-blocks Used Available Capacity Mounted on\n"
            "/dev/block/dm-66 200000000 100000000 100000000 50% /data/user/0\n"
        )
        with self.assertRaises(ValueError):
            evaluate_disk_usage("/data/user/0", warn_pct=95, crit_pct=85, df_output=sample)


if __name__ == "__main__":
    unittest.main()
