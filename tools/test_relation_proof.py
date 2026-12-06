"""T05 AST equivalence, D04 across files and scope sensitivity to nested while."""
import ast
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_relation_proof as ev

lab = ev.engine


class Regression(unittest.TestCase):
    def test_ast_equivalence(self):
        self.assertTrue(ev.contains_expression("Источник sum((part.seconds for part in parts)).",
                                               "sum(part.seconds for part in parts)"))
        self.assertFalse(ev.contains_expression("sum(part.minutes for part in parts)", "sum(part.seconds for part in parts)"))
        self.assertTrue(ev.contains_expression("Ключ x.get(\"a\").", "x.get('a')"))

    def test_nested_while(self):
        for name, (source, end) in ev.earlier.prior.previous.FIXTURES.items():
            if not name.startswith("nested"):
                continue
            trees = {"test.py": ast.parse(source)}
            row = next(r for r in lab.lab.candidates(trees) if r.subject[2] == end)
            for boundary in ("entry", "point"):
                ob = lab.Obligation("premise", "invoked" if boundary == "entry" else "reached",
                                    "result", "conditional", "consequence", boundary, "branch", "")
                planner = Mock()
                planner.research.anchor.side_effect = lambda fn, lo, hi: dict(ref_id=str((lo,hi)), lines=[lo,hi])
                proof = lab.Proof(planner, trees, "obligation", ob)
                if boundary == "entry":
                    with self.assertRaisesRegex(lab.Gap, "entry_reachability_unproved"):
                        proof.prove(row)
                else:
                    proof.prove(row)
                    self.assertTrue(any("while" in e["expression"] and e["rule"] == "reach_given_at_point"
                                        for e in proof.exclusions))

    def test_historical(self):
        ev.earlier.regressions()
        base = ev.earlier.prior.previous
        c = next(c for c in ev.earlier.load(base.DIR / "panel.json") if c["id"] == "D04")
        q = c["q"]
        premise = q[q.index("если"):].rstrip("?")
        form = dict(condition=["first_text_second_spaces", premise], object=["branch", "Что останется"],
                    direction=["conditional", "если"], effect=["concrete_consequence", "Что останется"],
                    boundary=["entry", premise])
        src = lab.Snapshot()
        for b in (6, 12):
            out = lab.run(src, q, c["subject"], form, "obligation", b)
            self.assertEqual(out["state"], "answered")
            refs = out["claims"][-1]["refs"]
            self.assertTrue(all(any(r["path"] == p and r["start"] <= line <= r["end"] for r in refs)
                                for p, line in [(c["subject"][0], n) for n in (5,31,32,34,37,38)]
                                + [("modules/hotword_utils.py", 10)]))
        with patch.object(lab.lab, "direct_definition", return_value=None):
            out = lab.run(src, q, c["subject"], form, "obligation", 6)
        self.assertIn("concrete_transform_open", out["gaps"])
        self.assertNotEqual(out["state"], "answered")


if __name__ == "__main__":
    unittest.main()
