from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_context_memory as lab


class Controls(unittest.TestCase):
    def test_scoped_writer_and_switch(self):
        ctx=lab.policy.Context()
        ctx.update([["open","a"],["set","zone","b"],["challenge","объект"]])
        with self.assertRaises(ValueError):
            lab.Teaching(None,ctx,{"zone":"other"})
        ctx.update([["open","c"]])
        self.assertEqual((ctx.facets,ctx.disputed),({},set()))

    def test_failure_after_real_continuation(self):
        plan=dict(base="c0914959d696ccb1f8dd58456fbb3e1e4f9a7715",projects=["p"],
                  functions=[["sample_gate","Мотор включён","Мотор выключен"],["sample_lamp","Лампа горит","Лампа погасла"]])
        ctx=lab.policy.Context()
        ctx.update([["open","p"]])
        with tempfile.TemporaryDirectory() as tmp:
            workspace=lab.Workspace(tmp,plan)
            root,_,_=workspace.source("p","without_caller")
            sess=lab.d.Dialogue(root,"list")
            q="Где записано «Лампа горит»? Кто вызывает функцию с сообщением привод включён?"
            first,_=sess.start(q)
            self.assertTrue(first["parts"][0]["direct"])
            ix=next(i for i,j in enumerate(sess.pending["shown"]) if sess.cards[j][0]=="Мотор включён")
            log=dict(mode="apply",selection={"used":["control"]})
            result,branch,steps=lab.policy.apply(sess,ix,log)
            self.assertEqual(log["reason"],"continuation_exhausted")
            self.assertGreater(steps,0)
            self.assertIsNone(branch)
            self.assertEqual(first,result)
            with self.assertRaises(ValueError):
                sess.resume("#1")

    def test_stale_snapshot_withholds_old_receipts(self):
        plan=dict(base="c0914959d696ccb1f8dd58456fbb3e1e4f9a7715",projects=["p"],
                  functions=[["sample_gate","Мотор включён","Мотор выключен"]])
        with tempfile.TemporaryDirectory() as tmp:
            workspace=lab.Workspace(tmp,plan)
            root,_,_=workspace.source("p","original")
            sess=lab.d.Dialogue(root,"list")
            sess.start("Где записано привод включён?")
            workspace.source("p","shift")
            out,branch,_=lab.policy.apply(sess,0,dict(mode="apply"))
            self.assertEqual((out["reason"],out["parts"],branch),("stale_snapshot",[],None))


if __name__=="__main__":
    unittest.main()
