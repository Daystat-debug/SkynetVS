"""Public checkpoint card boundary tests, independent of the contents of the working tree."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nav


PIN = "eda802b"


class CheckpointTests(unittest.TestCase):
    def test_accepted_result_and_source(self):
        rows = nav.checkpoint_context(PIN, "core-0.28")
        self.assertIn("Отчёт fc54bcf201e9f6d8c58779ab2124934bf1c6a8c7", rows)
        self.assertIn("Исследованный код 0d7aa6b27696cedaa2708e50c98bba6f16dccbf2", rows)
        self.assertTrue(rows[-1].endswith("tools/eval_real_inquiry.py final verify"))

    def test_unknown_key_reads_only_public_register(self):
        for key in ("core-0.29", "../unknown", "HEAD:unknown"):
            with self.subTest(key=key), patch.object(nav, "git", wraps=nav.git) as git:
                rows = nav.checkpoint_context(PIN, key)
                self.assertEqual(len(rows), 1)
                self.assertIn("неизвестно", rows[0])
                self.assertEqual([c.args[-1] for c in git.call_args_list if c.args[0]=="ls-tree"],
                                 [nav.ACCEPTANCE])
                self.assertFalse(any(key in c.args for c in git.call_args_list))

    def test_no_register_at_historical_version(self):
        with self.assertRaisesRegex(ValueError, "нет разрешённого документа"):
            nav.checkpoint_context("fc54bcf", "core-0.28")

    def test_invalid_snapshot_expression(self):
        with patch.object(nav, "git") as git, self.assertRaises(ValueError):
            nav.checkpoint_context("HEAD:private", "core-0.28")
        git.assert_not_called()

    def test_corrupt_catalog_and_missing_reference(self):
        original = nav.git
        def wrong_identity(*args):
            data = original(*args)
            if args[0]=="ls-tree" and args[-1]==nav.ACCEPTANCE:
                return data.replace(nav.ACCEPTANCE_BLOB.encode(), b"0"*40)
            return data
        with patch.object(nav, "git", wrong_identity), self.assertRaisesRegex(ValueError, "Идентичность"):
            nav.checkpoint_context(PIN, "core-0.28")
        def missing_reference(*args):
            if args[0]=="ls-tree" and args[-1]=="tools/eval_real_inquiry.py":
                return b""
            return original(*args)
        with patch.object(nav, "git", missing_reference), self.assertRaisesRegex(ValueError, "нет разрешённого"):
            nav.checkpoint_context(PIN, "core-0.28")


if __name__=="__main__":
    unittest.main()
