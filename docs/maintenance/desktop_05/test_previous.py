"""Exercise unchanged Desktop 0.4 download tests with a future-version offer for 0.5."""
from pathlib import Path
import runpy
import unittest

old = runpy.run_path(str(Path(__file__).resolve().parents[1]/"desktop_04/test_policy.py"))


class DownloadPolicy(old["PolicyTests"]):
    def setUp(self):
        super().setUp()
        self.fields["version"] = "0.5.10"


if __name__ == "__main__":
    unittest.main(verbosity=2)
