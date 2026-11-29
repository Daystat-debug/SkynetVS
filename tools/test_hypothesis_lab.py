import argparse
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_hypothesis_lab as ev


def historical(tmp):
    old=ev.old
    plan=old.old.read(old.prior.DIR/"acquisition.json")
    panel=old.old.read(ev.prior.DIR/"final.json")
    ws=old.prior.Workspace(tmp,dict(plan,projects=["test"],functions=panel["functions"]))
    root,_,_=ws.source("test","original")
    logs={}
    for case in panel["changes"]:
        if case["id"] not in ("D01","D04","D10","D11","D13","D18"):
            continue
        outputs=[]
        for cls in (ev.prior.natural.Conversation,ev.release.Conversation):
            p=cls(root,case["public"]["question"])
            p.receive(case["public"]["reply"])
            out=p.finish()
            outputs.append(dict(answer=out,bank=sum(map(len,p.bank.values())),snapshot=p.snapshot,receipts=p.receipts))
        expected={"D01":[0],"D04":[1],"D18":[1]}.get(case["id"],[])
        assert outputs[1]["bank"] and [p["id"] for p in outputs[1]["answer"]["parts"] if p["claims"]]==expected,case["id"]
        logs[case["id"]]=outputs
    q="Где записано «Паспорт принят»? Где записано «Талон принят»?"
    for fault in ("scoped","unknown","unread_tail","dependent","technical","stale","damaged","deadline"):
        root,_,_=ws.source("test","original")
        initial=q if fault!="dependent" else "Где записано «Паспорт принят»? При каком условии это происходит?"
        if fault in ("technical","deadline"):
            initial+=" Где записано «Билет принят»?"
        p=ev.release.Conversation(root,initial)
        message="Только во втором пункте: переосмысли критерий."
        if fault=="unknown":
            message="Пересмотри объяснение."
        elif fault=="unread_tail":
            message+=" И первый тоже."
        elif fault=="dependent":
            message=message.replace("во втором","в первом")
        elif fault in ("technical","deadline"):
            message="Для «Билет принят» нужны аргументы. "+message
        p.receive(message)
        if fault=="stale":
            ws.source("test","shift")
        if fault=="damaged":
            next(iter(p.bank.values()))[0]["refs"][0]["id"]="altered"
        if fault in ("technical","deadline"):
            with patch.object(ev.lab.loop,"investigate",side_effect=ev.lab.host.Rejected("tool_error")):
                if fault=="deadline":
                    with patch.object(ev.prior.natural,"monotonic",side_effect=(0,25)):
                        out=p.finish()
                else:
                    out=p.finish()
        else:
            out=p.finish()
        kept=[s["id"] for s in out["parts"] if s["direct"]]
        assert kept==([0] if fault in ("scoped","technical") else []),(fault,out)
        if fault=="technical":
            assert out["continuation_error"]=="tool_error"
        logs[fault]=dict(answer=out,bank=sum(map(len,p.bank.values())))
    return logs


def calibrate(tmp):
    root=ev.old.old.clone(tmp)
    src,ground=ev.fixture(root,"def accept_lab(flag):\n    if flag:\n        return 'Калибровка пройдена'\n\ndef run_lab():\n    return accept_lab(False)\n")
    q="Найди исключённый маршрут из run_lab до «Калибровка пройдена»?"
    for policy in ev.lab.POLICIES:
        out=ev.lab.research(q,root,policy)
        assert out["state"]=="answered" and [f["kind"] for f in out["facts"]]==["excluded"],out
    limited=ev.lab.research(q,root,steps=2)
    assert limited["state"]!="answered" and len(limited["actions"])<=2
    assert not ev.lab.research("Прочитай private.py",root)["facts"]
    cited=ev.lab.host.lab.cli.calls.cited
    with patch.object(ev.lab.host.lab.cli.calls,"cited",side_effect=lambda *a: dict(cited(*a),url="invalid")):
        out=ev.lab.research(q,root)
        assert out["state"]=="failed" and not out["facts"]
    def changed(_):
        ev.old.ev.archive.set_head(root,ev.BASE)
        return src,ground
    out=ev.lab.research(q,root,opener=changed)
    assert out["state"]=="failed" and not out["facts"]


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("calibrate","history","verify"))
    mode=ap.parse_args().mode
    with tempfile.TemporaryDirectory() as tmp:
        if mode=="calibrate":
            calibrate(tmp)
        else:
            logs=historical(tmp)
            ev.old.old.artifact(ev.DIR/"release.json.gz",logs,mode=="history")
    print(mode,"OK")
