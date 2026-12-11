"""Fast checks and deliberately corrupted copies. No new corpus measurements."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from check import owners, readzip
from collect import validate_input
from corpus import OUT, material
from evaluate import validate, metrics
from skynet_v2.interpret import interpret


def task(text, reply="", variants=None):
    return interpret(dict(text=text, reply=reply, variants=variants or [], mode="command"))


class Checks(unittest.TestCase):
    def test_positions(self):
        text = "  Пожалуйста, открой не калькулятор, а Гугл Хром!"
        p = task(text)
        self.assertEqual(p["effect"], ["OPEN_APP","chrome"])
        self.assertEqual({k:text[i:j] for k,_,_,i,j in p["spans"]},
                         dict(predicate="открой", target="Гугл Хром", exclude="калькулятор"))

    def test_context(self):
        for s in ("открой блокнот а не блокнот","не открывай блокнот","таймер на 86401 секунд",
                  "не на пять, на семь минут", "поставь таймер на 30 секунд и открой калькулятор",
                  "поставь на 4 минуты?", "таймер на 2 минуты 4 часа"):
            self.assertIsNone(task(s)["effect"])
        self.assertIsNone(task("открой браузер","калькулятор")["effect"])
        self.assertIsNone(task("запусти блокнот",variants=["закрой блокнот"])["effect"])
        self.assertIsNone(task("поставь на пять","не на семь, на пять минут")["effect"])
        self.assertEqual(task("установи таймер на 24 часа")["effect"], ["SET_TIMER",86400])

    def test_material(self):
        x,y = material()
        with self.assertRaises(ValueError):
            validate(x,y,True)
        with self.assertRaises(ValueError):
            validate_input([dict(x[0], expected=True)])
        with self.assertRaises(ValueError):
            validate_input([x[0],x[0]])
        with self.assertRaises(ValueError):
            validate(x,y[::-1],False)
        with self.assertRaises(ValueError):
            validate(x,y[:-1],False)

    def test_output_mismatch(self):
        d = readzip(OUT,"owners-1")
        owners(d)
        for key in ("races","handoff","bridge"):
            changed = copy.deepcopy(d)
            changed[key].pop()
            with self.assertRaises(ValueError):
                owners(changed)

    def test_effect_mismatch(self):
        x,y = material()
        rows = readzip(OUT,"run-1")["rows"]
        def stats():
            return metrics(x,y,rows,"rules")[0]
        self.assertTrue(stats()["mandatory"])
        rows[0]["rules"]["calls"] *= 2
        self.assertFalse(stats()["mandatory"])
        rows[1]["rules"]["success"] = True
        self.assertEqual(stats()["false"],2)
        rows[1]["rules"]["calls"] = [["OPEN_APP","notepad"]]
        self.assertEqual(stats()["illegal"],2)


if __name__ == "__main__":
    unittest.main()
