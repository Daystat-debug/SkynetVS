"""Controlled structural checks, separate from the real-question panel."""
import ast
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import skynet_behavior_witness as lab


class WitnessTests(unittest.TestCase):
    def setUp(self):
        tree=ast.parse("""
class Queue:
    def put(self, count):
        if count > 30:
            self.stop()
            return False
        else:
            self.append(count)
        try:
            self.flush()
        except OSError:
            self.clear()
""")
        self.rows=lab.catalog({"sample.py":tree})
        self.branch=next(w for w in self.rows if w.kind=="branch")

    def test_suite_and_owner(self):
        self.assertEqual("put",self.branch.fn.node.name)
        self.assertEqual(["self.stop()","return False"],[ast.unparse(n) for n in self.branch.effects])
        self.assertFalse(self.branch.exhaustive)

    def test_handler(self):
        handler=next(w for w in self.rows if w.kind=="handler")
        self.assertEqual(("OSError","self.clear()"),
                         (ast.unparse(handler.trigger),ast.unparse(handler.effects[0])))

    def test_opposed_literal(self):
        self.assertFalse(lab.premise_supported("Что если больше 99?", "if count exceeds 30",self.branch))
        self.assertTrue(lab.premise_supported("Что если больше 30?", "if count exceeds 30",self.branch))

    def test_query_order_is_stable(self):
        a=lab.rank("count exceeds 30", "", self.rows)
        b=lab.rank("30 count exceeds", "", self.rows)
        self.assertEqual([(s,w.identity()) for s,w,*_ in a],[(s,w.identity()) for s,w,*_ in b])


if __name__=="__main__":
    unittest.main()
