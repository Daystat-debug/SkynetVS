"""Only GDI memory bitmaps. Never pass a screen DC to BitBlt or call PrintWindow."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
if __name__=="__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parents[1]/"src"),str(Path(__file__).resolve().parent)]
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QPushButton

from skynet import snapshots as shots,win32 as win
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token
from skynet.responses import spoken_reply,answer_hint
from versions import previous

BASE = "5a826f4689c841ea0693785ca1ca614293d30946"
LEFT = (1,"left",("a",),False,(-64,0,0,40))
MAIN = (2,"main",("b",),True,(0,0,64,64))
TARGET = (11,12,13,"Edit","synthetic")
WORDS = "снимок всех экранов"


def image(reverse=False):
    im = QImage(64,64,QImage.Format_RGB32)
    im.fill(0xffffffff if reverse else 0xff000000)
    im.setPixel(0,0,0xff000000 if reverse else 0xffffffff)
    return im


def prior(assets,stand):
    with tempfile.TemporaryDirectory(dir=stand) as work:
        native = previous(Path(work),BASE,"native")
        port = native.Windows(assets,None,{})
        port.p = SimpleNamespace(path=Path(work))
        port.window = lambda:TARGET
        port.caption = lambda t:"fixture"
        def write(target,path):
            check(image().save(str(path),"PNG"),"old fixture")
            return [64,64]
        with patch.object(native.win,"capture",write):
            plan = port.plan("SCREENSHOT","","old")
            plan.apply()
            check(image(True).save(str(Path(work)/"old.png"),"PNG") and plan.verify(),"prior")
            return True


def invalid():
    failed = []
    for case,rows in [("none",()),("no-primary",(LEFT,)),("duplicate",(MAIN,MAIN)),
                      ("overlap",(MAIN,LEFT[:-1]+((-10,0,10,40),))),
                      ("size",(MAIN[:-1]+((0,0,10000,10000),),))]:
        try:
            shots.region(rows,"all")
            raise AssertionError(case)
        except ValueError:
            failed.append(case)
    return failed


def memory(hwnd,width,height,draw):
    # A white rectangle, with the rightmost half black. Offset the left monitor.
    def pattern(dc,src):
        check(win.g.PatBlt(src,0,0,96,64,0xff0062),"pattern")
        check(win.g.SetWindowOrgEx(src,-64,0,None),"origin")
        out.append(bitmap(None,width,height,lambda _,mem:draw(src,mem)))
    out = []
    bitmap(None,128,64,pattern)
    return out[0]


bitmap = win.bitmap


def trials(app,assets,stand):
    result = dict(base=BASE,prior_substitution=prior(assets,stand),invalid=invalid(),rows=[])
    rows = result["rows"]
    p = Windows(assets,Understanding(),dict(DEFAULTS,capture=True))
    name = "desk-shot-"+token()
    clock = [1777770000]
    h = Host(name,True,platform=p,clock=lambda:clock[0])
    c = Console(h)
    w = Desktop(c,True)
    scope = [(LEFT,MAIN)]
    session = [((3,4,5),False)]
    def ask(text=WORDS):
        q = c.invoke("text",text)
        check(q["code"]=="windows","proposal "+q["code"])
        return q
    def accept(q):
        return c.invoke("approve",q["nonce"])
    def voice(text):
        r = c.invoke("final",c.invoke("listen")["id"],text)
        return c.invoke("review",r["review"])
    def path(q):
        return h.profile.path/q["preview"]["target"].split(" · ")[-1]
    def exercise(label,change,restore=lambda:None,text=WORDS):
        q = ask(text)
        change(q)
        r = accept(q)
        restore()
        check(r["status"]=="DENIED" and accept(q)["status"]=="DENIED",label)
        rows.append([label,r["code"]])
    def journal():
        return [s for s, in h.profile.db.execute("SELECT state FROM external WHERE skill='SCREENSHOT' ORDER BY rowid")]
    try:
        w.show()
        app.processEvents()
        with (patch.object(shots,"layout",lambda:scope[0]),
              patch.object(win,"console_lock",lambda:session[0]),
              patch.object(win,"same",lambda t:t==TARGET),
              patch.object(win,"capture_window",return_value=image()) as capture,
              patch.object(win,"bitmap",side_effect=memory) as copies):
            check(c.invoke("text",WORDS)["code"]=="screens_disabled","recording consent")
            p.target = TARGET
            q = ask("сделай скриншот")
            check("Выбранное окно" in q["preview"]["target"],"legacy selection")
            c.invoke("cancel")
            w.screens.click()
            exercise("revoke",lambda q:w.screens.click(),w.screens.click)
            exercise("expire",lambda q:clock.__setitem__(0,q["until"]))
            exercise("replace",lambda q:scope.__setitem__(0,(LEFT,MAIN[:2]+(("c",),)+MAIN[3:])),
                     lambda:scope.__setitem__(0,(LEFT,MAIN)))
            exercise("disconnect",lambda q:scope.__setitem__(0,(MAIN,)),
                     lambda:scope.__setitem__(0,(LEFT,MAIN)),"снимок основного экрана")
            for label,new in [("locked",((3,4,5),True)),("session",((3,4,6),False))]:
                exercise(label,lambda q:session.__setitem__(0,new),lambda:session.__setitem__(0,((3,4,5),False)))
            exercise("window",lambda q:setattr(p,"target",None),lambda:setattr(p,"target",TARGET),
                     "снимок выбранного окна")
            def occupy(q):
                path(q).write_bytes(b"existing")
            exercise("conflict",occupy)
            for reply in ("да","все экраны и закрой окно","снимок всех экранов"):
                q = c.invoke("text","сделай скриншот")
                check(c.invoke("text",reply,q["nonce"])["code"]=="target_reply","scope")
            check(not journal() and not copies.called and not capture.called,"no acquisition")
            q = voice("сделай скриншот")
            check(q["code"]=="ask_target" and answer_hint(("ask_target",h.pending[3]),"все экраны")
                  =="Снимок · Все экраны","question")
            a = voice("все экраны")
            check(a["code"]=="windows" and a["nonce"]!=q["nonce"] and not copies.called,"voice is proposal")
            r = accept(a)
            check(r["status"]=="SUCCEEDED" and r["value"]==path(a).name and r["value"] in r["message"]
                  and r["value"] not in spoken_reply(r,r["message"]) and accept(a)["status"]=="DENIED","receipt")
            whole = QImage(str(path(a)))
            check((whole.width(),whole.height())==(128,64) and
                  [whole.pixel(x,y)&255 for x,y in [(0,0),(0,50),(66,50),(100,50)]]==[255,0,255,0],"composition")
            for title,mode in [("Основной экран","primary"),("Снимок окна","window")]:
                seen = []
                def allow(message):
                    seen.append(message)
                    return shots.LABEL[mode] in message
                with patch.object(w,"confirm",allow):
                    [button] = [b for b in w.findChildren(QPushButton) if b.text()==title]
                    button.click()
                check(len(seen)==1,"one preview")
                file = h.profile.path/seen[0].split(".png")[0].split()[-1]
                saved = QImage(str(file.with_suffix(".png")))
                check((saved.width(),saved.height())==(64,64),"size")
                if mode=="primary":
                    check([saved.pixel(x,30)&255 for x in (0,40)]==[255,0],"primary")
                else:
                    check(saved.convertToFormat(QImage.Format_RGB32)==image(),"window")
            check(copies.call_count==2 and capture.call_count==1 and journal()==["SUCCEEDED"]*3,"one per scope")
            result["success"] = journal()
            result["acquisitions"] = [copies.call_count,capture.call_count]
            q = ask("снимок выбранного окна")
            original = shots.Snapshot.verify
            def swap(self):
                check(image(True).save(str(self.dest),"PNG"),"swap")
                return original(self)
            with patch.object(shots.Snapshot,"verify",swap):
                r = accept(q)
            check(r["status"]=="UNKNOWN" and not r.get("value") and
                  accept(q)["status"]=="DENIED" and c.invoke("text",WORDS)["code"]=="disabled_or_unresolved",
                  "substitution")
            result["substitution"] = journal()[-1]
            check(not list(h.profile.path.glob("*.part")) and
                  [x.read_bytes() for x in h.profile.path.glob("*.png") if x.stat().st_size==8]==[b"existing"],"preserve")
    finally:
        w.exit()
        h.close()
    other = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host(name,False,platform=other)
    try:
        check(not other.screens and Console(h).invoke("text",WORDS)["code"]=="disabled_or_unresolved","restart")
        result["restart"] = [other.screens,journal()[-1]]
    finally:
        h.close()
    return result


def faults(stand):
    rows = []
    with (tempfile.TemporaryDirectory(dir=stand) as td,
          patch.object(shots,"layout",return_value=(LEFT,MAIN)),
          patch.object(win,"console_lock",return_value=((3,4,5),False)) as console,
          patch.object(win,"bitmap",side_effect=memory)):
        port = SimpleNamespace(generation=1,screens=True)
        dest = Path(td)/"test.png"
        read = shots.read_pixels
        for case in ("blank","revoke","collision","lock"):
            job = shots.Snapshot(port,"all",dest)
            def inject(*args):
                im = read(*args)
                if case=="blank":
                    im.fill(0xff000000)
                elif case=="revoke":
                    port.screens = False
                elif case=="collision":
                    dest.write_bytes(b"conflict")
                elif case=="lock":
                    console.return_value = ((3,4,5),True)
                return im
            with patch.object(shots,"read_pixels",inject):
                try:
                    job.apply()
                    raise AssertionError(case)
                except ValueError as exc:
                    rows.append([case,str(exc)])
            if case=="collision":
                check(dest.read_bytes()==b"conflict","conflict")
                dest.unlink()
            port.screens = True
            console.return_value = ((3,4,5),False)
            check(not dest.exists() and not list(Path(td).glob("*.part")),"no write")
        for case in ("corrupt","hardlink","replace"):
            job = shots.Snapshot(port,"all",dest)
            job.apply()
            check(job.verify(),"intact")
            old = dest.with_name(case+".png")
            if case=="replace":
                dest.rename(old)
                dest.write_bytes(old.read_bytes())
            elif case=="hardlink":
                old.hardlink_to(dest)
            else:
                data = bytearray(dest.read_bytes())
                data[-1] ^= 1
                dest.write_bytes(data)
            try:
                if job.verify():
                    raise AssertionError(case)
                rows.append([case,"mismatch"])
            except ValueError as exc:
                rows.append([case,str(exc)])
            dest.unlink()
            check(not list(Path(td).glob("*.part")),"cleanup")
    return rows


if __name__=="__main__":
    from PySide6.QtWidgets import QApplication
    from skynet.assets import Assets
    from skynet.profile import LAB
    stand = Path(sys.argv[1]).resolve(strict=True)
    check(stand.parent==LAB,"stand")
    app = QApplication([])
    data = dict(snapshots=trials(app,Assets(stand/"assets"),stand),faults=faults(stand))
    report = stand/("snapshots-"+sys.argv[2]+".json")
    with report.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(data,f,indent=2,ensure_ascii=False)
    print(report)
