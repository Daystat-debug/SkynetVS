"""Exercise dictation decisions through Host with a synthetic multiline field."""
from unittest.mock import patch

from skynet import win32
from skynet.desk import DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.native import Windows
from skynet.profile import check,token


def trials(assets,language):
    port = Windows(assets,language,DEFAULTS.copy())
    h = Host("desk-keys-"+token()[:16],True,platform=port)
    c = Console(h)
    field = [("Я",1,1)]
    target = [0,1,1,"Edit"]
    rows = []
    def submit(text):
        return c.invoke("text",text)
    def accept(text,skill,want):
        before = field[0]
        q = submit(text)
        check(q.get("preview",{}).get("skill")==skill and field[0]==before,"proposal "+text)
        outcome = c.invoke("approve",q["nonce"])
        replay = c.invoke("approve",q["nonce"])
        check(outcome["status"]=="SUCCEEDED" and field[0][0]==want and
              replay["status"]=="DENIED","effect "+text)
        rows.append([text,skill,want,outcome["status"],replay["status"]])
    def insert(t,change):
        check(t==target and field[0]==change[0],"synthetic field")
        field[0] = change[-1]
    try:
        negatives = ["громкость вверх на 10","громкость вниз на пять","удали таймер и запусти",
                     "не ввод","вставь таб и удали символ","перезапусти трек через час"]
        for text in negatives:
            check(submit(text)["status"]=="DENIED" and not h.pending,"compound "+text)
        with (patch.object(port,"binding",return_value=[0,[0],target,"fixture"]),
              patch.object(win32,"field_name",return_value="fixture"),
              patch.object(win32,"editor",side_effect=lambda t:field[0]) as editor,
              patch.object(win32,"insert",side_effect=insert) as writes,
              patch.object(win32.u,"GetWindowLongW",return_value=4)):
            check(submit("ввод")["code"]=="enter_mode" and not editor.called,"outside mode")
            accept("режим ввода текста","DICTATION_MODE_ON","Я")
            q = submit("ввод")
            h.cancel()
            check(c.invoke("approve",q["nonce"])["status"]=="DENIED" and not writes.called,"decline")
            q = submit("ввод")
            field[0] = ("Я",0,0)
            stale = c.invoke("approve",q["nonce"])["status"]
            check(stale=="DENIED" and not writes.called,"caret changed")
            field[0] = ("Я",1,1)
            want = "Я"
            for word in ("ввод","энтер","enter","перенос строки"):
                want += "\r\n"
                accept(word,"PRESS_ENTER",want)
            for word in ("таб","вставь таб"):
                want += "\t"
                accept(word,"PRESS_TAB",want)
            want = want[:-1]
            accept("нажми бэк спайс","PRESS_BACKSPACE",want)
            for word in ("буквально ввод","буквально остановись","громкость вверх","удали таймер"):
                want += ("" if want.endswith("\t") else " ")+word.removeprefix("буквально ")
                accept(word,"APPEND_DRAFT",want)
            accept("выключи диктовку","DICTATION_MODE_OFF",want)
            check(not h.dictating() and submit("ввод")["code"]=="enter_mode" and
                  writes.call_count==11,"mode boundary")
            return dict(rows=rows,negatives=negatives,stale=stale,writes=writes.call_count)
    finally:
        h.close()
