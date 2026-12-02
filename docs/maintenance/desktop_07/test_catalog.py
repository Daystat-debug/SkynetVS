"""Negative publication tests. No signing material, server or writable real catalog."""
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "server/local"))
from prepare_catalog import prepare


class CatalogTests(unittest.TestCase):
    @patch("prepare_catalog.time.time", return_value=1796238374)
    def test_bad_zip_never_appears_in_catalog(self, _clock):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            invalid = root / "bad.zip"
            invalid.write_bytes(b"synthetic mismatched package")
            with self.assertRaisesRegex(ValueError, "digest"):
                prepare(invalid, root / "catalog")
            self.assertFalse((root / "catalog").exists())

    def test_expired_decision_cannot_be_renewed_by_staging(self):
        with tempfile.TemporaryDirectory() as directory, patch("prepare_catalog.time.time", return_value=2000000000):
            root = Path(directory)
            with self.assertRaisesRegex(ValueError, "validity"):
                prepare(root / "package.zip", root / "catalog")
            self.assertFalse((root / "catalog").exists())

    @patch("prepare_catalog.time.time", return_value=1796238374)
    def test_foreign_catalog_is_not_overwritten(self, _clock):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / "foreign"
            marker.write_bytes(b"unchanged")
            with self.assertRaisesRegex(ValueError, "occupied"):
                prepare(root / "package.zip", root)
            self.assertEqual(marker.read_bytes(), b"unchanged")


if __name__ == "__main__":
    unittest.main(verbosity=2)
