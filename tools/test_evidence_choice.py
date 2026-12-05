"""Focused regressions for relevance, proof polarity, requested object and privilege."""
import ast
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skynet_evidence_choice as engine


class Obligations(unittest.TestCase):
    def inspect(self, source, kind, event, operand, result):
        trees = {"units.py": ast.parse(source)}
        row = next(r for r in engine.lab.candidates(trees) if r.kind == kind)
        edge = engine.lab.edge(row, trees)
        meaning = engine.lab.Meaning("units", "item", event, operand,
                                     "effect" if kind == "guard" else "derive", result)
        planner = Mock()
        planner.research.anchor.side_effect = lambda fn, lo, hi: dict(ref_id=f"{fn.path}/{lo}/{hi}")
        return engine.inspect_edge(edge, meaning, trees, planner)["roles"]

    def test_polarity_requires_same_operand(self):
        src = "def units(item):\n if not item: return 1\n return 2"
        self.assertEqual(self.inspect(src, "guard", "present", "item", "number")["input"]["status"], "contradicted")
        self.assertEqual(self.inspect(src, "guard", "present", "other", "number")["input"]["status"], "unknown")

    def test_membership_object(self):
        roles = self.inspect("ITEMS = {'a', 'b'}\ndef units(item):\n return item in ITEMS",
                             "table", "membership", "item", "collection")
        self.assertEqual(roles["result"]["basis"], "membership_collection")
        self.assertEqual(len(roles["result"]["anchors"]), 2)

    def test_address_rejected_for_selectors(self):
        for mode in engine.MODES[:-1]:
            with self.assertRaises(ValueError):
                engine.run(None, "q", None, 6, mode, ["file", "operation", 1])


if __name__ == "__main__":
    unittest.main()
