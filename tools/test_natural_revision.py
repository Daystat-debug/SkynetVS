import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_natural_revision as exp

old, nat = exp.old, exp.natural


class Calibration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        fixture = old.old.read(old.prior.DIR/"acquisition.json")
        self.ws = old.prior.Workspace(self.tmp.name,dict(fixture,projects=["test"]))
        self.root = self.ws.source("test","original")[0]
        self.q = "Где записано «Канал открыт»? Где записано «Маяк погашен»?"

    def test_incomplete_continuation(self):
        for failure in ("tool_error","deadline","cannot_start"):
            p = nat.Conversation(self.root,self.q)
            before = p.answer()["parts"][0]
            p.receive("Для второго нужны аргументы.")
            with patch.object(nat.loop,"investigate",side_effect=nat.loop.host.Rejected(failure)) as run:
                out = p.finish()
            run.assert_called_once()
            self.assertEqual((out["state"],out["reason"]),("partial","continuation_incomplete:"+failure))
            self.assertEqual(out["parts"][0],before)
            self.assertFalse(out["parts"][1]["direct"])
            with self.assertRaises(ValueError):
                p.finish()

    def test_changed_or_corrupt(self):
        p = nat.Conversation(self.root,self.q)
        self.ws.source("test","shift")
        self.assertEqual(p.finish()["parts"],[])
        p = nat.Conversation(self.root,self.q)
        ref=next(iter(p.bank.values()))[0]["refs"][0]
        ref["id"]="invalid"
        self.assertEqual(p.finish()["parts"],[])

    def test_natural_scope_and_confirmation(self):
        ctx=exp.context("test",{"стенд":"запасной"})
        s=old.d.Dialogue(self.root,"list")
        s.start("Где записано шлюз открыт?")
        offer,_=exp.terms.propose(s,ctx,"В проекте шлюз означает канал.")
        self.assertIsNotNone(offer)
        self.assertEqual((offer.alias,offer.meaning,offer.scope),("шлюз","канал",()))
        self.assertEqual(exp.terms.admit(None,ctx,s,"c",offer,None)[0],"no_user_confirmation")
        for reply in ("Сегодня шлюз означает канал.","Только на новом стенде шлюз означает канал."):
            self.assertIsNone(exp.terms.propose(s,ctx,reply)[0])

    def test_r7_historical(self):
        self.ws.plan["functions"]=old.old.read(old.DIR/"source.json")
        self.ws.state.clear()
        root,targets,offset=self.ws.source("test","original")
        r=next(r for r in old.old.read(old.DIR/"final.json") if r["id"]=="R7")
        p=nat.Conversation(root,r["q"])
        p.receive("Замени первый объект на «Стекло размечено».")
        out=p.finish()
        score=old.score(out,r["final"],targets,nat.loop.read_head(root)[0],root,offset)
        print("historical R7:",p.decisions,score["facts"],score["full"])
        self.assertEqual(p.target(p.slots[1]),"Стекло размечено")
        self.assertTrue(score["full"])


if __name__=="__main__":
    unittest.main()
