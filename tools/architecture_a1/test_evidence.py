"""Negative controls on copies of the decision stream. No application imports."""
import copy
import gzip
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import REPORT, validate


class RejectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads(gzip.decompress((REPORT / "run-1.json.gz").read_bytes()))
        validate(cls.rows)

    def setUp(self):
        self.data = copy.deepcopy(self.rows)

    def test_missing_case(self):
        self.data["trace"].pop()
        with self.assertRaisesRegex(ValueError, "missing or duplicate"):
            validate(self.data)

    def test_unreported_write(self):
        self.data["unexpected"].append("open")
        with self.assertRaisesRegex(ValueError, "external effect"):
            validate(self.data)

    def test_false_observation(self):
        event = next(e for e in self.data["trace"][0]["events"] if e["event"] == "port_return")
        event["observed_effect"] = True
        with self.assertRaisesRegex(ValueError, "pair/0"):
            validate(self.data)

    def test_hidden_negative_dispatch(self):
        row = next(r for r in self.data["trace"] if r["id"] == "pair/15")
        row["events"] = [e for e in row["events"] if e["event"] != "dispatch"]
        with self.assertRaisesRegex(ValueError, "pair/15"):
            validate(self.data)

    def test_changed_deadline(self):
        self.data["raw_nlu"][112]["slots"]["due_at_epoch"] += 1
        with self.assertRaisesRegex(ValueError, "reminder clock"):
            validate(self.data)

    def test_no_expiry(self):
        row = next(r for r in self.data["trace"] if r["id"] == "repeat/late")
        row["events"].append(dict(event="dispatch", port="actions", intent="MUSIC_PLAY"))
        with self.assertRaisesRegex(ValueError, "virtual time"):
            validate(self.data)

    def test_lost_error(self):
        row = next(r for r in self.data["trace"] if r["id"] == "fault")
        row["events"] = [e for e in row["events"] if e["event"] != "service_error"]
        with self.assertRaisesRegex(ValueError, "fault"):
            validate(self.data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
