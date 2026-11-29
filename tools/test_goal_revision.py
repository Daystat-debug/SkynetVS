from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_goal_revision as lab


class GoalControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.workspace=lab.prior.Workspace(cls.tmp.name,lab.old.read(lab.prior.DIR/"acquisition.json"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def start(self,q,source="original"):
        root,_,_=self.workspace.source("север",source)
        return lab.goals.Investigation(root,q)

    def test_clarify_kind_keeps_support_and_other_slot(self):
        plan=self.start("Где записано «Маяк погашен»? Расскажи про «Клапан закрыт».")
        before=plan.answer()
        self.assertEqual(plan.prompt()["axis"],"requirement")
        self.assertFalse(before["parts"][1]["direct"])
        after=plan.continue_task(["clarify_kind",1,"condition"])
        self.assertEqual(after["state"],"answered")
        self.assertEqual(after["parts"][0],before["parts"][0])
        self.assertTrue(after["parts"][1]["direct"])
        with self.assertRaises(ValueError):
            plan.continue_task()

    def test_stale_and_outside(self):
        plan=self.start("Где записано «Маяк включён»?")
        self.workspace.source("север","shift")
        out=plan.continue_task(["add",0,"caller"])
        self.assertEqual((out["reason"],out["parts"]),("stale_snapshot",[]))
        plan=self.start("Где записано «Маяк включён»?")
        before=plan.answer()
        out=plan.continue_task(["change_object",0,"private/other.py"])
        self.assertEqual(out,before)
        self.assertEqual(plan.history[0][0],"rejected")

    def test_keep_new_object_and_site_on_unproved_caller(self):
        plan=self.start("Где записано «Маяк включён»? Кто вызывает функцию с сообщением «закрыт»?","without_caller")
        after=plan.continue_task(["clarify_object",1,"Канал закрыт"])
        p=after["parts"][1]
        self.assertEqual((p["object"]["owner"],p["gap"],p["direct"]),("channel_gate","missing_evidence",[]))
        self.assertTrue(any(f["kind"]=="site" for f in p["claims"]))
        self.assertTrue(after["parts"][0]["direct"])


if __name__=="__main__":
    unittest.main()
