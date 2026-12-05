from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_episode_memory as lab

m = lab.memory


class Admission(unittest.TestCase):
    def test_order_negation_ambiguity(self):
        lex = {("поле",):{("контакт",)}}
        self.assertEqual(m.translate(("не","поле"),lex)[0],("не","контакт"))
        self.assertEqual(m.translate(("поле","не"),lex)[0],("контакт","не"))
        lex[("поле","связи")] = {("другое",)}
        self.assertEqual(m.translate(("поле","связи"),lex)[2],"overlapping_terms")
        lex[("поле",)].add(("антенна",))
        self.assertIsNone(m.translate(("поле",),lex)[0])

    def test_cap_and_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"experience.sqlite"
            with closing(sqlite3.connect(path)) as conn:
                store = m.Store(conn)
                for i in range(m.LIMIT):
                    store.append(dict(id=str(i)))
                with self.assertRaises(ValueError):
                    store.append(dict(id="overflow"))
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as conn:
                self.assertEqual(len(lab.AsOf(conn,2).records()),2)
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute("DELETE FROM episodes")

    def test_current_host_overrides_memory(self):
        with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect(":memory:")) as conn:
            root = lab.clone(tmp)
            plan = dict(base="775abc57aef35cf7e5b7b6c2059ce83a68d274e6",
                        functions=[["bench_notice","Клапан открыт","Клапан закрыт"]])
            lab.fixture(root,plan,"original")
            store = m.Store(conn)
            q = "Где записано вентиль открыт?"
            session = lab.d.Dialogue(root,"list")
            _,prompt = session.start(q)
            event,_ = m.acquire(store,"control",session,lab.explicit(prompt,"Клапан открыт"),
                                terms=[["вентиль","Клапан"]])
            self.assertEqual(event["admission"],"scoped_convention")
            session = lab.d.Dialogue(root,"list")
            session.start(q)
            index,_ = m.nominate(store.records(),session,"exact")
            self.assertIsNotNone(index)
            lab.fixture(root,plan,"shift")
            answer,_,_ = m.apply(store,session,"exact")
            self.assertEqual(answer["reason"],"stale_snapshot")
            self.assertFalse(answer["parts"])
            session = lab.d.Dialogue(root,"list")
            session.start("Где записано вентиль открыт в private/other.py?")
            out,log,_ = m.apply(store,session,"terms")
            self.assertEqual(out["reason"],"out_of_scope")
            self.assertEqual(log["used"],[])


if __name__=="__main__":
    unittest.main()
