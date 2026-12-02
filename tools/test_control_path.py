import ast
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import skynet_control_path as lab
import eval_real_inquiry as fixture


class ControlProof(unittest.TestCase):
    def run_case(self, code, target, mode="path"):
        tree=ast.parse(code)
        fn, node=lab.locate(tree,target,"test.py")
        planner=lab.Planner(Mock(),mode)
        planner.step=Mock()
        planner.research.anchor=lambda fn,a,b: {"ref_id":str((a,b)), "lines":[a,b]}
        planner.segment(fn,node)
        return planner

    def test_nested_exit_needs_disjunction(self):
        p=self.run_case("def f(a,b):\n if a:\n  if b:\n   return 0\n x=2",5)
        self.assertEqual("(НЕ (a) ИЛИ НЕ (b))",p.rows[0]["key"][-1])
        self.assertEqual(3,len(p.rows[0]["anchors"]))

    def test_quantified_and_current_iterations(self):
        p=self.run_case("def f(xs):\n for x in xs:\n  if x < 0:\n   raise ValueError\n  log(x)",5)
        self.assertEqual(["iteration","loop_previous","pass"],[r["key"][2] for r in p.rows])

    def test_loop_with_break_is_incomplete(self):
        p=self.run_case("def f(xs):\n for x in xs:\n  if x: break\n log(1)",4)
        self.assertIn("complex_loop_exit",p.gaps)

    def test_else_and_rejoined_branches(self):
        p=self.run_case("def f(a,b):\n if a: one()\n else: two()\n if b: one()\n else:\n  two()",6)
        self.assertEqual([["test.py",4,"branch",False]],[r["key"] for r in p.rows])

    def test_semicolon_ambiguity(self):
        with self.assertRaises(lab.Gap):
            lab.locate(ast.parse("def f():\n a=1; b=2"),2,"x.py")

    def test_exit_in_other_owner(self):
        p=self.run_case("def f():\n def g():\n  return 3\n x=1",4)
        self.assertFalse(p.rows or p.gaps)

    def test_try_and_assertions(self):
        p=self.run_case("def f():\n try:\n  return foo()\n except OSError: pass\n x=1",5)
        self.assertIn("compound_control",p.gaps)
        with self.assertRaises(lab.Gap):
            self.run_case("def f():\n assert foo()\n x=1",3)


class HostBoundary(unittest.TestCase):
    def test_denied_source_and_altered_locator(self):
        with fixture.workspace() as (root,src):
            denied=lab.investigate(root,lab.Subject("../private.py",1))
            self.assertFalse(denied["claims"])
            self.assertEqual("outside_profile_or_invalid_subject",denied["reason"])
            path=fixture.PREFIX+fixture.FILES["C"]
            ref=lab.host.lab.cli.calls.cited(src,path,48,48)
            lab.host.checked_item(src,ref)
            with self.assertRaises(lab.host.Rejected):
                lab.host.checked_item(src,dict(ref,commit="0"*40))

    def test_stale_snapshot_before_publication(self):
        with fixture.workspace() as (root,_):
            verify=lab.host.verify_snapshot
            def expired(*args):
                result=verify(*args)
                git=fixture.old.fixtures.ev.pilot.git
                git("-C",str(root),"update-ref","--no-deref","HEAD",lab.prior.previous.BASE+"^")
                return result
            with patch.object(lab.host,"verify_snapshot",expired):
                out=lab.investigate(root,lab.Subject(fixture.PREFIX+fixture.FILES["C"],50))
            self.assertEqual(("failed","stale_snapshot",[]),(out["state"],out["reason"],out["claims"]))


if __name__=="__main__":
    unittest.main()
