"""Pre-panel checks for role binding, evidence, budget and unsupported control."""
import ast
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_subject_inquiry as ev

lab = ev.lab
FIXTURE = """
FIRST = {"green", "lime"}
SECOND = {"red"}
def fold(s):
    return " ".join((s or "").lower().split())
def permitted(s):
    return fold(s) in FIRST
def refused(s):
    return fold(s) in SECOND
"""


class SubjectTest(unittest.TestCase):
    def tables(self, code=FIXTURE):
        return [r for r in lab.catalog({"fixture.py": ast.parse(code)}) if r.table]

    def test_prototype_direction(self):
        a, b = self.tables()
        query = lab.interpret("Does « RED » mean the same as «green»?")
        self.assertEqual(query.direction, "equivalence")
        first, proto = lab.compare_inputs(a, query.inputs)
        self.assertEqual((first[:2], proto[:2]), (("red", False), ("green", True)))
        with self.assertRaisesRegex(lab.ctrl.Gap, "prototype_unbound"):
            lab.compare_inputs(b, query.inputs)

    def test_no_assumption_for_unknown_helper(self):
        a, _ = self.tables(FIXTURE.replace(".lower()", ".upper()"))
        with self.assertRaises(lab.ctrl.Gap):
            lab.lookup(a, ("lime",))

    def test_objections_and_scopes(self):
        self.assertEqual(len(ev.correction()), 4)
        src = ev.Snapshot()
        ref = lab.calls.cited(src, next(iter(ev.BLOBS)), 1, 1)
        with self.assertRaises(lab.host.Rejected):
            lab.host.checked_item(src, dict(ref, excerpt_sha256="0" * 64))
        with self.assertRaises(ValueError):
            lab.investigate(src, "test", "relations", ["outside.py", "test", 4])
        for mode in lab.MODES:
            result = lab.investigate(src, "Что фактически произошло вчера?", mode)
            self.assertEqual((result["claims"], result["reason"]), ([], "observation_required"))


if __name__ == "__main__":
    unittest.main()
