import json
import unittest
from pathlib import Path


class TestChecksConfig(unittest.TestCase):
    def test_home_space_check_uses_threshold_module(self) -> None:
        root = Path(__file__).resolve().parent.parent
        config = json.loads(
            (root / "config" / "checks.json").read_text(encoding="utf-8")
        )
        matches = [
            check
            for check in config.get("checks", [])
            if isinstance(check, dict) and check.get("name") == "home_space_check"
        ]
        self.assertEqual(len(matches), 1)
        command = matches[0]["command"]
        self.assertEqual(command[:3], ["python3", "-m", "core.disk_check"])
        self.assertIn("--target", command)
        self.assertIn("$HOME", command)
        self.assertIn("--warn-pct", command)
        self.assertIn("85", command)
        self.assertIn("--crit-pct", command)
        self.assertIn("95", command)


if __name__ == "__main__":
    unittest.main()
