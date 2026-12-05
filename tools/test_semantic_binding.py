"""Role orientation, privilege boundary and proof loss on an unresolved normalizer."""
import ast
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_semantic_binding as ev

lab = ev.lab


class Obligations(unittest.TestCase):
    def test_operator_belongs_to_input(self):
        tree = ast.parse("def choose(left, right):\n if not left and right: return 'taken'\n return 'other'")
        trees = {"units.py": tree}
        r = next(r for r in lab.candidates(trees) if r.kind == "guard")
        edge = lab.edge(r, trees)
        def check(operand):
            return edge.matches(lab.Meaning("units","choose","empty",operand,"effect","text"))
        self.assertTrue(all(check("left").values()))
        self.assertFalse(check("right")["input"])

    def test_flat_and_structured_content(self):
        q = "В очереди что выдаётся, если пакет пуст?"
        tags = dict(domain=["queue","очереди"], entity=["packet","пакет"],
                    input=["empty packet","пакет пуст"], relation=["effect","если"], result=["any","что"])
        m = lab.Meaning.from_spans(q,tags)
        self.assertTrue(all(v[0] in m.plain() for v in tags.values()))
        with self.assertRaises(ValueError):
            lab.Meaning.from_spans(q, dict(tags, entity=["packet","скрытый ответ"]))
        with self.assertRaises(ValueError):
            lab.investigate(None,q,"roles",meaning=m,address=["file","function",1])
        with self.assertRaises(ValueError):
            lab.investigate(None,q,"text",meaning=m)

    def test_missing_binding_holds_completeness(self):
        import json
        case = next(c for c in json.loads((ev.previous.DIR/"panel.json").read_bytes()) if c["id"]=="D04")
        with patch.object(lab,"direct_definition",return_value=None):
            out = lab.investigate(ev.Snapshot(),case["q"],"known",address=case["subject"])
        self.assertEqual(out["state"],"partial")
        self.assertTrue(any("unresolved" in g for g in out["gaps"]))


if __name__ == "__main__":
    unittest.main()
